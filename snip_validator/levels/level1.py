"""SNIP Level 1: EDI syntax integrity.

Checks envelopes (ISA/IEA, GS/GE, ST/SE), control numbers and counts, segment
identifiers, element counts, X12 data types (ID, AN, N0, R, DT, TM), min/max
lengths, mandatory standard elements, and the allowed character set.
"""
from __future__ import annotations

import re
from datetime import datetime

from ..model import Issue, make_issue
from ..x12 import Interchange, Segment
from .common import parse_ccyymmdd

L = 1

ISA_WIDTHS = [2, 10, 2, 10, 2, 15, 2, 15, 6, 4, 1, 5, 9, 1, 1, 1]

# segment -> {position: "TYPE min/max [M]"}; "C" = composite (length not checked at element level)
SPEC: dict[str, dict[int, str]] = {
    "ST":  {1: "ID 3/3 M", 2: "AN 4/9 M", 3: "AN 1/35"},
    "SE":  {1: "N0 1/10 M", 2: "AN 4/9 M"},
    "GS":  {1: "ID 2/2 M", 2: "AN 2/15 M", 3: "AN 2/15 M", 4: "DT 8/8 M", 5: "TM 4/8 M", 6: "N0 1/9 M", 7: "ID 1/2 M", 8: "AN 1/12 M"},
    "GE":  {1: "N0 1/6 M", 2: "N0 1/9 M"},
    "IEA": {1: "N0 1/5 M", 2: "N0 9/9 M"},
    "BHT": {1: "ID 4/4 M", 2: "ID 2/2 M", 3: "AN 1/50", 4: "DT 8/8", 5: "TM 4/8", 6: "ID 2/2"},
    "NM1": {1: "ID 2/3 M", 2: "ID 1/1 M", 3: "AN 1/60", 4: "AN 1/35", 5: "AN 1/25", 6: "AN 1/10", 7: "AN 1/10",
            8: "ID 1/2", 9: "AN 2/80", 10: "ID 2/2", 11: "ID 2/3", 12: "AN 1/60"},
    "PER": {1: "ID 2/2 M", 2: "AN 1/60", 3: "ID 2/2", 4: "AN 1/256", 5: "ID 2/2", 6: "AN 1/256", 7: "ID 2/2", 8: "AN 1/256", 9: "AN 1/20"},
    "N3":  {1: "AN 1/55 M", 2: "AN 1/55"},
    "N4":  {1: "AN 2/30", 2: "ID 2/2", 3: "ID 3/15", 4: "ID 2/3", 5: "ID 1/2", 6: "AN 1/30", 7: "ID 1/3"},
    "REF": {1: "ID 2/3 M", 2: "AN 1/50", 3: "AN 1/80", 4: "C"},
    "HL":  {1: "AN 1/12 M", 2: "AN 1/12", 3: "AN 1/2 M", 4: "ID 1/1"},
    "PRV": {1: "ID 1/3 M", 2: "ID 2/3", 3: "AN 1/50", 4: "ID 2/2", 5: "C", 6: "ID 3/3"},
    "CUR": {1: "ID 2/3 M", 2: "ID 3/3 M"},
    "SBR": {1: "ID 1/1 M", 2: "ID 2/2", 3: "AN 1/50", 4: "AN 1/60", 5: "ID 1/3", 6: "ID 1/1", 7: "ID 1/1", 8: "ID 2/2", 9: "ID 1/2"},
    "PAT": {1: "ID 2/2", 2: "ID 1/1", 3: "ID 2/2", 4: "ID 1/1", 5: "ID 2/3", 6: "AN 1/35", 7: "ID 2/2", 8: "R 1/10", 9: "ID 1/1"},
    "DMG": {1: "ID 2/3", 2: "AN 1/35", 3: "ID 1/1"},
    "CLM": {1: "AN 1/38 M", 2: "R 1/18", 3: "ID 1/2", 4: "ID 1/2", 5: "C", 6: "ID 1/1", 7: "ID 1/1", 8: "ID 1/1",
            9: "ID 1/1", 10: "ID 1/1", 11: "C", 12: "ID 2/3", 13: "ID 1/1", 14: "ID 1/1", 15: "ID 1/1",
            16: "ID 1/2", 17: "ID 1/1", 18: "ID 1/1", 19: "ID 1/2", 20: "ID 1/2"},
    "DTP": {1: "ID 3/3 M", 2: "ID 2/3 M", 3: "AN 1/35 M"},
    "PWK": {1: "ID 2/2 M", 2: "ID 1/2", 3: "N0 1/2", 4: "R 1/15", 5: "ID 1/2", 6: "AN 2/80", 7: "AN 1/80", 8: "C", 9: "ID 1/2"},
    "AMT": {1: "ID 1/3 M", 2: "R 1/18 M", 3: "ID 1/1"},
    "NTE": {1: "ID 3/3", 2: "AN 1/80 M"},
    "HI":  {i: "C" for i in range(1, 13)},
    "LX":  {1: "N0 1/6 M"},
    "SV1": {1: "C", 2: "R 1/18", 3: "ID 2/2", 4: "R 1/15", 5: "AN 1/2", 6: "AN 1/2", 7: "C", 8: "R 1/18",
            9: "ID 1/1", 10: "ID 1/2", 11: "ID 1/1", 12: "ID 1/1", 13: "ID 1/1", 14: "ID 1/1", 15: "ID 1/1",
            16: "ID 1/1", 17: "AN 1/30", 18: "ID 1/1", 19: "ID 1/1", 20: "ID 1/2", 21: "ID 1/2"},
    "SVD": {1: "AN 2/80 M", 2: "R 1/18 M", 3: "C", 4: "AN 1/48", 5: "R 1/15", 6: "N0 1/6"},
    "CAS": {1: "ID 1/2 M", **{i: ("ID 1/5" if i % 3 == 2 else ("R 1/18" if i % 3 == 0 else "R 1/15")) for i in range(2, 20)}},
    "CR1": {1: "ID 2/2", 2: "R 1/10", 3: "ID 1/1", 4: "ID 1/2", 5: "ID 2/2", 6: "R 1/15", 7: "AN 1/80", 8: "AN 1/80", 9: "AN 1/80", 10: "AN 1/80"},
    "CR2": {i: "AN 1/80" for i in range(1, 13)},
    "CR3": {1: "ID 1/1", 2: "ID 2/2", 3: "R 1/15", 4: "ID 1/2", 5: "AN 1/80"},
    "CRC": {1: "ID 2/2 M", 2: "ID 1/1 M", 3: "ID 2/3 M", 4: "ID 2/3", 5: "ID 2/3", 6: "ID 2/3", 7: "ID 2/3"},
    "OI":  {1: "ID 2/2", 2: "ID 2/2", 3: "ID 1/1", 4: "ID 1/1", 5: "ID 1/1", 6: "ID 1/1"},
    "MOA": {1: "R 1/10", 2: "R 1/18", 3: "AN 1/50", 4: "AN 1/50", 5: "AN 1/50", 6: "AN 1/50", 7: "AN 1/50", 8: "R 1/18", 9: "R 1/18"},
    "LIN": {1: "AN 1/20", 2: "ID 2/2 M", 3: "AN 1/48 M"},
    "CTP": {1: "ID 2/2", 2: "ID 3/3", 3: "R 1/17", 4: "R 1/15", 5: "C"},
    "QTY": {1: "ID 2/2 M", 2: "R 1/15"},
    "MEA": {1: "ID 2/2", 2: "ID 1/3", 3: "R 1/20"},
    "K3":  {1: "AN 1/80 M"},
    "CN1": {1: "ID 2/2 M", 2: "R 1/18", 3: "R 1/9", 4: "AN 1/50", 5: "R 1/6", 6: "AN 1/30"},
    "HCP": {1: "ID 2/2 M", 2: "R 1/18", 3: "R 1/18", 4: "AN 1/50", 5: "R 1/9", 6: "AN 1/50"},
    "PS1": {1: "AN 1/50 M", 2: "R 1/18 M"},
    "SV5": {1: "C", 2: "ID 2/2", 3: "R 1/15", 4: "R 1/18", 5: "R 1/18", 6: "ID 1/1"},
    "FRM": {1: "AN 1/20 M", 2: "ID 1/1", 3: "AN 1/30", 4: "DT 8/8", 5: "R 1/6"},
    "LQ":  {1: "ID 1/3", 2: "AN 1/30"},
}
KNOWN_SEGMENTS = set(SPEC) | {"ISA"}

