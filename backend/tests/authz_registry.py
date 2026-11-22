"""Route authorization registry (Role rework stage S-1).

Every HTTP route of the real FastAPI application must be CLASSIFIED in `tests/authz/route_registry.json`: its action
class, how it is protected, which permission(s) and at what level. `tests/test_authz_registry.py` fails when

  * a route exists that is not classified (a newly added route),
  * a classified route no longer exists,
  * the protection the code actually has differs from the classification (a guard removed or changed),
  * the role access matrix that follows from the classification and the CURRENT role bundles differs from the approved
    matrix in `tests/authz/role_matrix.json`.

Enforcement kinds (the registry's `enforcement` field):

  route          a dependency on the route requires the permission (the common case)
  handler        the route function itself checks the permission (the route only requires organization membership)
  service        the service function the route calls checks the permission
  member         any member of the organization may call it. Documented exception: `note` says why
  self           the caller's own record only (the data is scoped by identity). Documented exception
  authenticated  any signed-in user (identity endpoints, self-enrolment). Documented exception
  public         no authentication at all (health checks). Documented exception

Level (for permission-guarded routes): `org` = an organization-wide grant is required (a branch-only role fails it),
`branch` = the permission at that branch or organization-wide, `any` = the permission in any scope (database
row-level security then narrows the rows to the caller's branches).

Add a route => add its entry (the failing test prints a ready-to-paste suggestion). Change a role bundle or a guard on
purpose => run the tests with UPDATE_AUTHZ_MATRIX=1 to rewrite the approved matrix, and review the diff.
"""

import ast
import contextlib
import importlib
import inspect
import json
import pkgutil
import re
import textwrap
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi.routing import APIRoute

DATA = Path(__file__).resolve().parent / "authz"
REGISTRY_FILE = DATA / "route_registry.json"
MATRIX_FILE = DATA / "role_matrix.json"
BUNDLES_FILE = DATA / "role_bundles.json"

API_PREFIX = "/api/v1"
ACTIONS = {
    "View",
    "Create",
    "Edit",
    "Cancel/Delete",
    "Approve/Execute",
    "Reverse",
    "Export/Report",
    "Configure",
}
ENFORCEMENTS = {"route", "handler", "service", "member", "self", "authenticated", "public"}
LEVELS = {"org", "branch", "any"}
EXCEPTIONS = {"member", "self", "authenticated", "public"}  # these need a written `note`
ROLES = ["owner", "branch_manager", "receptionist", "accountant", "staff", "customer"]
# Also in the approved bundle golden (but not a column of the access matrix): the technical delegation role.
GOLDEN_EXTRA_ROLES = [
    "delegate_staff_admin",
    "front_desk",
    "addon_billing_desk",
    "addon_booking_desk",
    "addon_financial_reports",
    "addon_hr",
    "addon_accountant",
]

_LEVEL_BY_GUARD = {
    "require_org_permission": "org",
    "require_branch_permission": "branch",
    "require_any_org_permission": "any",
    "require_any_org_permission_of": "any",
}


@dataclass
class RouteInfo:
    method: str
    path: str  # without the /api/v1 prefix
    handler: str
    module: str
    guard_permissions: list[str] = field(default_factory=list)
    guard_level: str | None = None
    membership_guard: bool = False
    handler_permissions: set[str] = field(default_factory=set)
    service_permissions: set[str] = field(default_factory=set)
    service_calls: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"


def _perm_values() -> dict[str, str]:
    from app.core.permissions import Perm

    return {
        name: value
        for name, value in vars(Perm).items()
        if name.isupper() and isinstance(value, str)
    }


def _closure_strings(call: Any) -> list[str]:
    found: list[str] = []
    for cell in call.__closure__ or ():
        value = cell.cell_contents
        if isinstance(value, str):
            found.append(value)
        elif isinstance(value, tuple):
            found += [item for item in value if isinstance(item, str)]
    return found


def _walk_dependencies(dependant: Any, info: RouteInfo) -> None:
    call = dependant.call
    qualname = getattr(call, "__qualname__", "")
    owner = qualname.split(".")[0]
    if owner in _LEVEL_BY_GUARD:
        info.guard_permissions += _closure_strings(call)
        info.guard_level = _LEVEL_BY_GUARD[owner]
    elif owner == "require_org_member":
        info.membership_guard = True
    for child in dependant.dependencies:
        _walk_dependencies(child, info)


def _perms_in(source: str) -> set[str]:
    values = _perm_values()
    return {values[name] for name in re.findall(r"\bPerm\.([A-Z_]+)", source) if name in values}


def _service_functions(handler: Any) -> list[Any]:
    """The service-layer functions a route handler calls (`module.function(...)` where module is under app.services)."""
    module = inspect.getmodule(handler)
    found: list[Any] = []
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(handler)))
    except (OSError, TypeError, SyntaxError):
        return found
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
        ):
            target = getattr(module, node.func.value.id, None)
            if inspect.ismodule(target) and target.__name__.startswith("app.services"):
                function = getattr(target, node.func.attr, None)
                if callable(function):
                    found.append(function)
    return found


