"""Git repositories as a source: the documentation files of a public GitHub or GitLab repository,
read from the host's `tar.gz` archive (architecture.md §5).

The archive is attacker-controlled, so it is only ever parsed in memory, as a stream: nothing is
extracted or written to disk here (the sync stores the kept text files itself), links and devices
are ignored, member names with `..`, absolute paths or control characters are dropped, and the
number of members, the size of each file, the size of the whole unpacked archive and the size of
tar's own metadata records are all capped. The download goes through the SSRF-guarded fetcher.
"""

import io
import logging
import re
import tarfile
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import quote, urlsplit

from app.core.config import settings
from app.core.net import UnsafeURLError
from app.ports import Fetcher, FetchError
from app.sources.sync import Discovery, Planned, SyncError

if TYPE_CHECKING:
    from app.api.responses import GitSourceConfig

logger = logging.getLogger(__name__)

_SEGMENT = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_REF = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
_GITLAB_MAX_SEGMENTS = 5
# The documentation formats we read -> the extension the file is stored under.
_TEXT_EXTS = {
    ".md": "md",
    ".mdx": "md",
    ".markdown": "md",
    ".rst": "rst",
    ".txt": "txt",
}
_LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"
# tar records that carry metadata (long names, PAX attributes) are buffered whole by `tarfile`.
_METADATA_TYPES = (
    tarfile.GNUTYPE_LONGNAME,
    tarfile.GNUTYPE_LONGLINK,
    tarfile.XHDTYPE,
    tarfile.XGLTYPE,
    tarfile.SOLARIS_XHDTYPE,
)
_MAX_METADATA_BYTES = 1024 * 1024
# The whole archive may unpack to this many times the download cap (text compresses well, but a
# gzip bomb compresses a thousand-fold).
UNPACK_FACTOR = 20
_MAX_NOTES = 50


class UnsupportedHostError(ValueError):
    """The repository is not on a host we read from."""


@dataclass(frozen=True)
class RepoRef:
    """A repository at a ref. For GitLab `owner` is the whole group path (`group/subgroup`)."""

    host: str
    owner: str
    repo: str
    ref: str


@dataclass(frozen=True)
class GitFile:
    path: str  # relative to the repository root
    content: bytes
    ext: str  # the stored extension: md, rst or txt


def _valid_segment(segment: str) -> bool:
    return bool(_SEGMENT.match(segment)) and segment not in (".", "..", "-")


def _valid_ref(ref: str) -> bool:
    if not _REF.match(ref) or ".." in ref:
        return False
    return all(part not in ("", ".") for part in ref.split("/"))


