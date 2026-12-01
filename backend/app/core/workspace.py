"""Who is calling, and in which workspace.

A workspace is one person (personal) or one Clerk organization. The session token says which.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Principal:
    user_id: str
    org_id: str | None = None
    org_role: str | None = None  # "admin", "member" or another Clerk role (no "org:" prefix)

    @property
    def can_manage(self) -> bool:
        """Personal workspaces are managed by their owner; organizations by their admins."""
        return self.org_id is None or self.org_role == "admin"

    def project_filter(self) -> dict:
        """The Mongo filter for the projects this workspace can see."""
        if self.org_id is not None:
            return {"org_id": self.org_id}
        # `None` also matches projects with no `org_id` field (everything created before v2.1).
        return {"user_id": self.user_id, "org_id": None}