def _with_helpers(function: Any, seen: set[Any] | None = None, depth: int = 0) -> str:
    """Source of a service function plus the same-module helper functions it calls (two levels)."""
    seen = seen if seen is not None else set()
    if function in seen or depth > 2:
        return ""
    seen.add(function)
    try:
        source = inspect.getsource(function)
    except (OSError, TypeError):
        return ""
    module = inspect.getmodule(function)
    text = source
    for name in set(re.findall(r"\b([A-Za-z_][A-Za-z_0-9]*)\(", source)):
        helper = getattr(module, name, None)
        if (
            inspect.isfunction(helper)
            and inspect.getmodule(helper) is module
            and helper is not function
        ):
            text += _with_helpers(helper, seen, depth + 1)
    return text


def _endpoint_routers() -> list[Any]:
    """Every APIRouter defined in a module of app.api.v1.endpoints (new modules are picked up automatically)."""
    from fastapi import APIRouter

    import app.api.v1.endpoints as package

    routers: list[Any] = []
    for module_info in pkgutil.iter_modules(package.__path__):
        module = importlib.import_module(f"{package.__name__}.{module_info.name}")
        for value in vars(module).values():
            if isinstance(value, APIRouter) and value not in routers:
                routers.append(value)
    return routers


def discover_routes(routers: list[Any] | None = None) -> list[RouteInfo]:
    """The real route table with the protection each route actually has in the code."""
    infos: list[RouteInfo] = []
    for router in routers if routers is not None else _endpoint_routers():
        for route in router.routes:
            if not isinstance(route, APIRoute):
                continue
            for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"}):
                info = RouteInfo(
                    method,
                    route.path,
                    route.endpoint.__name__,
                    route.endpoint.__module__.split(".")[-1],
                )
                _walk_dependencies(route.dependant, info)
                with contextlib.suppress(OSError, TypeError):
                    info.handler_permissions = _perms_in(inspect.getsource(route.endpoint))
                for function in _service_functions(route.endpoint):
                    owner_module = inspect.getmodule(function)
                    owner_name = owner_module.__name__.split(".")[-1] if owner_module else "?"
                    info.service_calls.append(f"{owner_name}.{function.__name__}")
                    info.service_permissions |= _perms_in(_with_helpers(function))
                infos.append(info)
    return sorted(infos, key=lambda i: (i.path, i.method))


def openapi_routes() -> set[str]:
    """(method, path) pairs published by the running application itself: an independent view of the route table."""
    from app.main import create_app

    schema = create_app().openapi()
    found: set[str] = set()
    for path, operations in schema["paths"].items():
        for method in operations:
            if method.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                found.add(f"{method.upper()} {path.removeprefix(API_PREFIX)}")
    return found


def load_registry() -> dict[str, dict[str, Any]]:
    entries = json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
    return {f"{e['method']} {e['path']}": e for e in entries}


def suggestion(info: RouteInfo) -> dict[str, Any]:
    """A starting point for a new registry entry (a human must review the action, level and note)."""
    permissions = sorted(set(info.guard_permissions))
    if permissions:
        enforcement, level = "route", info.guard_level
    elif info.handler_permissions:
        enforcement, level = "handler", "branch"
        permissions = sorted(info.handler_permissions)
    elif info.service_permissions:
        enforcement, level = "service", "branch"
        permissions = sorted(info.service_permissions)
    else:
        enforcement, level = "member" if info.membership_guard else "public", None
    action = {
        "GET": "View",
        "POST": "Create",
        "PUT": "Edit",
        "PATCH": "Edit",
        "DELETE": "Cancel/Delete",
    }[info.method]
    return {
        "method": info.method,
        "path": info.path,
        "handler": info.handler,
        "action": action,
        "enforcement": enforcement,
        "permissions": permissions,
        "level": level,
        "note": "TODO: explain (required for member/self/authenticated/public)"
        if enforcement in EXCEPTIONS
        else "",
    }


# --------------------------------------------------------------------------- the role access matrix
def role_bundles(connection: Any) -> dict[str, dict[str, Any]]:
    """Each current role: its scopes and its exact permission bundle, read from the database."""
    from sqlalchemy import text

    roles: dict[str, dict[str, Any]] = {
        r[0]: {"org_wide": bool(r[1]), "branch_scoped": bool(r[2]), "permissions": []}
        for r in connection.execute(
            text("SELECT key, allows_org_wide, allows_branch_scoped FROM salonos.roles")
        )
    }
    for key, permission in connection.execute(
        text(
            "SELECT r.key, p.key FROM salonos.role_permissions rp JOIN salonos.roles r ON r.id = rp.role_id "
            "JOIN salonos.permissions p ON p.id = rp.permission_id ORDER BY r.key, p.key"
        )
    ):
        roles[key]["permissions"].append(permission)
    return {k: roles[k] for k in [*ROLES, *GOLDEN_EXTRA_ROLES] if k in roles}


