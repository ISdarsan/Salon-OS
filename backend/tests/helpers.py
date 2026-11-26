"""Test helpers: JWT minting and a seeded multi-tenant 'world'. No real people or businesses."""

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import Connection, text

from app.core.security import JWTVerifier

TEST_ISSUER = "https://test-project.example.test/auth/v1"
TEST_AUDIENCE = "authenticated"


class StaticKeyProvider:
    """Signing-key provider for tests: always returns the test public key."""

    def __init__(self, public_key: Any) -> None:
        self._public_key = public_key

    def get_key(self, token: str) -> Any:
        return self._public_key


@dataclass(frozen=True)
class KeyPair:
    private_key: ec.EllipticCurvePrivateKey

    @property
    def public_key(self) -> ec.EllipticCurvePublicKey:
        return self.private_key.public_key()


def new_key_pair() -> KeyPair:
    return KeyPair(ec.generate_private_key(ec.SECP256R1()))


def make_verifier(keys: KeyPair, *, hs256_secret: str | None = None) -> JWTVerifier:
    return JWTVerifier(
        issuer=TEST_ISSUER,
        audience=TEST_AUDIENCE,
        leeway_seconds=0,
        key_provider=StaticKeyProvider(keys.public_key),
        hs256_secret=hs256_secret,
    )


def make_token(
    keys: KeyPair,
    sub: uuid.UUID | str,
    *,
    email: str | None = None,
    expires_in: int = 3600,
    audience: str = TEST_AUDIENCE,
    issuer: str = TEST_ISSUER,
    role: str = "authenticated",
    extra: dict[str, Any] | None = None,
    omit: tuple[str, ...] = (),
    headers: dict[str, Any] | None = None,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": str(sub),
        "aud": audience,
        "iss": issuer,
        "iat": now,
        "exp": now + expires_in,
        "role": role,
    }
    if email:
        payload["email"] = email
    if extra:
        payload.update(extra)
    for key in omit:
        payload.pop(key, None)
    return jwt.encode(payload, keys.private_key, algorithm="ES256", headers=headers)


@dataclass(frozen=True)
class Person:
    profile_id: uuid.UUID
    auth_user_id: uuid.UUID
    email: str


@dataclass(frozen=True)
class World:
    """Two organizations; org A has two branches. Everyone has a different, realistic-looking scope."""

    org_a: uuid.UUID
    org_b: uuid.UUID
    branch_a1: uuid.UUID
    branch_a2: uuid.UUID
    branch_b1: uuid.UUID
    owner_a: Person
    manager_a1: Person
    accountant_a_all: Person
    accountant_a_a2: Person
    staff_a1: Person
    customer_a: Person
    owner_b: Person
    no_access: Person  # signed in, has a profile, but no memberships


def _scalar(connection: Connection, sql: str, **params: Any) -> Any:
    value: Any = connection.execute(text(sql), params).scalar_one()
    return value


def _person(connection: Connection, label: str) -> Person:
    auth_id = uuid.uuid4()
    email = f"{label}.{auth_id.hex[:8]}@example.test"
    profile_id: uuid.UUID = _scalar(
        connection,
        "INSERT INTO salonos.user_profiles (auth_user_id, full_name, email) VALUES (:a, :n, :e) RETURNING id",
        a=auth_id,
        n=label.replace("_", " ").title(),
        e=email,
    )
    return Person(profile_id=profile_id, auth_user_id=auth_id, email=email)


def _grant(
    connection: Connection,
    person: Person,
    org: uuid.UUID,
    role: str,
    branch: uuid.UUID | None = None,
) -> None:
    connection.execute(
        text(
            "INSERT INTO salonos.memberships (organization_id, branch_id, user_id, role_id) "
            "SELECT :o, :b, :u, id FROM salonos.roles WHERE key = :r"
        ),
        {"o": org, "b": branch, "u": person.profile_id, "r": role},
    )


