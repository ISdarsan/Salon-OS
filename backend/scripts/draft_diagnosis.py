"""Diagnose why case drafts come out empty, and compare local models on the SAME synthetic cases.

For each (case, model, repeat) it sends exactly what `case_reasoning.reason_about_case` sends (same system text, same JSON
schema, same token cap), keeps the model's RAW answer, and then applies the same validation as `llm_step.reason`.
It records: finish state, whether the draft field was filled, whether validation kept or rejected it and why, latency.
Everything is synthetic; the local Ollama is the only service contacted. No database is used.

    python scripts/draft_diagnosis.py --out ../docs/master/draft-diagnosis.json [--repeats 3] [--token-cap N]
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

from app.core.config import Settings
from app.services.agents.business import case_reasoning as cr
from app.services.agents.business import llm_step as ls
from app.services.llm.gateway import build_gateway
from app.services.llm.schema import inline_schema
from app.services.llm.types import LLMRequest

APPTS = [
    {"starts_at": "2031-03-04T10:00", "candidate_staff_ids": ["a"]},
    {"starts_at": "2031-03-04T15:00", "candidate_staff_ids": []},
]
CASES: dict[str, tuple[dict[str, Any], str]] = {
    "S2 customer notice": (
        {"scenario": "S2", "title": "t", "findings": {"appointments": APPTS, "reason": "on_leave"}},
        "customer_experience",
    ),
    "S3 follow-up": (
        {"scenario": "S3", "title": "t", "findings": {"rating": 2, "category": "Service"}},
        "customer_experience",
    ),
    "S5 win-back": (
        {
            "scenario": "S5",
            "title": "t",
            "findings": {
                "customers": [
                    {"days_since": 80, "reason": "gap_over_limit", "marketing_consent": True},
                    {"days_since": 95, "reason": "gap_over_limit", "marketing_consent": False},
                ],
                "open_slots": ["2031-03-05T10:00"],
            },
        },
        "customer_experience",
    ),
}


def build(case: dict[str, Any], agent: str, role: str) -> tuple[str, str, int]:
    task, candidates, kind = cr._BUILDERS[case["scenario"]](case["findings"], agent)
    payload = {
        "task": task,
        "branch_context": {"scenario": case["scenario"], "title": case["title"]},
        "candidates": [
            {
                "ref": c.ref,
                "kind": c.kind,
                "facts": c.facts,
                "can_propose": c.can_propose,
                "code_confidence": c.code_confidence,
            }
            for c in candidates
        ],
    }
    extra = (
        "The facts are computed by code and are already decided; do not re-derive or dispute them. "
        "A draft is wording only, for a person to approve; never promise, offer or claim anything was done. "
        + (
            'When the task asks for a draft, put the wording in the "draft" field of that judgement (never in "note").'
            if kind == "draft"
            else "Leave the draft field empty."
        )
    )
    system = f"You are the {role} for one salon branch. {ls.COMMON_RULES} {extra}".strip()
    user = "INPUT_JSON:\n" + json.dumps(payload, separators=(",", ":"), default=str)
    return system, user, len(candidates)


def judge(raw: Any, payload_user: str) -> dict[str, Any]:
    """Apply the production validation to each draft of a raw answer."""
    data = json.loads(payload_user.split("\n", 1)[1])
    allowed = ls._numbers_of(data)
    out = []
    for j in raw.judgements:
        draft = getattr(j, "draft", "") or ""
        verdict = "empty"
        if draft.strip():
            bad = ls._bad_numbers(draft, allowed)
            if bad:
                verdict = f"rejected: unsupported number {sorted(bad)}"
            elif any(p.search(draft) for p in cr.NO_PROMISES):
                verdict = "rejected: forbidden phrase"
            else:
                verdict = "kept"
        out.append(
            {
                "ref": j.ref,
                "draft": draft[:300],
                "verdict": verdict,
                "note": j.note[:160],
                "propose": j.propose,
            }
        )
    return {"items": out}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--token-cap", type=int, default=0, help="0 = what production uses")
    args = parser.parse_args()
    settings = Settings(
        _env_file=None, environment="test", llm_timeout_s=240.0, llm_min_free_ram_gb=0.0
    )  # type: ignore[call-arg]
    gateway = build_gateway(settings)
    results: list[dict[str, Any]] = []
    for tier, model in (
        ("default", settings.ollama_model),
        ("quality", settings.ollama_quality_model),
    ):
        for name, (case, agent) in CASES.items():
            system, user, n = build(case, agent, "Customer Experience Agent")
            cap = args.token_cap or min(settings.llm_max_output_tokens, 90 + 150 * n)
            for rep in range(args.repeats):
                request = LLMRequest(
                    agent_key=agent,
                    purpose="reason",
                    system=system,
                    user=user,
                    schema=inline_schema(ls.DraftDecision),
                    max_output_tokens=cap,
                    tier=tier,  # type: ignore[arg-type]
                    sensitivity="none",
                )
                started = time.perf_counter()
                row: dict[str, Any] = {
                    "model": model,
                    "case": name,
                    "repeat": rep,
                    "token_cap": cap,
                }
                try:
                    result = gateway.complete(request, ls.DraftDecision)
                    row.update(judge(result.parsed, user))
                    last = result.attempts[-1] if result.attempts else None
                    row["completion_tokens"] = getattr(last, "completion_tokens", None)
                    row["model_id"] = result.model
                    row["tier_used"] = result.tier
                    row["note"] = getattr(result, "note", None)
                except Exception as exc:  # the cause is the finding
                    row["error"] = f"{type(exc).__name__}: {getattr(exc, 'code', '')}"
                    atts = getattr(exc, "attempts", None) or []
                    row["attempts"] = [
                        [
                            getattr(a, "outcome", None),
                            getattr(a, "error_code", None),
                            getattr(a, "completion_tokens", None),
                        ]
                        for a in atts
                    ]
                row["seconds"] = round(time.perf_counter() - started, 1)
                results.append(row)
                print(json.dumps(row)[:400], flush=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=1)


if __name__ == "__main__":
    main()
