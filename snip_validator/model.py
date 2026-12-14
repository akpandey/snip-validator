"""Issue and report model shared by every SNIP level."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Optional

from .x12 import Segment

SNIP_LEVEL_NAMES = {
    1: "Integrity (X12 syntax)",
    2: "Requirements (implementation guide)",
    3: "Balancing",
    4: "Situational (inter-segment)",
    5: "External code sets",
    6: "Product type / line of service",
    7: "Trading partner specific",
}

# Levels 1-2 are reported back on a 999 and reject the whole transaction set.
# Levels 3-7 are claim-level and are reported on a 277CA.
TRANSACTION_LEVELS = {1, 2}


@dataclass
class Issue:
    level: int
    code: str                      # stable rule id, e.g. "L3.CLM02_SV102"
    message: str
    severity: str = "error"        # "error" rejects; "warning" is informational
    segment_id: Optional[str] = None
    segment_position: Optional[int] = None      # ordinal within file
    st_position: Optional[int] = None           # ordinal within ST/SE (999 IK302)
    element: Optional[int] = None               # element position (999 IK401)
    component: Optional[int] = None
    value: Optional[str] = None
    loop: Optional[str] = None
    claim_id: Optional[str] = None
    transaction: Optional[str] = None           # ST02
    ik3_code: Optional[str] = None              # 999 IK304 segment syntax error code
    ik4_code: Optional[str] = None              # 999 IK403 element syntax error code
    stc_category: Optional[str] = None          # 277CA STC01-1 (A3/A6/A7/A8)
    stc_status: Optional[str] = None            # 277CA STC01-2 status code
    rule_source: str = "built-in"               # "built-in", "placeholder", "partner-config", "external-list"

    @property
    def response(self) -> str:
        return "999" if self.level in TRANSACTION_LEVELS else "277CA"


def make_issue(level: int, code: str, message: str, seg: Optional[Segment] = None, **kw) -> Issue:
    if seg is not None:
        kw.setdefault("segment_id", seg.id)
        kw.setdefault("segment_position", seg.position)
        kw.setdefault("st_position", seg.st_position or None)
        if kw.get("element") is not None and "value" not in kw:
            kw["value"] = seg.el(kw["element"])
    return Issue(level=level, code=code, message=message, **kw)


@dataclass
class ClaimResult:
    claim_id: str
    transaction: str
    status: str                       # "accepted" | "rejected" | "not-evaluated"
    charge: str
    issues: list[Issue] = field(default_factory=list)


@dataclass
class Report:
    file: str
    levels_run: list[int]
    issues: list[Issue] = field(default_factory=list)
    claims: list[ClaimResult] = field(default_factory=list)
    transactions: dict[str, str] = field(default_factory=dict)   # ST02 -> "accepted"/"rejected"
    notes: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    def by_level(self) -> dict[int, list[Issue]]:
        out: dict[int, list[Issue]] = {lvl: [] for lvl in self.levels_run}
        for i in self.issues:
            out.setdefault(i.level, []).append(i)
        return out

    @property
    def passed(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "passed": self.passed,
            "levels_run": self.levels_run,
            "summary": {
                str(lvl): {
                    "name": SNIP_LEVEL_NAMES[lvl],
                    "errors": sum(1 for i in items if i.severity == "error"),
                    "warnings": sum(1 for i in items if i.severity == "warning"),
                }
                for lvl, items in sorted(self.by_level().items())
            },
            "transactions": self.transactions,
            "claims": [
                {"claim_id": c.claim_id, "transaction": c.transaction, "status": c.status,
                 "charge": c.charge, "issue_codes": [i.code for i in c.issues]}
                for c in self.claims
            ],
            "issues": [dict(asdict(i), response=i.response) for i in self.issues],
            "notes": self.notes,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_text(self) -> str:
        lines = [f"SNIP validation report: {self.file}",
                 f"Result: {'PASS' if self.passed else 'FAIL'}  "
                 f"({len(self.errors)} errors, {len(self.warnings)} warnings)", ""]
        for lvl, items in sorted(self.by_level().items()):
            e = sum(1 for i in items if i.severity == "error")
            w = len(items) - e
            mark = "OK " if e == 0 else "ERR"
            lines.append(f"[{mark}] Level {lvl} - {SNIP_LEVEL_NAMES[lvl]}: {e} errors, {w} warnings")
            for i in items:
                loc = []
                if i.segment_id:
                    loc.append(f"{i.segment_id}@{i.segment_position}")
                if i.element:
                    loc.append(f"el {i.element:02d}" + (f"-{i.component}" if i.component else ""))
                if i.claim_id:
                    loc.append(f"claim {i.claim_id}")
                where = f" ({', '.join(loc)})" if loc else ""
                sev = "E" if i.severity == "error" else "W"
                lines.append(f"    {sev} {i.code}{where}: {i.message}")
        if self.transactions:
            lines.append("")
            lines.append("Transaction sets (999): " + ", ".join(f"ST {k}={v}" for k, v in self.transactions.items()))
        if self.claims:
            lines.append("Claims (277CA):")
            for c in self.claims:
                lines.append(f"    {c.claim_id:<20} {c.status:<14} charge={c.charge}  issues={len(c.issues)}")
        for n in self.notes:
            lines.append(f"Note: {n}")
        return "\n".join(lines)
