"""Git sources: repository URLs, reading an untrusted tar.gz in memory, and a full sync run."""

import gzip
import io
import signal
import tarfile
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from bson import ObjectId

from app.core.config import settings
from app.ports import FetchError, FetchResult
from app.sources import git
from app.sources.git import (
    GitFile,
    RepoRef,
    archive_url,
    blob_url,
    discover_git,
    parse_repo_url,
    read_archive,
)
from app.sources.sync import SyncError, run_sync

HOSTS = ["github.com", "gitlab.com"]
MiB = 1024 * 1024


def kwargs(**over):
    return {
        "include": [],
        "max_files": 100,
        "max_file_bytes": MiB,
        "max_members": 1000,
        **over,
    }


# --- repository URLs ---


def test_github_and_gitlab_urls():
    assert parse_repo_url("https://github.com/acme/docs", "main", HOSTS) == RepoRef(
        "github.com", "acme", "docs", "main"
    )
    assert parse_repo_url("https://GitHub.com/acme/docs.git/", "v1.2", HOSTS) == RepoRef(
        "github.com", "acme", "docs", "v1.2"
    )
    assert parse_repo_url("https://gitlab.com/acme/docs", "HEAD", HOSTS) == RepoRef(
        "gitlab.com", "acme", "docs", "HEAD"
    )
    deep = parse_repo_url("https://gitlab.com/g/s1/s2/s3/repo", "main", HOSTS)
    assert (deep.owner, deep.repo) == ("g/s1/s2/s3", "repo")


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/acme/docs",
        "https://github.com.evil.com/acme/docs",
        "https://evil.com/github.com/acme/docs",
        "http://github.com/acme/docs",
        "ssh://github.com/acme/docs",
        "https://user:pw@github.com/acme/docs",
        "https://github.com:8443/acme/docs",
        "https://github.com/acme/docs?x=1",
        "https://github.com/acme/docs#frag",
        "https://github.com/acme",
        "https://github.com/acme/docs/tree/main",
        "https://github.com/",
        "https://gitlab.com/onlyone",
        "https://gitlab.com/a/b/c/d/e/f",
        "https://gitlab.com/a/b/-/tree/main",
        "https://github.com/acme/.git",
    ],
)
def test_rejects_other_hosts_http_and_userinfo(url):
    with pytest.raises(ValueError):
        parse_repo_url(url, "main", HOSTS)


def test_unsupported_host_has_its_own_error():
    with pytest.raises(git.UnsupportedHostError):
        parse_repo_url("https://example.com/acme/docs", "main", HOSTS)
    with pytest.raises(git.UnsupportedHostError):  # allowed by settings but not a known forge
        parse_repo_url("https://git.example.org/acme/docs", "main", ["git.example.org"])
    with pytest.raises(ValueError) as info:
        parse_repo_url("https://github.com/acme", "main", HOSTS)
    assert not isinstance(info.value, git.UnsupportedHostError)


@pytest.mark.parametrize(
    "ref",
    [
        "a..b",
        "..",
        "../x",
        "a b",
        "a?b",
        "%2e%2e",
        "a%2fb",
        "",
        "x" * 201,
        "/x",
        "x/",
        "a//b",
        "main\n",
    ],
)
def test_rejects_bad_ref(ref):
    with pytest.raises(ValueError):
        parse_repo_url("https://github.com/acme/docs", ref, HOSTS)


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/./docs",
        "https://github.com/acme/..",
        "https://github.com/%2e%2e/docs",
        "https://github.com/acme/do%20cs",
        "https://gitlab.com/a/../b",
        "https://gitlab.com/a/./b",
    ],
)
def test_rejects_dot_segments(url):
    with pytest.raises(ValueError):
        parse_repo_url(url, "main", HOSTS)


def test_archive_and_blob_urls():
    gh = RepoRef("github.com", "acme", "docs", "main")
    assert archive_url(gh) == "https://codeload.github.com/acme/docs/tar.gz/main"
    assert blob_url(gh, "docs/a b.md") == "https://github.com/acme/docs/blob/main/docs/a%20b.md"
    gl = RepoRef("gitlab.com", "g/sub", "repo", "release/1.0")
    assert (
        archive_url(gl)
        == "https://gitlab.com/g/sub/repo/-/archive/release%2F1.0/repo-release%2F1.0.tar.gz"
    )
    assert blob_url(gl, "README.md") == "https://gitlab.com/g/sub/repo/-/blob/release/1.0/README.md"