def parse_repo_url(url: str, ref: str, allowed_hosts: Sequence[str]) -> RepoRef:
    """The repository an `https` URL on an allowed host names, at `ref`.

    Raises `UnsupportedHostError` for another host and `ValueError` for anything else that is not
    a plain repository URL (credentials, a port, a query, extra path, a bad ref).
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ValueError("invalid repository url") from exc
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise ValueError("invalid repository url")
    if host not in {h.lower() for h in allowed_hosts} or host not in ("github.com", "gitlab.com"):
        raise UnsupportedHostError("unsupported git host")
    if (
        parts.username is not None
        or parts.password is not None
        or port is not None
        or parts.query
        or parts.fragment
        or not _valid_ref(ref)
    ):
        raise ValueError("invalid repository url")

    segments = parts.path.strip("/").split("/") if parts.path.strip("/") else []
    if segments and segments[-1].endswith(".git"):
        segments[-1] = segments[-1][: -len(".git")]
    if host == "github.com":
        valid = len(segments) == 2
    else:
        valid = 2 <= len(segments) <= _GITLAB_MAX_SEGMENTS
    if not valid or not all(_valid_segment(s) for s in segments):
        raise ValueError("invalid repository url")
    return RepoRef(host, "/".join(segments[:-1]), segments[-1], ref)


def _quote_path(path: str) -> str:
    return "/".join(quote(part, safe="") for part in path.split("/"))


def archive_url(repo: RepoRef) -> str:
    """Where the host serves the `tar.gz` of the repository at its ref."""
    if repo.host == "github.com":
        ref = quote(repo.ref, safe="/")
        return (
            f"https://codeload.github.com/{_quote_path(repo.owner)}/{quote(repo.repo)}/tar.gz/{ref}"
        )
    ref = quote(repo.ref, safe="")
    path = _quote_path(f"{repo.owner}/{repo.repo}")
    return f"https://gitlab.com/{path}/-/archive/{ref}/{quote(repo.repo)}-{ref}.tar.gz"


def blob_url(repo: RepoRef, path: str) -> str:
    """The web page of one file, for citations."""
    ref, file = quote(repo.ref, safe="/"), quote(path, safe="/")
    project = _quote_path(f"{repo.owner}/{repo.repo}")
    if repo.host == "github.com":
        return f"https://github.com/{project}/blob/{ref}/{file}"
    return f"https://gitlab.com/{project}/-/blob/{ref}/{file}"


class _BoundedTarInfo(tarfile.TarInfo):
    """A `TarInfo` that refuses oversized metadata records before `tarfile` buffers them (a
    forged PAX header could otherwise claim a gigabyte and be read into memory)."""

    def _proc_member(self, tarfile_):
        if self.type in _METADATA_TYPES and self.size > _MAX_METADATA_BYTES:
            raise tarfile.ReadError("oversized metadata record")
        return super()._proc_member(tarfile_)


def _repo_path(name: str) -> tuple[str | None, str | None]:
    """(path without the archive's root folder, None) or (None, why the member is skipped)."""
    if name.startswith("/"):
        return None, "absolute path"
    if any(ord(ch) < 32 or ord(ch) == 127 or "\ud800" <= ch <= "\udfff" for ch in name):
        return None, "unreadable name"
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if any(p == ".." for p in name.replace("\\", "/").split("/")):
        return None, "path traversal"
    if len(parts) < 2:  # nothing below the root folder
        return None, None
    return "/".join(parts[1:]), None


def _under(path: str, include: Sequence[str]) -> bool:
    if not include:
        return True
    return any(path == p or path.startswith(p + "/") for p in include)


def read_archive(
    data: bytes,
    *,
    include: Sequence[str],
    max_files: int,
    max_file_bytes: int,
    max_members: int,
    max_unpacked_bytes: int | None = None,
) -> tuple[list[GitFile], list[str]]:
    """The documentation files of a `tar.gz`, and notes on what was skipped and why.

    Only regular files with a documentation extension, under one of the `include` folders (none
    means everywhere), up to `max_files` of them. Raises `SyncError` for a corrupt archive, more
    than `max_members` members, or one that unpacks to more than `max_unpacked_bytes`.
    """
    cap = max_unpacked_bytes if max_unpacked_bytes is not None else 1 << 30
    prefixes = [p.strip("/") for p in include if p.strip("/")]
    files: dict[str, GitFile] = {}
    notes: list[str] = []
    members = unpacked = 0

    def note(text: str) -> None:
        if len(notes) < _MAX_NOTES:
            notes.append(text)

    try:
        with tarfile.open(
            fileobj=io.BytesIO(data), mode="r|gz", tarinfo=_BoundedTarInfo, errors="surrogateescape"
        ) as tar:
            for member in tar:
                members += 1
                if members > max_members:
                    raise SyncError(
                        "archive_too_many_entries",
                        f"the repository has more than {max_members} files",
                    )
                unpacked += max(member.size, 0)
                if unpacked > cap:
                    raise SyncError(
                        "archive_too_large", "the repository is too large once unpacked"
                    )
                if not member.isreg():
                    continue  # directories, symlinks, hard links, devices
                path, why = _repo_path(member.name)
                if path is None:
                    if why:
                        note(f"skipped a member with {why}")
                    continue
                ext = _TEXT_EXTS.get(_suffix(path))
                if ext is None or not _under(path, prefixes):
                    continue
                if path not in files and len(files) >= max_files:
                    note(f"only the first {max_files} files were read")
                    break
                if member.size > max_file_bytes:
                    note(f"skipped {path}: too large")
                    continue
                handle = tar.extractfile(member)
                content = handle.read() if handle else b""
                reason = _reject_content(content)
                if reason:
                    note(f"skipped {path}: {reason}")
                    continue
                files[path] = GitFile(path, content, ext)
    except SyncError:
        raise
    except (tarfile.TarError, zlib.error, EOFError, OSError, ValueError) as exc:
        raise SyncError("archive_invalid", "the repository archive is not a valid tar.gz") from exc
    return list(files.values()), notes


def _suffix(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def _reject_content(content: bytes) -> str | None:
    if content.startswith(_LFS_POINTER):
        return "Git LFS pointer"
    if b"\x00" in content:
        return "binary file"
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return "not UTF-8 text"
    return None if text.strip() else "empty file"


def discover_git(
    fetcher: Fetcher, config: "GitSourceConfig", max_files: int, source_id: str
) -> Discovery:
    """The documentation files of the repository the source points at (one `Planned` per file)."""
    try:
        repo = parse_repo_url(config.url, config.ref, settings.GIT_HOSTS)
    except ValueError as exc:
        raise SyncError("invalid_source", str(exc)) from exc
    limit = settings.GIT_ARCHIVE_MAX_MB * 1024 * 1024
    try:
        result = fetcher.fetch(archive_url(repo), max_bytes=limit)
    except UnsafeURLError as exc:
        raise SyncError("unsafe_url", "the repository archive is not a public address") from exc
    except FetchError as exc:
        if exc.code == "too_large":
            raise SyncError(
                "archive_too_large",
                f"the repository archive is larger than {settings.GIT_ARCHIVE_MAX_MB} MB",
            ) from exc
        if exc.code == "http_404":
            raise SyncError("repository_not_found", "public repository or ref not found") from exc
        raise SyncError(
            "repository_unreadable", f"the repository archive could not be downloaded ({exc.code})"
        ) from exc
    if result.content_type.startswith("text/html"):
        # GitLab answers a private repository with its sign-in page.
        raise SyncError("repository_not_found", "public repository or ref not found")

    files, notes = read_archive(
        result.content,
        include=config.paths,
        max_files=min(config.max_files, max_files),
        max_file_bytes=settings.GIT_MAX_FILE_KB * 1024,
        max_members=settings.GIT_MAX_MEMBERS,
        max_unpacked_bytes=limit * UNPACK_FACTOR,
    )
    if notes:
        logger.info("git source %s: %d note(s), first: %s", source_id, len(notes), notes[0])
    items = [
        Planned(
            uri=f"git:{source_id}:{file.path}",
            filename=f"{repo.owner}/{repo.repo}/{file.path}",
            kind="git",
            display_url=blob_url(repo, file.path),
            content=file.content,
            upload_ext=file.ext,
        )
        for file in files
    ]
    return Discovery(items)
