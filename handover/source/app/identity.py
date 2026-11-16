"""Who is acting: the signed-in user for web/Teams requests, or the service identity for background jobs."""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field

from . import config

ROLE_USER = "Approvals.User"
ROLE_APPROVER = "Approvals.Approver"
ROLE_ADMIN = "Approvals.Admin"


@dataclass(frozen=True)
class User:
    oid: str
    upn: str
    name: str
    roles: frozenset[str] = field(default_factory=frozenset)
    # Access token for this app's API, kept server-side as the on-behalf-of assertion for downstream calls.
    assertion: str | None = field(default=None, repr=False, compare=False)

    @property
    def is_approver(self) -> bool:
        return ROLE_APPROVER in self.roles

    @property
    def is_admin(self) -> bool:
        return ROLE_ADMIN in self.roles


def demo_user() -> User:
    """Access-key mode: the configured demo approver with every role."""
    return User(oid="demo", upn=config.APPROVER_UPN, name=config.APPROVER_NAME,
                roles=frozenset({ROLE_USER, ROLE_APPROVER, ROLE_ADMIN}))


SERVICE = User(oid="service", upn="nightly-review@service", name="Nightly review job", roles=frozenset({ROLE_USER}))

_current: ContextVar[User | None] = ContextVar("current_user", default=None)


def set_current(user: User | None):
    return _current.set(user)


def reset(token) -> None:
    _current.reset(token)


def current() -> User:
    return _current.get() or demo_user()


def upn() -> str:
    return current().upn


def name() -> str:
    return current().name
