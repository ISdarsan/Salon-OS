"""Route authorization registry and approved role-access matrix for the CURRENT six-role system (Role rework S-1).

These tests fail when someone adds a route without deciding who may call it, removes or changes a guard, or changes a
role's permission bundle, so access can never change silently. See tests/authz_registry.py for how to update them.
"""

import json
import os
from typing import Any

import pytest
from fastapi import APIRouter, Depends
from sqlalchemy import Connection, text

from app.api.deps import require_branch_permission, require_org_member, require_org_permission
from tests import authz_registry as ar

UPDATE = os.environ.get("UPDATE_AUTHZ_MATRIX") == "1"


@pytest.fixture(scope="module")
def routes() -> list[ar.RouteInfo]:
    return ar.discover_routes()


@pytest.fixture(scope="module")
def registry() -> dict[str, dict[str, Any]]:
    return ar.load_registry()


# =========================================================================== discovery is complete
def test_route_discovery_agrees_with_the_applications_own_route_table(
    routes: list[ar.RouteInfo],
) -> None:
    """If a router were included some way this test cannot see, the application's OpenAPI schema would differ."""
    assert {info.key for info in routes} == ar.openapi_routes()


def test_there_is_a_substantial_route_table(routes: list[ar.RouteInfo]) -> None:
    assert len(routes) >= 170  # guards against a discovery bug that silently finds (almost) nothing


# =========================================================================== every route is classified
def test_every_route_is_classified_and_no_classification_is_stale(
    routes: list[ar.RouteInfo], registry: dict[str, dict[str, Any]]
) -> None:
    problems = ar.classification_problems(routes, registry)
    assert not problems, "\n" + "\n".join(problems)


def test_every_classification_is_complete(
    admin: Connection, registry: dict[str, dict[str, Any]]
) -> None:
    known = {row[0] for row in admin.execute(text("SELECT key FROM salonos.permissions"))}
    problems = [p for entry in registry.values() for p in ar.entry_problems(entry, known)]
    assert not problems, "\n" + "\n".join(problems)


def test_the_protection_in_the_code_matches_the_classification(
    routes: list[ar.RouteInfo], registry: dict[str, dict[str, Any]]
) -> None:
    problems = [
        p
        for info in routes
        if info.key in registry
        for p in ar.protection_problems(info, registry[info.key])
    ]
    assert not problems, "\n" + "\n".join(problems)


def test_documented_exceptions_are_exactly_the_expected_ones(
    registry: dict[str, dict[str, Any]],
) -> None:
    """Public, self-service and any-member routes are deliberate and few. Adding one must be a conscious decision."""
    exceptions = {
        key: e["enforcement"] for key, e in registry.items() if e["enforcement"] in ar.EXCEPTIONS
    }
    assert exceptions == {
        "GET /health": "public",
        "GET /ready": "public",
        "GET /me": "authenticated",
        "GET /context": "authenticated",
        "GET /organizations/{organization_id}/me/staff": "self",
        "GET /organizations/{organization_id}/leave-types": "member",
        # Phase 8: the financial policy (limits, payroll date) and the category names are readable by members so
        # screens can explain limits and anyone allowed to record an expense can pick a category.
        "GET /organizations/{organization_id}/finance/settings": "member",
        "GET /organizations/{organization_id}/expense-categories": "member",
        "POST /portal/enroll": "authenticated",
        # Stage 4: anonymous booking. Off unless PUBLIC_BOOKING_ENABLED; every handler runs as the table-less
        # `salonos_public` role and reaches data only through allow-listed database functions.
        "GET /public/{slug}/branches": "public",
        "GET /public/{slug}/branches/{branch_id}/services": "public",
        "GET /public/{slug}/branches/{branch_id}/stylists": "public",
        "GET /public/{slug}/branches/{branch_id}/slots": "public",
        "POST /public/{slug}/otp/request": "public",
        "POST /public/{slug}/otp/verify": "public",
        "POST /public/{slug}/bookings": "public",
        "GET /booking-links/{token}": "public",
        "POST /booking-links/{token}/cancel": "public",
        "POST /booking-links/{token}/change-request": "public",
        "GET /review-links/{token}": "public",
        "POST /review-links/{token}": "public",
    }


# =========================================================================== the detector itself works
def test_the_detector_flags_a_new_unclassified_route(registry: dict[str, dict[str, Any]]) -> None:
    router = APIRouter(prefix="/organizations/{organization_id}")

    @router.get("/a-brand-new-route")
    def brand_new() -> dict[str, str]:
        return {}

    problems = ar.classification_problems(ar.discover_routes([router]), {})
    assert any(
        "UNCLASSIFIED ROUTE GET /organizations/{organization_id}/a-brand-new-route" in p
        for p in problems
    )
    # and the failure tells the developer what to add
    assert "tests/authz/route_registry.json" in problems[0]