# --- reading an archive ---


def make_tar(members, root="repo-main", compress=True):
    """`members`: (name, content | TarInfo kwargs) pairs; names are used as given under `root`."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, spec in members:
            full = f"{root}/{name}" if root and not name.startswith("/") else name
            info = tarfile.TarInfo(full)
            if isinstance(spec, dict):
                info.type = spec["type"]
                info.linkname = spec.get("linkname", "")
                tar.addfile(info)
            else:
                data = spec if isinstance(spec, bytes) else spec.encode()
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    data = buffer.getvalue()
    return gzip.compress(data) if compress else data


def paths(files):
    return [f.path for f in files]


def test_reads_allowed_text_files_only():
    data = make_tar(
        [
            ("README.md", "# hi"),
            ("docs/guide.mdx", "guide"),
            ("docs/notes.markdown", "notes"),
            ("docs/api.rst", "api\n==="),
            ("docs/plain.TXT", "plain"),
            ("src/main.py", "print(1)"),
            ("logo.png", b"\x89PNG"),
            ("docs", {"type": tarfile.DIRTYPE}),
            ("top-level-only.md", "x"),
        ]
    )

    files, notes = read_archive(data, **kwargs())

    assert files == [
        GitFile("README.md", b"# hi", "md"),
        GitFile("docs/guide.mdx", b"guide", "md"),
        GitFile("docs/notes.markdown", b"notes", "md"),
        GitFile("docs/api.rst", b"api\n===", "rst"),
        GitFile("docs/plain.TXT", b"plain", "txt"),
        GitFile("top-level-only.md", b"x", "md"),
    ]
    assert notes == []  # files that are simply not documentation are not worth a note


def test_root_folder_is_dropped_and_a_file_directly_in_it_is_not_a_document():
    data = make_tar([("a.md", "a")], root="")
    assert read_archive(data, **kwargs())[0] == []  # no root folder: "a.md" is the root itself
    data = make_tar([("a.md", "a")], root="./repo-main")
    assert paths(read_archive(data, **kwargs())[0]) == ["a.md"]


def test_skips_symlink_and_hardlink():
    data = make_tar(
        [
            ("real.md", "real"),
            ("link.md", {"type": tarfile.SYMTYPE, "linkname": "/etc/passwd"}),
            ("hard.md", {"type": tarfile.LNKTYPE, "linkname": "repo-main/real.md"}),
            ("fifo.md", {"type": tarfile.FIFOTYPE}),
            ("dev.md", {"type": tarfile.CHRTYPE}),
        ]
    )

    files, _ = read_archive(data, **kwargs())

    assert paths(files) == ["real.md"]


def test_rejects_traversal_and_absolute_names():
    data = make_tar(
        [
            ("ok.md", "ok"),
            ("docs/../../evil.md", "evil"),
            ("../evil2.md", "evil"),
            ("/abs.md", "evil"),
            ("a\\..\\b.md", "evil"),
            ("docs/new\nline.md", "evil"),
        ]
    )

    files, notes = read_archive(data, **kwargs())

    assert paths(files) == ["ok.md"]
    assert len(notes) == 5 and all("skipped" in n for n in notes)


def test_file_size_cap():
    data = make_tar([("small.md", "x" * 10), ("big.md", "x" * 11), ("big.txt", "y" * 5000)])

    files, notes = read_archive(data, **kwargs(max_file_bytes=10))

    assert paths(files) == ["small.md"]
    assert any("big.md" in n and "too large" in n for n in notes)


def test_member_count_cap():
    data = make_tar([(f"d{i}/a.md", "x") for i in range(20)] + [("x.bin", "x")])

    with pytest.raises(SyncError) as info:
        read_archive(data, **kwargs(max_members=10))
    assert info.value.code == "archive_too_many_entries"
    # every member counts, kept or not: a limit of exactly the member count passes
    files, _ = read_archive(data, **kwargs(max_members=21))
    assert len(files) == 20


def test_lfs_pointer_skipped():
    pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 12345\n"
    data = make_tar([("big.md", pointer), ("real.md", "real")])

    files, notes = read_archive(data, **kwargs())

    assert paths(files) == ["real.md"]
    assert any("big.md" in n and "LFS" in n for n in notes)


def test_non_utf8_skipped():
    data = make_tar(
        [
            ("latin.md", "caf\xe9".encode("latin-1")),
            ("nul.txt", b"abc\x00def"),
            ("empty.md", b"  \n"),
            ("ok.md", "caf\xe9"),
        ]
    )

    files, notes = read_archive(data, **kwargs())

    assert paths(files) == ["ok.md"]
    assert len(notes) == 3


def test_include_paths():
    data = make_tar([("docs/a.md", "a"), ("docs2/b.md", "b"), ("src/c.md", "c"), ("d.md", "d")])

    assert paths(read_archive(data, **kwargs(include=["docs"]))[0]) == ["docs/a.md"]
    assert paths(read_archive(data, **kwargs(include=["docs/", "d.md"]))[0]) == [
        "docs/a.md",
        "d.md",
    ]
    assert len(read_archive(data, **kwargs(include=[]))[0]) == 4


def test_max_files():
    data = make_tar([(f"{i}.md", str(i)) for i in range(10)])

    files, notes = read_archive(data, **kwargs(max_files=3))

    assert paths(files) == ["0.md", "1.md", "2.md"]
    assert any("3" in n and "files" in n for n in notes)


def test_duplicate_member_keeps_the_last_content():
    data = make_tar([("a.md", "first"), ("a.md", "second")])

    files, _ = read_archive(data, **kwargs())

    assert files == [GitFile("a.md", b"second", "md")]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not a gzip stream",
        gzip.compress(b"not a tar archive at all" * 100),
        gzip.compress(make_tar([("a.md", "x" * 3000)], compress=False))[:-30],  # truncated
        b"\x1f\x8b\x08",  # a gzip header cut before its flags
        b"\x1f\x8b\x08\x04\0\0\0\0\0\0",  # cut before the extra field's length
    ],
)
def test_corrupt_archive(data):
    with pytest.raises(SyncError) as info:
        read_archive(data, **kwargs())
    assert info.value.code == "archive_invalid"


# A server-side `git archive | gzip` that fails midway must not read as a smaller repository:
# the sync would remove the documents that are "gone".

_WHOLE = make_tar([("a.md", "x" * 600), ("b.md", "y" * 600)], compress=False)
_FIRST_MEMBER = 512 + 1024  # its header and padded data


def _flip_crc(data):
    return data[:-8] + bytes([data[-8] ^ 0xFF]) + data[-7:]


@pytest.mark.parametrize(
    "data",
    [
        gzip.compress(_WHOLE[:_FIRST_MEMBER]),
        gzip.compress(_WHOLE[:_FIRST_MEMBER] + b"\0" * 512),
        _flip_crc(gzip.compress(_WHOLE)),
        gzip.compress(_WHOLE)[:-8],
        gzip.compress(_WHOLE)[:-4],
        gzip.compress(_WHOLE) + gzip.compress(b"\0" * 1024),
    ],
    ids=[
        "cut-between-members",
        "half-an-end-marker",
        "flipped-crc",
        "no-trailer",
        "half-a-trailer",
        "second-gzip-stream",
    ],
)
def test_incomplete_archive_is_invalid(data):
    with deadline(5), pytest.raises(SyncError) as info:
        read_archive(data, **kwargs())
    assert info.value.code == "archive_invalid"


@pytest.mark.parametrize("trailing", [b"", b"\0" * 100], ids=["exact", "zero-padded"])
def test_complete_archive_passes(trailing):
    with deadline(5):
        files, _ = read_archive(gzip.compress(_WHOLE) + trailing, **kwargs())
    assert paths(files) == ["a.md", "b.md"]


def test_completeness_check_keeps_to_the_unpacked_cap():
    # reading stops at the file cap, so only the completeness check sees the rest
    data = make_tar([("a.md", "a"), ("b.md", "b"), ("big.bin", b"\0" * (1 << 20))])

    with deadline(5), pytest.raises(SyncError) as info:
        read_archive(data, **kwargs(max_files=1, max_unpacked_bytes=100_000))

    assert info.value.code == "archive_too_large"


def test_unpacked_size_cap_stops_a_gzip_bomb():
    data = make_tar([("a.md", "x" * 3000), ("b.md", "y" * 3000)])

    with pytest.raises(SyncError) as info:
        read_archive(data, **kwargs(max_unpacked_bytes=4000))
    assert info.value.code == "archive_too_large"


# tar's metadata records (long names, PAX attributes), forged by hand

END = b"\0" * 1024


def header(name, type_=tarfile.REGTYPE, size=0):
    info = tarfile.TarInfo(name)
    info.type, info.size = type_, size
    return info.tobuf(tarfile.GNU_FORMAT)


def padded(payload):
    return payload + b"\0" * (-len(payload) % 512)


def pax(key="comment", value="x", type_=tarfile.XHDTYPE):
    body = f" {key}={value}\n".encode()
    length = len(body)
    while len(str(length)) + len(body) != length:
        length = len(str(length)) + len(body)
    record = str(length).encode() + body
    return header("repo-main/PaxHeader", type_, len(record)) + padded(record)


def member(name="repo-main/a.md", content=b"hi"):
    return header(name, size=len(content)) + padded(content)


def refused(raw):
    with pytest.raises(SyncError) as err:
        read_archive(gzip.compress(raw + END), **kwargs())
    return err.value.code


@pytest.mark.parametrize(
    "type_",
    [tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK],
)
def test_oversized_metadata_record_is_refused_without_reading_it(monkeypatch, type_):
    # A real payload just over the cap, then an ordinary file: stock `tarfile` buffers the payload
    # and carries on without an error, so only our override can refuse it.
    size = 64 * 1024 + 512
    raw = header("repo-main/meta", type_, size) + b"\0" * size + member() + END
    reads = []
    original = tarfile._Stream.read

    def spy(stream, n):
        reads.append(n)
        return original(stream, n)

    monkeypatch.setattr(tarfile._Stream, "read", spy)

    with pytest.raises(SyncError) as err:
        read_archive(gzip.compress(raw), **kwargs())

    assert err.value.code == "archive_invalid"
    assert reads == [512]  # the header block only: the payload was never consumed


def test_a_few_chained_metadata_records_are_read():
    # a git archive's global header, then more records than any real tool stacks before a member
    raw = pax(type_=tarfile.XGLTYPE, value="0" * 40) + pax() * 7 + member() + END

    files, _ = read_archive(gzip.compress(raw), **kwargs())

    assert files == [GitFile("a.md", b"hi", "md")]
    # the limit is on consecutive records, not on how many the archive has
    raw = (pax() * 8 + member()) + (pax() * 8 + member("repo-main/b.md")) + END
    assert paths(read_archive(gzip.compress(raw), **kwargs())[0]) == ["a.md", "b.md"]


@pytest.mark.parametrize("length", [9, 2000])
def test_chained_metadata_records_are_refused(length):
    assert refused(pax() * length + member()) == "archive_invalid"


def test_reads_an_archive_when_tarfile_has_no_stream_option(monkeypatch):
    """Python 3.12's `TarFile` has no `stream` keyword (the hosted Space runs 3.12); the reader
    must still open a valid archive instead of calling it corrupt."""
    original = tarfile.TarFile.__init__

    def without_stream(
        self,
        name=None,
        mode="r",
        fileobj=None,
        format=None,
        tarinfo=None,
        dereference=None,
        ignore_zeros=None,
        encoding=None,
        errors="surrogateescape",
        pax_headers=None,
        debug=None,
        errorlevel=None,
        copybufsize=None,
    ):
        original(
            self,
            name,
            mode,
            fileobj,
            format,
            tarinfo,
            dereference,
            ignore_zeros,
            encoding,
            errors,
            pax_headers,
            debug,
            errorlevel,
            copybufsize,
        )

    monkeypatch.setattr(tarfile.TarFile, "__init__", without_stream)

    files, _ = read_archive(make_tar([("docs/a.md", "# a")]), **kwargs())

    assert paths(files) == ["docs/a.md"]


def test_recursion_error_is_an_invalid_archive(monkeypatch):
    monkeypatch.setattr(git, "_MAX_METADATA_CHAIN", 10**6, raising=False)

    assert refused(pax() * 2000 + member()) == "archive_invalid"


def test_total_metadata_is_capped():
    record = pax(value="a" * (60 * 1024))
    ok = (record + member()) * 100 + END  # about 6 MiB of metadata
    assert paths(read_archive(gzip.compress(ok), **kwargs())[0]) == ["a.md"]

    assert refused((record + member()) * 300) == "archive_invalid"  # about 18 MiB


def test_global_headers_are_capped_much_lower():
    # global headers accumulate and are copied onto every later member; git writes one, tiny
    raw = b"".join(pax(f"k{i}", "v" * 1000, tarfile.XGLTYPE) + member() for i in range(5))

    assert refused(raw) == "archive_invalid"


def old_gnu_sparse():
    block = bytearray(header("repo-main/s.md", tarfile.GNUTYPE_SPARSE))
    block[482] = 1  # more sparse map blocks follow
    block[148:156] = b" " * 8
    block[148:156] = b"%06o\0 " % sum(block)
    return bytes(block) + b"\0" * 512 + member()


@pytest.mark.parametrize(
    "raw",
    [
        old_gnu_sparse(),
        pax("GNU.sparse.map", "0,2") + member(),
        pax("GNU.sparse.size", "2") + member(),
        header("repo-main/PaxHeader", tarfile.XHDTYPE, 44)
        + padded(b"22 GNU.sparse.major=1\n22 GNU.sparse.minor=0\n")
        + member("repo-main/s.md", padded(b"1\n0\n2\n") + b"hi"),
    ],
    ids=["old-gnu", "pax-0.1", "pax-0.0", "pax-1.0"],
)
def test_sparse_members_are_refused(raw):
    # their maps are read without bound inside `tarfile`; git archives never contain them
    assert refused(raw) == "archive_invalid"


class Hung(BaseException):
    """Not an `Exception`: `read_archive` must not be able to catch it (`TimeoutError` is an
    `OSError`, which it does)."""


@contextmanager
def deadline(seconds):
    def expire(signum, frame):
        raise Hung(f"still reading after {seconds}s")

    previous = signal.signal(signal.SIGALRM, expire)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


@pytest.mark.parametrize(
    "override",
    [pax("size", "0", tarfile.XGLTYPE), pax("GNU.sparse.realsize", "0")],
    ids=["global-size", "sparse-realsize"],
)
def test_unpacked_cap_uses_the_real_size_not_the_overridden_one(override):
    # `tarfile` skips by the header's size but reports the overridden one: without a cap on the
    # real position, the next step would "skip" 4 EiB, ten KiB at a time, even past the end
    raw = override + header("repo-main/a.bin", size=1 << 62) + END
    data = gzip.compress(raw)
    assert len(data) < 200

    with deadline(5), pytest.raises(SyncError) as err:
        read_archive(data, **kwargs(max_unpacked_bytes=4000))

    assert err.value.code == "archive_too_large"


def test_unpacked_cap_counts_data_hidden_behind_a_zero_size():
    # the same trick with data that is really there (a gzip bomb behind `size=0`)
    raw = pax("size", "0", tarfile.XGLTYPE) + header("repo-main/a.bin", size=1 << 20)
    raw += b"\0" * (1 << 20) + member() + END

    with deadline(5), pytest.raises(SyncError) as err:
        read_archive(gzip.compress(raw), **kwargs(max_unpacked_bytes=4000))

    assert err.value.code == "archive_too_large"


def test_members_are_not_cached(monkeypatch):
    opened = []
    original = tarfile.open

    def spy(*args, **kw):
        opened.append(original(*args, **kw))
        return opened[-1]

    data = make_tar([(f"{i}.md", "x") for i in range(20)])
    monkeypatch.setattr(git.tarfile, "open", spy)

    files, _ = read_archive(data, **kwargs())

    assert len(files) == 20 and opened[0].members == []


def test_a_renamed_tarfile_hook_is_loud(monkeypatch):
    git._check_tarfile_hooks()  # passes on this Python
    monkeypatch.delattr(tarfile.TarInfo, "_proc_member")

    with pytest.raises(ImportError, match="_proc_member"):
        git._check_tarfile_hooks()


def test_long_names_still_work():
    long_name = "docs/" + "d" * 150 + "/" + "f" * 120 + ".md"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as tar:
        info = tarfile.TarInfo(f"repo-main/{long_name}")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"hi"))

    files, _ = read_archive(gzip.compress(buffer.getvalue()), **kwargs())

    assert paths(files) == [long_name]


# --- discovery from a repository ---

OWNER_REPO = "acme/docs"
ARCHIVE = f"https://codeload.github.com/{OWNER_REPO}/tar.gz/main"


def config(**over):
    from app.api.responses import GitSourceConfig

    base = {
        "type": "git",
        "url": f"https://github.com/{OWNER_REPO}",
        "ref": "main",
        "paths": [],
        "max_files": 50,
    }
    return GitSourceConfig.model_validate({**base, **over})


def serve(services, data, url=ARCHIVE, content_type="application/x-gzip"):
    services.fetcher.pages = {url: FetchResult(url, data, content_type)}


def test_discover_builds_planned_items(services):
    serve(services, make_tar([("docs/a.md", "# A"), ("guide.rst", "G\n=")]))

    discovery = discover_git(services.fetcher, config(), 50, "SRC")

    assert services.fetcher.requested == [ARCHIVE]
    assert services.fetcher.limits == [settings.GIT_ARCHIVE_MAX_MB * MiB]
    assert discovery.errors == []
    first, second = discovery.items
    assert (first.uri, first.filename, first.kind) == (
        "git:SRC:docs/a.md",
        "acme/docs/docs/a.md",
        "git",
    )
    assert first.display_url == "https://github.com/acme/docs/blob/main/docs/a.md"
    assert (first.content, first.upload_ext) == (b"# A", "md")
    assert (second.upload_ext, second.filename) == ("rst", "acme/docs/guide.rst")


def test_discover_respects_paths_and_the_smaller_cap(services):
    data = make_tar([(f"docs/{i}.md", str(i)) for i in range(5)] + [("other/x.md", "x")])
    serve(services, data)

    discovery = discover_git(services.fetcher, config(paths=["docs"], max_files=4), 2, "SRC")

    assert [i.uri for i in discovery.items] == ["git:SRC:docs/0.md", "git:SRC:docs/1.md"]


def test_archive_download_cap(services):
    services.fetcher.pages = {ARCHIVE: FetchError("too_large", "response is larger than 1 byte")}

    with pytest.raises(SyncError) as info:
        discover_git(services.fetcher, config(), 50, "SRC")
    assert info.value.code == "archive_too_large"


def test_missing_repo_404(services):
    services.fetcher.pages = {ARCHIVE: FetchError("http_404", "server answered 404")}

    with pytest.raises(SyncError) as info:
        discover_git(services.fetcher, config(), 50, "SRC")
    assert (info.value.code, info.value.message) == (
        "repository_not_found",
        "public repository or ref not found",
    )


def test_other_http_errors_and_html_pages_fail_the_run(services):
    services.fetcher.pages = {ARCHIVE: FetchError("http_403", "server answered 403")}
    with pytest.raises(SyncError) as info:
        discover_git(services.fetcher, config(), 50, "SRC")
    assert info.value.code == "repository_unreadable"

    # a private GitLab repository redirects to its sign-in page, which answers 200 with HTML
    gl = "https://gitlab.com/g/r/-/archive/main/r-main.tar.gz"
    serve(services, b"<html>sign in</html>", url=gl, content_type="text/html")
    with pytest.raises(SyncError) as info:
        discover_git(services.fetcher, config(url="https://gitlab.com/g/r"), 50, "SRC")
    assert info.value.code == "repository_not_found"


def test_unsafe_archive_address_fails_the_run(services):
    from app.core.net import UnsafeURLError

    services.fetcher.pages = {ARCHIVE: UnsafeURLError("private address")}

    with pytest.raises(SyncError) as info:
        discover_git(services.fetcher, config(), 50, "SRC")
    assert info.value.code == "unsafe_url"


def test_host_no_longer_allowed_fails_the_run(services, monkeypatch):
    monkeypatch.setattr(settings, "GIT_HOSTS", ["gitlab.com"])

    with pytest.raises(SyncError) as info:
        discover_git(services.fetcher, config(), 50, "SRC")
    assert info.value.code == "invalid_source"
    assert services.fetcher.requested == []


# --- a sync run ---

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
PID = str(ObjectId())


class Recorder:
    def __init__(self):
        self.calls = []

    def ingest(self, document_id, version):
        self.calls.append(("ingest", document_id, version))

    def delete_document(self, document_id):
        self.calls.append(("delete_document", document_id))


def test_git_source_end_to_end(sync_db, services, tmp_path):
    sync_db.projects.insert_one({"_id": ObjectId(PID), "user_id": "u", "name": "p"})
    cfg = config().model_dump()
    source_id = str(
        sync_db.sources.insert_one(
            {
                "project_id": PID,
                "user_id": "u",
                "type": "git",
                "key": "git:github.com/acme/docs@main",
                "config": cfg,
                "sync": {"schedule": "weekly", "status": "queued", "run_id": "r1", "stats": {}},
                "created_at": NOW,
            }
        ).inserted_id
    )

    def sync_once(run_id):
        enqueue = Recorder()
        stats = run_sync(sync_db, services, source_id, run_id, NOW, enqueue, str(tmp_path))
        return stats, enqueue

    serve(services, make_tar([("docs/a.md", "# A\n\nalpha"), ("docs/b.md", "# B\n\nbeta")]))
    stats, enqueue = sync_once("r1")

    docs = {d["uri"]: d for d in sync_db.documents.find({"source_id": source_id})}
    a, b = docs[f"git:{source_id}:docs/a.md"], docs[f"git:{source_id}:docs/b.md"]
    assert (stats.found, stats.queued) == (2, 2) and len(enqueue.calls) == 2
    assert (a["kind"], a["filename"], a["upload_ext"]) == ("git", "acme/docs/docs/a.md", "md")
    assert a["display_url"] == "https://github.com/acme/docs/blob/main/docs/a.md"
    assert (tmp_path / f"{a['_id']}-v1.md").read_bytes() == b"# A\n\nalpha"
    assert (tmp_path / f"{b['_id']}-v1.md").read_bytes() == b"# B\n\nbeta"
    source = sync_db.sources.find_one({"_id": ObjectId(source_id)})
    assert source["sync"]["status"] == "idle" and source["sync"]["error"] is None

    # the pipeline would mark both ready with their text hash; then a file is edited, one is not
    from app.ingest.extract import extract, text_hash

    for doc, text in ((a, b"# A\n\nalpha"), (b, b"# B\n\nbeta")):
        sync_db.documents.update_one(
            {"_id": doc["_id"]},
            {
                "$set": {
                    "status": "ready",
                    "content_hash": text_hash(extract(text, "text/markdown", "x.md")),
                }
            },
        )
    sync_db.sources.update_one({"_id": ObjectId(source_id)}, {"$set": {"sync.status": "queued"}})
    serve(services, make_tar([("docs/a.md", "# A\n\nalpha"), ("docs/b.md", "# B\n\nbeta EDITED")]))

    stats, enqueue = sync_once("r1")

    assert (stats.unchanged, stats.queued) == (1, 1)
    assert enqueue.calls == [("ingest", str(b["_id"]), 2)]
    assert (tmp_path / f"{b['_id']}-v2.md").read_bytes() == b"# B\n\nbeta EDITED"

    # a removed file is deleted (one of two vanishing is exactly half: allowed)
    sync_db.sources.update_one({"_id": ObjectId(source_id)}, {"$set": {"sync.status": "queued"}})
    serve(services, make_tar([("docs/a.md", "# A\n\nalpha")]))

    stats, enqueue = sync_once("r1")

    assert stats.removed == 1 and ("delete_document", str(b["_id"])) in enqueue.calls
    assert sync_db.documents.find_one({"_id": b["_id"]})["status"] == "deleting"


def test_archive_download_cap_fails_the_run(sync_db, services, tmp_path):
    sync_db.projects.insert_one({"_id": ObjectId(PID), "user_id": "u", "name": "p"})
    source_id = str(
        sync_db.sources.insert_one(
            {
                "project_id": PID,
                "user_id": "u",
                "type": "git",
                "key": "k",
                "config": config().model_dump(),
                "sync": {"schedule": "off", "status": "queued", "run_id": "r1", "stats": {}},
                "created_at": NOW,
            }
        ).inserted_id
    )
    services.fetcher.pages = {ARCHIVE: FetchError("too_large", "too big")}

    run_sync(sync_db, services, source_id, "r1", NOW, Recorder(), str(tmp_path))

    sync = sync_db.sources.find_one({"_id": ObjectId(source_id)})["sync"]
    assert sync["status"] == "failed" and sync["error"]["code"] == "archive_too_large"
    assert sync_db.documents.count_documents({}) == 0
