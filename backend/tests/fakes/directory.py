from app.ports import DirectoryUnavailable


class FakeDirectory:
    """A `MembershipDirectory` over a set of `(user_id, org_id)` pairs; `down` makes it fail."""

    def __init__(self, memberships: set[tuple[str, str]] | None = None, down: bool = False):
        self.memberships = set(memberships or ())
        self.down = down
        self.calls: list[tuple[str, str]] = []

    async def is_member(self, user_id: str, org_id: str) -> bool:
        self.calls.append((user_id, org_id))
        if self.down:
            raise DirectoryUnavailable("directory is down")
        return (user_id, org_id) in self.memberships