def test_the_detector_flags_a_removed_or_changed_guard(registry: dict[str, dict[str, Any]]) -> None:
    router = APIRouter(prefix="/organizations/{organization_id}")

    @router.post("/guarded", dependencies=[Depends(require_org_permission("branch.manage"))])
    def guarded() -> dict[str, str]:
        return {}

    @router.post("/loosened", dependencies=[Depends(require_org_member)])
    def loosened() -> dict[str, str]:
        return {}

    @router.post("/branch-level", dependencies=[Depends(require_branch_permission("invoice.read"))])
    def branch_level(branch_id: str) -> dict[str, str]:
        return {}

    infos = {i.handler: i for i in ar.discover_routes([router])}
    approved = {
        "method": "POST",
        "handler": "guarded",
        "enforcement": "route",
        "permissions": ["branch.manage"],
        "level": "org",
    }
    assert ar.protection_problems(infos["guarded"], approved) == []
    # the guard was loosened to "any member" but the registry still says it needs branch.manage
    loosened_entry = {**approved, "handler": "loosened"}
    assert any(
        "route guard requires []" in p
        for p in ar.protection_problems(infos["loosened"], loosened_entry)
    )
    # the permission changed
    assert ar.protection_problems(infos["guarded"], {**approved, "permissions": ["invoice.read"]})
    # the level changed (org -> branch)
    assert ar.protection_problems(
        infos["branch_level"],
        {**approved, "handler": "branch_level", "permissions": ["invoice.read"]},
    )
    # a route claiming to be an exception that quietly gained a permission guard is caught
    exception_entry = {**approved, "enforcement": "public", "permissions": [], "level": None}
    assert any(
        "now has a route guard" in p
        for p in ar.protection_problems(infos["guarded"], exception_entry)
    )


def test_the_detector_rejects_incomplete_classifications() -> None:
    known = {"branch.manage"}
    base: dict[str, Any] = {
        "method": "GET", "path": "/x", "handler": "x", "action": "View",
        "enforcement": "route", "permissions": ["branch.manage"], "level": "org", "note": "",
    }  # fmt: skip
    assert ar.entry_problems(base, known) == []
    assert ar.entry_problems({**base, "action": "Frobnicate"}, known)
    assert ar.entry_problems({**base, "permissions": ["no.such.permission"]}, known)
    assert ar.entry_problems(
        {**base, "permissions": [], "level": None}, known
    )  # guarded route with no permission
    assert ar.entry_problems(
        {**base, "enforcement": "public", "permissions": [], "level": None, "note": ""}, known
    )
    assert ar.entry_problems({**base, "level": None}, known)
    incomplete = dict(base)
    del incomplete["action"]
    assert ar.entry_problems(incomplete, known)


# =========================================================================== the approved role-access matrix
def _compare_or_update(path: Any, actual: dict[str, Any], what: str) -> None:
    if UPDATE:
        path.write_text(
            json.dumps(actual, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        pytest.skip(
            f"{what} rewritten because UPDATE_AUTHZ_MATRIX=1: review the diff before committing it"
        )
    approved = json.loads(path.read_text(encoding="utf-8"))
    if approved == actual:
        return
    changed = sorted(k for k in set(approved) | set(actual) if approved.get(k) != actual.get(k))
    lines = [f"  {k}: approved={approved.get(k)!r} now={actual.get(k)!r}" for k in changed[:40]]
    pytest.fail(
        f"The {what} changed ({len(changed)} entries). If this is intentional, run the tests with "
        f"UPDATE_AUTHZ_MATRIX=1 and review the diff:\n" + "\n".join(lines)
    )


def test_role_bundles_are_unchanged(admin: Connection) -> None:
    """The exact permission bundle and scopes of each of the six current roles."""
    _compare_or_update(ar.BUNDLES_FILE, ar.role_bundles(admin), "role permission bundles")


def test_role_access_matrix_is_unchanged(
    admin: Connection, registry: dict[str, dict[str, Any]]
) -> None:
    """Which of the six roles pass the permission check of each route (O M R A S C = owner, manager, receptionist...)."""
    matrix = ar.role_matrix(registry, ar.role_bundles(admin))
    _compare_or_update(ar.MATRIX_FILE, matrix, "role access matrix")