def role_matrix(
    registry: dict[str, dict[str, Any]], bundles: dict[str, dict[str, Any]]
) -> dict[str, str]:
    """Per route, six symbols in ROLES order: `Y` passes the permission check, `-` refused, `.` no permission check."""
    out: dict[str, str] = {}
    for key, entry in sorted(registry.items()):
        permissions = entry["permissions"]
        symbols = []
        for role in ROLES:
            if not permissions:
                symbols.append(".")
                continue
            bundle = bundles[role]
            held = any(p in bundle["permissions"] for p in permissions)
            if entry["level"] == "org" and not bundle["org_wide"]:
                held = False
            symbols.append("Y" if held else "-")
        out[key] = "".join(symbols)
    return out


def group_by_module(infos: list[RouteInfo]) -> dict[str, list[RouteInfo]]:
    grouped: dict[str, list[RouteInfo]] = defaultdict(list)
    for info in infos:
        grouped[info.module].append(info)
    return grouped


# --------------------------------------------------------------------------- comparing the code with the registry
def classification_problems(
    infos: list[RouteInfo], registry: dict[str, dict[str, Any]]
) -> list[str]:
    """Routes without a classification and classifications without a route."""
    problems: list[str] = []
    found = {info.key: info for info in infos}
    for key in sorted(set(found) - set(registry)):
        problems.append(
            f"UNCLASSIFIED ROUTE {key}: add an entry to tests/authz/route_registry.json, e.g. "
            + json.dumps(suggestion(found[key]))
        )
    for key in sorted(set(registry) - set(found)):
        problems.append(
            f"STALE REGISTRY ENTRY {key}: the route no longer exists, remove it from the registry"
        )
    return problems


def entry_problems(entry: dict[str, Any], known_permissions: set[str]) -> list[str]:
    """Is the classification itself complete and sensible?"""
    key = f"{entry.get('method')} {entry.get('path')}"
    problems: list[str] = []
    for field_name in (
        "method",
        "path",
        "handler",
        "action",
        "enforcement",
        "permissions",
        "level",
        "note",
    ):
        if field_name not in entry:
            problems.append(f"{key}: missing field '{field_name}'")
    if problems:
        return problems
    if entry["action"] not in ACTIONS:
        problems.append(f"{key}: action '{entry['action']}' is not one of {sorted(ACTIONS)}")
    if entry["enforcement"] not in ENFORCEMENTS:
        problems.append(
            f"{key}: enforcement '{entry['enforcement']}' is not one of {sorted(ENFORCEMENTS)}"
        )
    if entry["enforcement"] in EXCEPTIONS and not str(entry["note"]).strip():
        problems.append(
            f"{key}: a {entry['enforcement']} route is a documented exception and needs a written note"
        )
    if entry["enforcement"] in EXCEPTIONS and entry["permissions"]:
        problems.append(f"{key}: an exception route must not claim permissions")
    if entry["enforcement"] not in EXCEPTIONS and not entry["permissions"]:
        problems.append(f"{key}: a {entry['enforcement']} route must name its permission(s)")
    if entry["permissions"] and entry["level"] not in LEVELS:
        problems.append(f"{key}: level must be one of {sorted(LEVELS)}")
    if not entry["permissions"] and entry["level"] is not None:
        problems.append(f"{key}: level must be null when there is no permission")
    for permission in entry["permissions"]:
        if permission not in known_permissions:
            problems.append(f"{key}: unknown permission '{permission}'")
    if "TODO" in str(entry["note"]):
        problems.append(f"{key}: the note still says TODO")
    return problems


def protection_problems(info: RouteInfo, entry: dict[str, Any]) -> list[str]:
    """Does the protection the code actually has match the classification?"""
    problems: list[str] = []
    enforcement, declared = entry["enforcement"], set(entry["permissions"])
    key = info.key
    if entry["handler"] != info.handler:
        problems.append(
            f"{key}: handler is now '{info.handler}', registry says '{entry['handler']}'"
        )
    if enforcement == "route":
        if set(info.guard_permissions) != declared:
            problems.append(
                f"{key}: route guard requires {sorted(set(info.guard_permissions))}, registry says {sorted(declared)}"
            )
        if info.guard_level != entry["level"]:
            problems.append(
                f"{key}: route guard level is '{info.guard_level}', registry says '{entry['level']}'"
            )
    elif enforcement in ("handler", "service"):
        if info.guard_permissions:
            problems.append(
                f"{key}: has a route permission guard {sorted(set(info.guard_permissions))} but is classified '{enforcement}'"
            )
        if not info.membership_guard:
            problems.append(
                f"{key}: classified '{enforcement}' but the route has no organization-membership guard"
            )
        evidence = (
            info.handler_permissions if enforcement == "handler" else info.service_permissions
        )
        if not declared <= evidence:
            problems.append(
                f"{key}: classified '{enforcement}' with {sorted(declared)} but the code only references {sorted(evidence)}"
            )
    else:  # documented exceptions
        if info.guard_permissions:
            problems.append(
                f"{key}: classified '{enforcement}' (no permission) but now has a route guard {sorted(set(info.guard_permissions))}"
            )
        if enforcement == "member" and not info.membership_guard:
            problems.append(f"{key}: classified 'member' but has no organization-membership guard")
    return problems