def seed_world(connection: Connection) -> World:
    """Create an isolated world through the owner connection (bypasses RLS on purpose)."""
    tag = uuid.uuid4().hex[:8]
    org_a = _scalar(
        connection,
        "INSERT INTO salonos.organizations (name, slug) VALUES (:n, :s) RETURNING id",
        n="Test Org A",
        s=f"org-a-{tag}",
    )
    org_b = _scalar(
        connection,
        "INSERT INTO salonos.organizations (name, slug) VALUES (:n, :s) RETURNING id",
        n="Test Org B",
        s=f"org-b-{tag}",
    )

    def branch(org: uuid.UUID, name: str, code: str) -> uuid.UUID:
        created: uuid.UUID = _scalar(
            connection,
            "INSERT INTO salonos.branches (organization_id, name, branch_code, city) "
            "VALUES (:o, :n, :c, 'Testville') RETURNING id",
            o=org,
            n=name,
            c=code,
        )
        return created

    a1 = branch(org_a, "Test Branch A1", "A1")
    a2 = branch(org_a, "Test Branch A2", "A2")
    b1 = branch(org_b, "Test Branch B1", "B1")

    owner_a = _person(connection, "owner_a")
    manager_a1 = _person(connection, "manager_a1")
    accountant_all = _person(connection, "accountant_all")
    accountant_a2 = _person(connection, "accountant_a2")
    staff_a1 = _person(connection, "staff_a1")
    customer_a = _person(connection, "customer_a")
    owner_b = _person(connection, "owner_b")
    no_access = _person(connection, "no_access")

    _grant(connection, owner_a, org_a, "owner")
    _grant(connection, manager_a1, org_a, "branch_manager", a1)
    _grant(connection, accountant_all, org_a, "accountant")
    _grant(connection, accountant_a2, org_a, "accountant", a2)
    _grant(connection, staff_a1, org_a, "staff", a1)
    _grant(connection, customer_a, org_a, "customer")
    _grant(connection, owner_b, org_b, "owner")

    return World(
        org_a=org_a,
        org_b=org_b,
        branch_a1=a1,
        branch_a2=a2,
        branch_b1=b1,
        owner_a=owner_a,
        manager_a1=manager_a1,
        accountant_a_all=accountant_all,
        accountant_a_a2=accountant_a2,
        staff_a1=staff_a1,
        customer_a=customer_a,
        owner_b=owner_b,
        no_access=no_access,
    )


def affected_rows(result: Any) -> int:
    """Rows changed by an UPDATE/DELETE executed through a Session (Result has no typed rowcount)."""
    return int(result.rowcount)


@contextmanager
def legacy_holders(connection: Connection) -> Iterator[None]:
    """Seed data the way it exists today: several managers at one branch, several HR or Accountant holders.

    The single-holder trigger (migration 0023) only checks rows being written, so older data keeps working; tests that
    exercise exactly that legacy shape switch the trigger off for the seeding only."""
    was_on = connection.execute(
        text(
            "SELECT tgenabled <> 'D' FROM pg_trigger WHERE tgname = 'trg_memberships_single_holder'"
        )
    ).scalar_one()
    connection.execute(
        text("ALTER TABLE salonos.memberships DISABLE TRIGGER trg_memberships_single_holder")
    )
    try:
        yield
    finally:
        if was_on:  # a test that already switched it off (the `legacy_seats` fixture) keeps it off
            connection.execute(
                text("ALTER TABLE salonos.memberships ENABLE TRIGGER trg_memberships_single_holder")
            )


@contextmanager
def legacy_overlaps(connection: Connection) -> Iterator[None]:
    """Arrange bookings that overlap for one stylist, the way data from before migration 0024 can.

    The overlap guard only checks rows being written, so such rows stay readable and editable; a test that needs one
    (reports over old data, for instance) switches the guard off for the arranging statements only."""
    connection.execute(
        text("ALTER TABLE salonos.appointments DISABLE TRIGGER trg_appointments_no_overlap")
    )
    try:
        yield
    finally:
        connection.execute(
            text("ALTER TABLE salonos.appointments ENABLE TRIGGER trg_appointments_no_overlap")
        )
