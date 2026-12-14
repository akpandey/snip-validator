"""Build a 005010X231A1 (999) implementation acknowledgment from Level 1-2 issues."""
from __future__ import annotations

from datetime import datetime

from .model import TRANSACTION_LEVELS, Report
from .x12 import Interchange


def build_999(report: Report, ic: Interchange, control_number: str = "000000001",
              now: datetime | None = None) -> str:
    now = now or datetime.now()
    d = ic.delims
    e, c, term = d.element, d.component, d.segment
    isa = ic.isa
    segs: list[str] = []

    def add(*els: str) -> None:
        els = list(els)
        while len(els) > 2 and els[-1] == "" and els[0] != "ISA":
            els.pop()
        segs.append(e.join(els))

    add("ISA", isa.el(1), isa.el(2), isa.el(3), isa.el(4), isa.el(7), isa.el(8), isa.el(5), isa.el(6),
        now.strftime("%y%m%d"), now.strftime("%H%M"), d.repetition, "00501", control_number, "0", isa.el(15), c)
    add("GS", "FA", ic.groups[0].gs.el(3) if ic.groups else "", ic.groups[0].gs.el(2) if ic.groups else "",
        now.strftime("%Y%m%d"), now.strftime("%H%M"), str(int(control_number)), "X", "005010X231A1")
    body_start = len(segs)
    add("ST", "999", "0001", "005010X231A1")
    gs = ic.groups[0].gs if ic.groups else None
    add("AK1", gs.el(1) if gs else "HC", gs.el(6) if gs else "", gs.el(8) if gs else "005010X222A1")

    received = accepted = 0
    for g in ic.groups:
        for t in g.transactions:
            received += 1
            st2 = t.control_number
            add("AK2", t.st.el(1), st2, t.st.el(3))
            all_issues = [i for i in report.issues if i.level in TRANSACTION_LEVELS and i.transaction == st2
                          and i.severity == "error"]
            # SE count / control mismatches are trailer errors: IK502 codes 4 / 3, not IK3 segment errors
            trailer = {"L1.SE_COUNT": "4", "L1.SE_CONTROL": "3"}
            ik5_codes = sorted({trailer[i.code] for i in all_issues if i.code in trailer})
            issues = [i for i in all_issues if i.st_position and i.code not in trailer]
            # group element errors under their segment
            by_seg: dict[tuple, list] = {}
            for i in issues:
                by_seg.setdefault((i.segment_id, i.st_position, i.loop or ""), []).append(i)
            for (sid, pos, loop), items in sorted(by_seg.items(), key=lambda kv: kv[0][1]):
                seg_code = next((i.ik3_code for i in items if i.ik3_code and i.ik3_code != "8"), None) or "8"
                add("IK3", sid, str(pos), loop if loop[:1].isdigit() else "", seg_code)
                for i in items:
                    if i.element and i.ik4_code:
                        ref = f"{i.element}{c}{i.component}" if i.component else str(i.element)
                        add("IK4", ref, "", i.ik4_code, (i.value or "")[:99])
            status = report.transactions.get(st2, "accepted")
            if status == "accepted":
                accepted += 1
                add("IK5", "A")
            else:
                if issues:
                    ik5_codes.append("5" if any(i.level == 1 for i in issues) else "I5")
                add("IK5", "R", *(ik5_codes[:5] or ["5"]))
    if received == 0:
        ak9 = "R"
    elif accepted == received:
        ak9 = "A"
    elif accepted == 0:
        ak9 = "R"
    else:
        ak9 = "P"
    add("AK9", ak9, str(received), str(received), str(accepted))
    add("SE", str(len(segs) - body_start + 1), "0001")
    add("GE", "1", str(int(control_number)))
    add("IEA", "1", control_number)
    return (term + "\n").join(segs) + term + "\n"
