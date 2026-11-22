"""Deterministic business insights (Stage 10.8). Not AI: fixed rules over the SAME metric functions the reports use.

Rules:
  * every rule is DISABLED until the Owner sets both thresholds (relative change in percent, minimum sample size);
    nothing is defaulted, no threshold is ever applied silently;
  * a rule fires only when BOTH periods reach the minimum sample size AND the relative change reaches the threshold;
  * every insight shows its evidence (values, change, samples, threshold) and the report that holds the numbers;
  * wording is neutral and factual; there is no ranking, score, notification, background action or recommendation
    about anyone's employment, pay or discipline. No external service or model is involved.
"""

import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.context import AuthContext
from app.core.errors import UnprocessableError
from app.core.permissions import Perm
from app.models import ReportInsightSetting
from app.models.reports import RULE_KEYS
from app.schemas.reports import (
    Insight,
    InsightEvidence,
    InsightRuleState,
    InsightRuleWrite,
    InsightsResult,
)
from app.services.audit_service import record_audit_event
from app.services.reporting import appointments, experience, financial, inventory, staff, stockcost
from app.services.reporting.common import (
    ZERO,
    change_percent,
    count,
    dec,
    money,
    number,
    params_for,
    ratio_percent,
    run,
)
from app.services.reporting.periods import Period
from app.services.reporting.scope import resolve_scope, sub_scope

LABELS = {
    "revenue_decline": "Revenue decline",
    "expense_increase": "Expense category increase",
    "cancellation_increase": "Cancellation and no-show increase",
    "rating_decline": "Average rating decline",
    "complaint_increase": "Complaint volume increase",
    "wastage_increase": "Wastage increase",
    "expiry_loss_increase": "Expiry loss increase",
    "staff_productivity_change": "Services per attended day change",
}
REPORT_FOR = {
    "revenue_decline": "financial-summary",
    "expense_increase": "financial-profitability",
    "cancellation_increase": "appointments-summary",
    "rating_decline": "experience-summary",
    "complaint_increase": "experience-complaints",
    "wastage_increase": "inventory-wastage",
    "expiry_loss_increase": "inventory-wastage",
    "staff_productivity_change": "staff-trends",
}
NOTES = [
    "Insights are disabled until the Owner sets thresholds. Nothing is defaulted.",
    "An insight is a pattern in the numbers, not a conclusion. It does not trigger any action or notification.",
]


def rule_states(session: Session, org: uuid.UUID) -> list[InsightRuleState]:
    saved = {
        r.rule_key: r
        for r in session.scalars(
            select(ReportInsightSetting).where(ReportInsightSetting.organization_id == org)
        )
    }
    out = []
    for key in RULE_KEYS:
        row = saved.get(key)
        out.append(
            InsightRuleState(
                rule_key=key,
                label=LABELS[key],
                enabled=bool(
                    row
                    and row.enabled
                    and row.change_percent is not None
                    and row.min_sample is not None
                ),
                change_percent=row.change_percent if row else None,
                min_sample=row.min_sample if row else None,
            )
        )
    return out


def save_rule(
    session: Session, ctx: AuthContext, org: uuid.UUID, rule_key: str, body: InsightRuleWrite
) -> InsightRuleState:
    if rule_key not in RULE_KEYS:
        raise UnprocessableError("Unknown insight rule.")
    if body.enabled and (body.change_percent is None or body.min_sample is None):
        raise UnprocessableError(
            "Set both the change threshold and the minimum sample size to enable a rule."
        )
    row = session.get(ReportInsightSetting, (org, rule_key))
    if row is None:
        row = ReportInsightSetting(
            organization_id=org,
            rule_key=rule_key,
            enabled=body.enabled,
            change_percent=body.change_percent,
            min_sample=body.min_sample,
            updated_by=ctx.profile_id,
        )
        session.add(row)
    else:
        row.enabled = body.enabled
        row.change_percent = body.change_percent
        row.min_sample = body.min_sample
        row.updated_by = ctx.profile_id
    session.flush()
    session.refresh(row)  # the stored (normalised) values, not the ones that were sent
    record_audit_event(
        session,
        actor_user_id=ctx.profile_id,
        action="report.insight_configured",
        resource_type="report_insight_rule",
        resource_id=rule_key,
        organization_id=org,
        metadata={
            "rule": rule_key,
            "enabled": body.enabled,
            "change_percent": str(body.change_percent) if body.change_percent is not None else None,
            "min_sample": body.min_sample,
        },
    )
    return next(s for s in rule_states(session, org) if s.rule_key == rule_key)