# X12 basic + extended character set: printable ASCII. Anything else is invalid.
_VALID_CHAR = re.compile(r"[\x20-\x7E]*")


def _spec(s: str) -> tuple[str, int, int, bool]:
    parts = s.split()
    if parts[0] == "C":
        return "C", 0, 0, False
    mn, mx = (int(x) for x in parts[1].split("/"))
    return parts[0], mn, mx, len(parts) > 2 and parts[2] == "M"


def _check_value(seg: Segment, pos: int, value: str, spec: str, ctx: dict) -> list[Issue]:
    typ, mn, mx, mand = _spec(spec)
    out: list[Issue] = []
    if typ == "C":
        return out
    if value == "":
        if mand:
            out.append(make_issue(L, "L1.ELEMENT_MISSING", f"{seg.id}{pos:02d} is mandatory but empty", seg,
                                  element=pos, ik3_code="8", ik4_code="1", **ctx))
        return out
    if typ == "R":
        if not re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", value):
            out.append(make_issue(L, "L1.BAD_NUMERIC", f"{seg.id}{pos:02d} '{value}' is not a valid decimal (R)",
                                  seg, element=pos, ik3_code="8", ik4_code="6", **ctx))
            return out
        digits = len(re.sub(r"[-.]", "", value))
    elif typ == "N0":
        if not re.fullmatch(r"-?\d+", value):
            out.append(make_issue(L, "L1.BAD_NUMERIC", f"{seg.id}{pos:02d} '{value}' is not a valid integer (N0)",
                                  seg, element=pos, ik3_code="8", ik4_code="6", **ctx))
            return out
        digits = len(value.lstrip("-"))
    elif typ == "DT":
        if parse_ccyymmdd(value) is None:
            out.append(make_issue(L, "L1.BAD_DATE", f"{seg.id}{pos:02d} '{value}' is not a valid CCYYMMDD date",
                                  seg, element=pos, ik3_code="8", ik4_code="8", **ctx))
            return out
        digits = len(value)
    elif typ == "TM":
        if not re.fullmatch(r"\d{4}(\d{2}(\d{1,2})?)?", value) or int(value[:2]) > 23 or int(value[2:4]) > 59:
            out.append(make_issue(L, "L1.BAD_TIME", f"{seg.id}{pos:02d} '{value}' is not a valid HHMM[SS[dd]] time",
                                  seg, element=pos, ik3_code="8", ik4_code="9", **ctx))
            return out
        digits = len(value)
    else:
        digits = len(value)
    if digits < mn:
        out.append(make_issue(L, "L1.TOO_SHORT", f"{seg.id}{pos:02d} '{value}' is shorter than min length {mn}",
                              seg, element=pos, ik3_code="8", ik4_code="4", **ctx))
    elif digits > mx:
        out.append(make_issue(L, "L1.TOO_LONG", f"{seg.id}{pos:02d} '{value}' exceeds max length {mx}",
                              seg, element=pos, ik3_code="8", ik4_code="5", **ctx))
    return out


