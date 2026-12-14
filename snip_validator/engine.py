"""Orchestrates SNIP levels and derives 999 / 277CA style dispositions."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

from .codesets import CodeSets
from .levels import LEVELS
from .model import TRANSACTION_LEVELS, ClaimResult, Issue, Report, make_issue
from .x12 import Interchange, X12ParseError, parse


@dataclass
class ValidationContext:
    today: date = field(default_factory=date.today)
    codesets: CodeSets = field(default_factory=CodeSets)
    partner_config: dict = field(default_factory=dict)
    products: Optional[Iterable[str]] = None        # Level 6 packs; None = all


def validate_text(raw: str, *, levels: Iterable[int] = range(1, 8), ctx: Optional[ValidationContext] = None,
                  name: str = "<input>", stop_on_failure: bool = False) -> tuple[Report, Optional[Interchange]]:
    ctx = ctx or ValidationContext()
    levels = sorted(set(levels))
    report = Report(file=name, levels_run=levels)
    try:
        ic = parse(raw)
    except X12ParseError as e:
        report.issues.append(make_issue(1, "L1.UNPARSEABLE", str(e)))
        return report, None

    for lvl in levels:
        issues = LEVELS[lvl](ic, ctx)
        report.issues.extend(issues)
        if stop_on_failure and any(i.severity == "error" for i in issues):
            report.notes.append(f"Stopped after level {lvl} because it had errors (--stop-on-failure).")
            report.levels_run = [l for l in levels if l <= lvl]
            break

    _dispositions(report, ic)
    missing = [k for k in ("icd10cm", "procedures", "modifiers", "taxonomy", "carc") if not ctx.codesets.has(k)]
    if 5 in report.levels_run and missing:
        report.notes.append("Level 5 used format-only checks for: " + ", ".join(missing) +
                            ". Supply code lists with --codesets to verify membership.")
    if 7 in report.levels_run and not ctx.partner_config:
        report.notes.append("Level 7 skipped: no trading partner config supplied (--partner-config).")
    return report, ic


def validate_file(path: str | Path, **kw) -> tuple[Report, Optional[Interchange]]:
    p = Path(path)
    return validate_text(p.read_text(encoding="utf-8", errors="replace"), name=str(p), **kw)


def _dispositions(report: Report, ic: Interchange) -> None:
    envelope_errors = any(i.level in TRANSACTION_LEVELS and i.severity == "error" and not i.transaction
                          for i in report.issues)
    for g in ic.groups:
        for t in g.transactions:
            st2 = t.control_number
            rejected = envelope_errors or any(
                i.level in TRANSACTION_LEVELS and i.severity == "error" and i.transaction == st2
                for i in report.issues)
            report.transactions[st2] = "rejected" if rejected else "accepted"
            inherited = _hl_level_issues(report, t)
            for c in t.claims:
                own = [i for i in report.issues if i.claim_id == c.id and i.transaction == st2]
                own += inherited.get(id(c), [])
                if rejected:
                    status = "rejected-999"
                elif any(i.severity == "error" and i.level not in TRANSACTION_LEVELS for i in own):
                    status = "rejected"
                else:
                    status = "accepted"
                report.claims.append(ClaimResult(claim_id=c.id, transaction=st2, status=status,
                                                 charge=c.clm.el(2), issues=own))


def _hl_level_issues(report: Report, t) -> dict[int, list[Issue]]:
    """Level 3-7 issues raised on provider/subscriber/patient segments (no claim id)
    apply to every claim beneath that HL, as a 277CA would reject them."""
    pos_to_node = {s.position: n for n in t.hl_nodes for s in n.segments}
    out: dict[int, list[Issue]] = {}
    for i in report.issues:
        if i.level in TRANSACTION_LEVELS or i.claim_id or i.transaction != t.control_number:
            continue
        node = pos_to_node.get(i.segment_position)
        if node is None:
            continue
        stack = [node]
        while stack:
            n = stack.pop()
            for c in n.claims:
                out.setdefault(id(c), []).append(i)
            stack.extend(n.children)
    return out