def _fires(
    direction: str,
    cur: Decimal,
    prev: Decimal,
    cur_n: int,
    prev_n: int,
    threshold: Decimal,
    min_sample: int,
) -> str | None:
    """The relative change in percent when the rule fires, else None."""
    if cur_n < min_sample or prev_n < min_sample:
        return None
    change = change_percent(cur, prev)
    if change is None:
        return None
    c = Decimal(change)
    if direction == "down" and c <= -threshold:
        return change
    if direction == "up" and c >= threshold:
        return change
    if direction == "both" and abs(c) >= threshold:
        return change
    return None


def _insight(
    rule: str,
    title: str,
    message: str,
    metric: str,
    cur: str,
    prev: str,
    change: str,
    cur_n: int,
    prev_n: int,
    state: InsightRuleState,
    branch_id: uuid.UUID | None = None,
) -> Insight:
    threshold = state.change_percent if state.change_percent is not None else ZERO
    sample = state.min_sample if state.min_sample is not None else 1
    return Insight(
        rule_key=rule,
        title=title,
        message=message,
        evidence=InsightEvidence(
            metric=metric,
            current=cur,
            previous=prev,
            change_percent=change,
            current_sample=cur_n,
            previous_sample=prev_n,
            threshold_percent=str(threshold),
            min_sample=sample,
        ),
        report=REPORT_FOR[rule],
        branch_id=branch_id,
    )


