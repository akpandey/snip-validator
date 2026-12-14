"""SNIP Level 3: balancing.

* CLM02 total charge = sum of SV102 line charges.
* Per other payer (2320/2330B vs 2430): claim-level paid amount AMT*D equals the
  sum of that payer's line SVD02 paid amounts.
* Per line and payer: SV102 = SVD02 + sum of line CAS adjustments for that payer.
* Claim-level: patient amount paid AMT*F5 cannot exceed CLM02.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from ..model import Issue, make_issue
from ..x12 import Claim, Interchange, Segment
from .common import dec

L = 3
STC_REJECT = ("A3", "178")    # 178: Submitted charges (balancing problem); refine per payer


def check(ic: Interchange, ctx) -> list[Issue]:
    out: list[Issue] = []
    for g in ic.groups:
        for t in g.transactions:
            for c in t.claims:
                out.extend(_check_claim(c, t.control_number))
    return out


def _cas_total(segs: list[Segment]) -> Decimal:
    total = Decimal(0)
    for s in segs:
        if s.id != "CAS":
            continue
        for amt_pos in range(3, 20, 3):
            v = dec(s.el(amt_pos))
            if v is not None:
                total += v
    return total


def _check_claim(c: Claim, txn: str) -> list[Issue]:
    out: list[Issue] = []
    kw = dict(claim_id=c.id, transaction=txn, stc_category=STC_REJECT[0], stc_status=STC_REJECT[1])
    total = dec(c.clm.el(2))
    line_charges = [dec(l.first("SV1").el(2)) if l.first("SV1") else None for l in c.lines]
    if total is not None and all(v is not None for v in line_charges) and c.lines:
        s = sum(line_charges, Decimal(0))
        if s != total:
            out.append(make_issue(L, "L3.CLM02_SV102",
                                  f"CLM02 total charge {total} does not equal sum of SV102 line charges {s}",
                                  c.clm, element=2, loop="2300", **kw))

    f5 = c.first("AMT", "F5")
    if f5 is not None and total is not None and (dec(f5.el(2)) or 0) > total:
        out.append(make_issue(L, "L3.AMT_F5", f"Patient amount paid {f5.el(2)} exceeds total charge {total}",
                              f5, element=2, loop="2300", **kw))

    # Other payer balancing (COB)
    for loop in c.other_payer_loops():
        payer = next((s for s in loop if s.id == "NM1" and s.el(1) == "PR"), None)
        amt_d = next((s for s in loop if s.id == "AMT" and s.el(1) == "D"), None)
        if payer is None:
            continue
        payer_id = payer.el(9)
        line_paid: dict[int, Decimal] = defaultdict(Decimal)
        line_adj: dict[int, Decimal] = defaultdict(Decimal)
        line_has_svd: set[int] = set()
        for idx, line in enumerate(c.lines):
            segs = line.segments
            for i, s in enumerate(segs):
                if s.id == "SVD" and s.el(1) == payer_id:
                    line_has_svd.add(idx)
                    line_paid[idx] += dec(s.el(2)) or Decimal(0)
                    # CAS segments that follow this SVD until the next SVD/loop break belong to it
                    j = i + 1
                    block = []
                    while j < len(segs) and segs[j].id in ("CAS", "DTP", "AMT"):
                        block.append(segs[j])
                        j += 1
                    line_adj[idx] += _cas_total(block)
        if amt_d is not None and line_has_svd:
            paid = dec(amt_d.el(2)) or Decimal(0)
            s = sum(line_paid.values(), Decimal(0))
            if paid != s:
                out.append(make_issue(L, "L3.AMT_D_SVD02",
                                      f"2320 AMT*D payer paid {paid} for payer {payer_id} does not equal sum of "
                                      f"2430 SVD02 line paid amounts {s}",
                                      amt_d, element=2, loop="2320", **kw))
        for idx in sorted(line_has_svd):
            line = c.lines[idx]
            charge = line_charges[idx]
            if charge is None:
                continue
            got = line_paid[idx] + line_adj[idx]
            if got != charge:
                out.append(make_issue(L, "L3.SV102_SVD_CAS",
                                      f"Line {line.lx.el(1)}: SV102 {charge} != SVD02 paid {line_paid[idx]} + "
                                      f"CAS adjustments {line_adj[idx]} for payer {payer_id}",
                                      line.first("SV1"), element=2, loop="2430", **kw))
    return out