def _check_isa(ic: Interchange) -> list[Issue]:
    out: list[Issue] = []
    isa = ic.isa
    raw = ic.isa_raw
    if len(raw) != 106 or raw[105] != ic.delims.segment:
        out.append(make_issue(L, "L1.ISA_LENGTH", "ISA must be exactly 106 characters including the terminator", isa))
    if isa.element_count != 16:
        out.append(make_issue(L, "L1.ISA_ELEMENTS", f"ISA must have 16 elements, found {isa.element_count}", isa))
        return out
    for i, width in enumerate(ISA_WIDTHS, start=1):
        if len(isa.el(i)) != width:
            out.append(make_issue(L, "L1.ISA_WIDTH", f"ISA{i:02d} must be exactly {width} characters (fixed width)",
                                  isa, element=i))
    try:
        datetime.strptime(isa.el(9), "%y%m%d")
    except ValueError:
        out.append(make_issue(L, "L1.ISA_DATE", f"ISA09 '{isa.el(9)}' is not a valid YYMMDD date", isa, element=9))
    if not re.fullmatch(r"([01]\d|2[0-3])[0-5]\d", isa.el(10)):
        out.append(make_issue(L, "L1.ISA_TIME", f"ISA10 '{isa.el(10)}' is not a valid HHMM time", isa, element=10))
    if isa.el(12) != "00501":
        out.append(make_issue(L, "L1.ISA_VERSION", f"ISA12 '{isa.el(12)}' must be 00501 for HIPAA 5010", isa, element=12))
    if not isa.el(13).isdigit():
        out.append(make_issue(L, "L1.ISA_CONTROL", "ISA13 interchange control number must be 9 digits", isa, element=13))
    if isa.el(14) not in ("0", "1"):
        out.append(make_issue(L, "L1.ISA_ACK", "ISA14 acknowledgment requested must be 0 or 1", isa, element=14))
    if isa.el(15) not in ("P", "T"):
        out.append(make_issue(L, "L1.ISA_USAGE", "ISA15 usage indicator must be P or T", isa, element=15))
    seps = {ic.delims.element, ic.delims.component, ic.delims.segment, ic.delims.repetition}
    if len(seps) != 4:
        out.append(make_issue(L, "L1.DELIMITERS", "Element, component, repetition and segment delimiters must all differ", isa))
    return out