def evaluate(
    session: Session,
    ctx: AuthContext,
    org: uuid.UUID,
    period: Period,
    branches: Sequence[uuid.UUID] | None,
) -> InsightsResult:
    base = resolve_scope(session, ctx, org, Perm.REPORT_INSIGHTS, branches)
    states = {s.rule_key: s for s in rule_states(session, org)}
    prev = period.previous()
    found: list[Insight] = []

    def on(rule: str) -> InsightRuleState | None:
        s = states[rule]
        return s if s.enabled else None

    if (s := on("revenue_decline")) is not None:
        sc = sub_scope(session, ctx, org, Perm.REPORT_FINANCIAL, base, need_timezone=True)
        cur_t = financial.billing_totals(session, sc, period)
        prev_t = financial.billing_totals(session, sc, prev)
        cur_v, prev_v = sum(cur_t["taxable"].values(), ZERO), sum(prev_t["taxable"].values(), ZERO)
        cur_n, prev_n = (
            int(sum(cur_t["invoices"].values(), ZERO)),
            int(sum(prev_t["invoices"].values(), ZERO)),
        )
        ch = _fires(
            "down", cur_v, prev_v, cur_n, prev_n, s.change_percent or ZERO, s.min_sample or 1
        )
        if ch is not None:
            found.append(
                _insight(
                    "revenue_decline",
                    "Billed revenue is lower than in the previous period",
                    f"Net billed ex-GST was {money(cur_v)} ({cur_n} invoices) against {money(prev_v)} ({prev_n} invoices) "
                    f"in the previous period of the same length, a change of {ch}%.",
                    "Net billed ex-GST",
                    money(cur_v),
                    money(prev_v),
                    ch,
                    cur_n,
                    prev_n,
                    s,
                )
            )
    if (s := on("expense_increase")) is not None:
        sc = sub_scope(session, ctx, org, Perm.EXPENSE_READ, base)
        cur_c = financial.expense_stats_by_category(session, sc, period)
        prev_c = financial.expense_stats_by_category(session, sc, prev)
        for cat in sorted(set(cur_c) & set(prev_c)):
            (cv, cn), (pv, pn) = cur_c[cat], prev_c[cat]
            ch = _fires("up", cv, pv, cn, pn, s.change_percent or ZERO, s.min_sample or 1)
            if ch is not None:
                found.append(
                    _insight(
                        "expense_increase",
                        f"Expenses in '{cat}' are higher than in the previous period",
                        f"Approved and paid expenses in '{cat}' were {money(cv)} ({cn} entries) against {money(pv)} "
                        f"({pn} entries), a change of {ch}%.",
                        f"Expenses: {cat}",
                        money(cv),
                        money(pv),
                        ch,
                        cn,
                        pn,
                        s,
                    )
                )
    if (s := on("cancellation_increase")) is not None:
        sc = sub_scope(session, ctx, org, Perm.REPORT_OPERATIONS, base, need_timezone=True)
        co, po = (
            appointments.outcome_counts(session, sc, period),
            appointments.outcome_counts(session, sc, prev),
        )
        cn, pn = sum(co.values()), sum(po.values())
        cr = dec(ratio_percent(co["CANCELLED"] + co["NO_SHOW"], cn) or 0)
        pr = dec(ratio_percent(po["CANCELLED"] + po["NO_SHOW"], pn) or 0)
        ch = _fires("up", cr, pr, cn, pn, s.change_percent or ZERO, s.min_sample or 1)
        if ch is not None:
            found.append(
                _insight(
                    "cancellation_increase",
                    "Cancellations and no-shows rose",
                    f"Cancelled and no-show appointments were {cr}% of {cn} appointments with an outcome, against {pr}% "
                    f"of {pn}, a relative change of {ch}%.",
                    "Cancellation and no-show rate",
                    f"{cr}%",
                    f"{pr}%",
                    ch,
                    cn,
                    pn,
                    s,
                )
            )
    if on("rating_decline") is not None or on("complaint_increase") is not None:
        sc = sub_scope(session, ctx, org, Perm.REVIEW_READ, base, need_timezone=True)
        sc = sub_scope(session, ctx, org, Perm.COMPLAINT_READ, sc, need_timezone=True)
        if (s := on("rating_decline")) is not None:
            c_rev, p_rev = (
                experience._reviews(session, sc, period),
                experience._reviews(session, sc, prev),
            )
            c_dist: dict[int, int] = {}
            p_dist: dict[int, int] = {}
            for d, tgt in ((c_rev, c_dist), (p_rev, p_dist)):
                for dist in d.values():
                    for k, v in dist.items():
                        tgt[k] = tgt.get(k, 0) + v
            cn, cm = experience._mean(c_dist)
            pn, pm = experience._mean(p_dist)
            if cm is not None and pm is not None:
                ch = _fires(
                    "down", dec(cm), dec(pm), cn, pn, s.change_percent or ZERO, s.min_sample or 1
                )
                if ch is not None:
                    found.append(
                        _insight(
                            "rating_decline",
                            "The average rating is lower than in the previous period",
                            f"The average rating was {cm} from {cn} reviews against {pm} from {pn}, a change of {ch}%.",
                            "Average rating",
                            cm,
                            pm,
                            ch,
                            cn,
                            pn,
                            s,
                        )
                    )
        if (s := on("complaint_increase")) is not None:

            def n_complaints(pr: Period) -> int:
                if sc.empty:
                    return 0
                return int(
                    run(
                        session,
                        f"""
                    SELECT count(*) FROM salonos.complaints c JOIN salonos.branches br ON br.id = c.branch_id
                     WHERE {experience._COMPLAINT}""",
                        **params_for(sc, pr),
                    )[0][0]
                )

            cn, pn = n_complaints(period), n_complaints(prev)
            ch = _fires(
                "up", Decimal(cn), Decimal(pn), cn, pn, s.change_percent or ZERO, s.min_sample or 1
            )
            if ch is not None:
                found.append(
                    _insight(
                        "complaint_increase",
                        "More complaints than in the previous period",
                        f"{cn} complaints were submitted against {pn} in the previous period, a change of {ch}%.",
                        "Complaints submitted",
                        count(cn),
                        count(pn),
                        ch,
                        cn,
                        pn,
                        s,
                    )
                )
    if on("wastage_increase") is not None or on("expiry_loss_increase") is not None:
        sc = sub_scope(session, ctx, org, Perm.INVENTORY_REPORT, base, need_timezone=True)
        costs = stockcost.average_costs(session, org)

        def losses(pr: Period, types: tuple[str, ...]) -> tuple[Decimal, int]:
            total, n = ZERO, 0
            for _b, pid, _nm, _u, mtype, _mo, units, mv in inventory._movements(session, sc, pr):
                if mtype in types:
                    v = inventory._value(-units, pid, costs)
                    if v is not None:
                        total += v
                        n += mv
            return total, n

        for rule, types, title in (
            (
                "wastage_increase",
                ("wastage", "damage"),
                "Wastage and damage are higher than in the previous period",
            ),
            (
                "expiry_loss_increase",
                ("expiry_writeoff",),
                "Expiry write-offs are higher than in the previous period",
            ),
        ):
            if (s := on(rule)) is None:
                continue
            (cv, cn), (pv, pn) = losses(period, types), losses(prev, types)
            ch = _fires("up", cv, pv, cn, pn, s.change_percent or ZERO, s.min_sample or 1)
            if ch is not None:
                found.append(
                    _insight(
                        rule,
                        title,
                        f"Costed losses were {money(cv)} ({cn} movements) against {money(pv)} ({pn} movements), "
                        f"a change of {ch}%. Only costed products are valued.",
                        LABELS[rule],
                        money(cv),
                        money(pv),
                        ch,
                        cn,
                        pn,
                        s,
                    )
                )
    if (s := on("staff_productivity_change")) is not None:
        rs = sub_scope(session, ctx, org, Perm.REPORT_STAFF, base, need_timezone=True)
        fin = sub_scope(session, ctx, org, Perm.REPORT_FINANCIAL, rs, need_timezone=True)
        att = sub_scope(session, ctx, org, Perm.ATTENDANCE_READ, rs, need_timezone=True)
        cur_p = staff.period_productivity(session, fin, att, period)
        prev_p = staff.period_productivity(session, fin, att, prev)
        names = staff._staff_names(session, org)
        for sid in sorted(set(cur_p) & set(prev_p), key=lambda x: names.get(x, "").lower()):
            (cs, cd), (ps, pd) = cur_p[sid], prev_p[sid]
            if cd == 0 or pd == 0:
                continue
            cv, pv = Decimal(cs) / cd, Decimal(ps) / pd
            ch = _fires("both", cv, pv, cd, pd, s.change_percent or ZERO, s.min_sample or 1)
            if ch is not None:
                found.append(
                    _insight(
                        "staff_productivity_change",
                        f"Services per attended day changed for {names.get(sid, 'a staff member')}",
                        f"Services per attended day were {number(cv, 2)} over {cd} attended days against {number(pv, 2)} "
                        f"over {pd}, a change of {ch}%. This is context for a manager, not a conclusion about a person.",
                        "Services per attended day",
                        number(cv, 2),
                        number(pv, 2),
                        ch,
                        cd,
                        pd,
                        s,
                    )
                )
    return InsightsResult(
        period=period.info(),
        branches=base.refs(),
        rules=list(states.values()),
        insights=found,
        notes=NOTES,
    )
