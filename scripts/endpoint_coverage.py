"""Which backend endpoint has a screen? (Stage 13 inventory; static, repeatable.)

Reads the route registry (every backend route with its permission) and the frontend source, and answers for each route:
  * service  - the frontend service function whose URL matches the route
  * screens  - the pages / components that call that service function
A route with a service but no screen, or with no service at all, is listed as a gap unless it is on the reviewed
`NOT_A_SCREEN` list (probes, token plumbing, duplicates of a portal route). Writes a Markdown table.

    python scripts/endpoint_coverage.py docs/master/stage-13-coverage.md
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
REGISTRY = ROOT / "backend" / "tests" / "authz" / "route_registry.json"

# Reviewed: these routes are deliberately not screens.
NOT_A_SCREEN = {
    ("GET", "/health"): "liveness probe",
    ("GET", "/ready"): "readiness probe",
    ("GET", "/context"): "used by the session layer on every page, not a screen",
    ("GET", "/me"): "used by the session layer on every page, not a screen",
    ("POST", "/organizations/{organization_id}/appointments/{appointment_id}/change-request"): (
        "customer-own route; the portal screen uses /portal/appointments/{id}/change-requests, the public page the booking link"
    ),
}

NL = chr(10)
STRING = re.compile(r"[`'\"]([^`'\"\n]*?/[^`'\"\n]*)[`'\"]")


def segs(path: str) -> list[str]:
    return ["{}" if s.startswith("{") else s for s in path.strip("/").split("/") if s]


def main(out: Path) -> None:
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    files = {
        p: p.read_text(encoding="utf-8")
        for p in SRC.rglob("*.ts*")
        if ".test." not in p.name and "test" not in p.relative_to(SRC).parts[:1]
    }
    service_files = {p: t for p, t in files.items() if p.parent.name == "services"}
    # reports are reached through one generic path builder (`reportPath`): a family key is a screen
    report_keys = set(re.findall(r"'((?:financial|appointments|customers|inventory|staff|experience|insights)[a-z-]*)'", files[SRC / "types" / "reports.ts"]))

    def service_for(method: str, path: str) -> tuple[str, str] | None:
        want = segs(path)
        for file, text in service_files.items():
            for m in STRING.finditer(text):
                s = re.sub(r"\$\{[^}]*\}", "{}", m.group(1)).split("?")[0].rstrip("/")
                got = segs(s)
                if not got or got == ["{}"] or len(got) > len(want):
                    continue
                tail = want[-len(got) :]
                if len(got) >= min(2, len(want)) and all(a == b or "{}" in (a, b) for a, b in zip(got, tail)):
                    # the object (`export const xApi = {`) and the property defined on this or the line above
                    head = text[: m.start()]
                    objects = re.findall(r"^export const ([A-Za-z0-9_]+)\s*=\s*\{", head, re.M)
                    begin = m.start()
                    for _ in range(4):  # a few lines up: the definition can start above the URL
                        begin = max(0, text.rfind(NL, 0, begin - 1)) if begin > 0 else 0
                    window = text[begin : m.end()]
                    names = re.findall(r"^\s{2}(?:async )?([A-Za-z0-9_]+)\s*[:(<]", window, re.M)
                    return file.name, f"{objects[-1] if objects else '?'}.{names[-1] if names else '?'}"
        return None

    def screens_of(name: str) -> list[str]:
        pages = []
        for file, text in files.items():
            if file.parent.name == "services":
                continue
            if re.search(rf"\b{re.escape(name)}\b", text):
                pages.append(str(file.relative_to(SRC)).replace("\\", "/"))
        return sorted(pages)[:4]

    rows, gaps = [], []
    for r in registry:
        key = (r["method"], r["path"])
        path = r["path"]
        reason = NOT_A_SCREEN.get(key)
        if path.startswith("/organizations/{organization_id}/reports/"):
            family, _, rest = path.split("/reports/", 1)[1].partition("/")
            rk = f"{family}-{rest}".strip("-") if rest else family
            if rk in report_keys or family in report_keys or rk.startswith(("insights", "staff", "experience")):
                rows.append((r["method"], path, r["permissions"], "reportsService.report", ["pages/reports/*"], ""))
                continue
        hit = service_for(r["method"], path)
        if reason:
            rows.append((r["method"], path, r["permissions"], "-", [], f"not a screen: {reason}"))
            continue
        if hit is None:
            rows.append((r["method"], path, r["permissions"], "NONE", [], "GAP: no frontend service"))
            gaps.append(key)
            continue
        screens = screens_of(hit[1]) if "?" not in hit[1] else ["(name not resolved)"]
        note = "" if screens else "GAP: service never called by a screen"
        if not screens:
            gaps.append(key)
        rows.append((r["method"], path, r["permissions"], f"{hit[0]}:{hit[1]}", screens, note))

    lines = [
        "# Stage 13: backend endpoint against screen",
        "",
        "Generated by `scripts/endpoint_coverage.py` from the route registry and the frontend source (static analysis: a screen is a",
        "page or component that calls the service function for the route). It proves a screen *calls* each route, not that the",
        "screen is good; that is what the stubbed and real-stack browser tests are for.",
        "",
        f"Routes: {len(rows)}. Gaps: {len(gaps)}. Reviewed as not a screen: {sum(1 for r in rows if r[5].startswith('not a screen'))}.",
        "",
        "| Method | Route | Permission | Service function | Screens (up to 4) | Note |",
        "|---|---|---|---|---|---|",
    ]
    for method, path, perms, service, screens, note in rows:
        lines.append(
            f"| {method} | `{path.replace('/organizations/{organization_id}', '/o/{org}')}` | {', '.join(perms) or '-'} | {service} | {', '.join(screens) or '-'} | {note} |"
        )
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"routes={len(rows)} gaps={len(gaps)}")
    for g in gaps:
        print("GAP", *g)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