def check(ic: Interchange, ctx) -> list[Issue]:
    out = _check_isa(ic)

    for p in ic.problems:
        out.append(make_issue(L, f"L1.{p.code}", p.message, p.segment, ik3_code="2" if p.segment else None))

    # IEA
    if ic.iea is not None:
        if ic.iea.el(2) != ic.isa.el(13):
            out.append(make_issue(L, "L1.IEA_CONTROL", f"IEA02 '{ic.iea.el(2)}' does not match ISA13 '{ic.isa.el(13)}'",
                                  ic.iea, element=2))
        if ic.iea.el(1) != str(len(ic.groups)):
            out.append(make_issue(L, "L1.IEA_COUNT", f"IEA01 says {ic.iea.el(1)} groups, found {len(ic.groups)}",
                                  ic.iea, element=1))

    seen_gs: set[str] = set()
    for g in ic.groups:
        gs6 = g.gs.el(6)
        if gs6 in seen_gs:
            out.append(make_issue(L, "L1.GS_DUPLICATE", f"GS06 control number {gs6} is duplicated", g.gs, element=6))
        seen_gs.add(gs6)
        if g.ge is not None:
            if g.ge.el(2) != gs6:
                out.append(make_issue(L, "L1.GE_CONTROL", f"GE02 '{g.ge.el(2)}' does not match GS06 '{gs6}'", g.ge, element=2))
            if g.ge.el(1) != str(len(g.transactions)):
                out.append(make_issue(L, "L1.GE_COUNT", f"GE01 says {g.ge.el(1)} transactions, found {len(g.transactions)}",
                                      g.ge, element=1))
        seen_st: set[str] = set()
        for t in g.transactions:
            st2 = t.control_number
            tctx = {"transaction": st2}
            if st2 in seen_st:
                out.append(make_issue(L, "L1.ST_DUPLICATE", f"ST02 control number {st2} is duplicated in group", t.st,
                                      element=2, **tctx))
            seen_st.add(st2)
            if t.se is not None:
                if t.se.el(2) != st2:
                    out.append(make_issue(L, "L1.SE_CONTROL", f"SE02 '{t.se.el(2)}' does not match ST02 '{st2}'",
                                          t.se, element=2, ik3_code="8", ik4_code="7", **tctx))
                if t.se.el(1) != str(len(t.segments)):
                    out.append(make_issue(L, "L1.SE_COUNT",
                                          f"SE01 says {t.se.el(1)} segments, transaction has {len(t.segments)} (ST through SE)",
                                          t.se, element=1, ik3_code="8", ik4_code="7", **tctx))
            for seg in t.segments:
                out.extend(_check_segment(seg, ic, tctx))
    for seg in (s for g in ic.groups for s in (g.gs, g.ge) if s is not None):
        out.extend(_check_segment(seg, ic, {}))
    if ic.iea is not None:
        out.extend(_check_segment(ic.iea, ic, {}))
    return out


def _check_segment(seg: Segment, ic: Interchange, ctx: dict) -> list[Issue]:
    out: list[Issue] = []
    if not re.fullmatch(r"[A-Z][A-Z0-9]{1,2}", seg.id) or seg.id not in KNOWN_SEGMENTS:
        out.append(make_issue(L, "L1.UNKNOWN_SEGMENT", f"Unrecognized segment ID '{seg.id}'", seg, ik3_code="1", **ctx))
        return out
    if not _VALID_CHAR.fullmatch(seg.raw):
        bad = sorted({c for c in seg.raw if not (0x20 <= ord(c) <= 0x7E)})
        out.append(make_issue(L, "L1.BAD_CHARACTER", f"Segment contains characters outside the X12 character set: {bad!r}",
                              seg, ik3_code="8", ik4_code="6", **ctx))
    spec = SPEC.get(seg.id)
    if not spec:
        return out
    if seg.element_count > max(spec):
        out.append(make_issue(L, "L1.TOO_MANY_ELEMENTS",
                              f"{seg.id} has {seg.element_count} elements; standard allows {max(spec)}",
                              seg, element=seg.element_count, ik3_code="8", ik4_code="3", **ctx))
    if seg.raw.endswith(ic.delims.element):
        out.append(make_issue(L, "L1.TRAILING_DELIMITER", f"{seg.id} ends with an empty trailing element",
                              seg, ik3_code="8", ik4_code="3", **ctx))
    for pos, s in spec.items():
        out.extend(_check_value(seg, pos, seg.el(pos), s, ctx))
    if seg.id == "DTP" and seg.el(2) in ("D8", "RD8") and seg.el(3):
        ok = (parse_ccyymmdd(seg.el(3)) is not None) if seg.el(2) == "D8" else (
            re.fullmatch(r"\d{8}-\d{8}", seg.el(3)) is not None
            and all(parse_ccyymmdd(x) for x in seg.el(3).split("-")))
        if not ok:
            out.append(make_issue(L, "L1.BAD_DATE", f"DTP03 '{seg.el(3)}' is not a valid {seg.el(2)} date",
                                  seg, element=3, ik3_code="8", ik4_code="8", **ctx))
    return out
