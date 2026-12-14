"""SNIP Level 2: HIPAA implementation guide (005010X222A1, 837P) requirements.

Checks IG-specific required segments and loops, code values that the IG
restricts, hierarchical (HL) structure, element usage and repeat limits.
"""
from __future__ import annotations

from ..model import Issue, make_issue
from ..x12 import Interchange, Transaction

L = 2
IG_VERSION = "005010X222A1"

SBR01 = {"P", "S", "T", "A", "B", "C", "D", "E", "F", "G", "H", "U"}
SBR09 = {"11", "12", "13", "14", "15", "16", "17", "AM", "BL", "CH", "CI", "DS", "FI", "HM", "LM",
         "MA", "MB", "MC", "OF", "TV", "VA", "WC", "ZZ"}
CLM05_3 = {"1", "6", "7", "8"}
SV101_QUAL = {"ER", "HC", "IV", "WK"}
SV103_UNIT = {"MJ", "UN"}
MAX_LINES = 50
MAX_CLAIMS_PER_ST = 5000
MAX_DX = 12


def check(ic: Interchange, ctx) -> list[Issue]:
    out: list[Issue] = []
    for g in ic.groups:
        if g.gs.id == "GS":
            if g.gs.el(1) != "HC":
                out.append(make_issue(L, "L2.GS01", f"GS01 must be HC for 837, found '{g.gs.el(1)}'", g.gs, element=1))
            if g.gs.el(8) != IG_VERSION:
                out.append(make_issue(L, "L2.GS08", f"GS08 must be {IG_VERSION}, found '{g.gs.el(8)}'", g.gs, element=8))
        for t in g.transactions:
            out.extend(_check_txn(t))
    return out


def _i(code, msg, seg, t: Transaction, **kw):
    kw.setdefault("transaction", t.control_number)
    if "element" in kw:
        kw.setdefault("ik3_code", "8")
        kw.setdefault("ik4_code", "7")
    else:
        kw.setdefault("ik3_code", "3")
    return make_issue(L, code, msg, seg, **kw)


def _check_txn(t: Transaction) -> list[Issue]:
    out: list[Issue] = []
    st = t.st
    if st.el(1) != "837":
        out.append(_i("L2.ST01", f"ST01 must be 837, found '{st.el(1)}'", st, t, element=1))
    if st.el(3) != IG_VERSION:
        out.append(_i("L2.ST03", f"ST03 must be {IG_VERSION}, found '{st.el(3)}'", st, t, element=3))

    # ---- Header: BHT, 1000A submitter, 1000B receiver
    bht = t.segments[1] if len(t.segments) > 1 else None
    if bht is None or bht.id != "BHT":
        out.append(_i("L2.BHT_MISSING", "BHT must immediately follow ST", st, t, loop="Header"))
    else:
        if bht.el(1) != "0019":
            out.append(_i("L2.BHT01", "BHT01 must be 0019", bht, t, element=1, loop="Header"))
        if bht.el(2) not in ("00", "18"):
            out.append(_i("L2.BHT02", "BHT02 must be 00 (original) or 18 (reissue)", bht, t, element=2, loop="Header"))
        if bht.el(6) not in ("CH", "RP", "31"):
            out.append(_i("L2.BHT06", "BHT06 must be CH, RP or 31", bht, t, element=6, loop="Header"))
        for n in (3, 4, 5):
            if not bht.el(n):
                out.append(_i(f"L2.BHT0{n}", f"BHT0{n} is required by the IG", bht, t, element=n,
                              ik4_code="1", loop="Header"))
    hdr = t.header
    nm1_41 = next((s for s in hdr if s.id == "NM1" and s.el(1) == "41"), None)
    nm1_40 = next((s for s in hdr if s.id == "NM1" and s.el(1) == "40"), None)
    if nm1_41 is None:
        out.append(_i("L2.1000A_MISSING", "Loop 1000A submitter name (NM1*41) is required", st, t, loop="1000A"))
    else:
        if nm1_41.el(8) != "46" or not nm1_41.el(9):
            out.append(_i("L2.NM1_41_ID", "1000A NM108 must be 46 with submitter ID in NM109", nm1_41, t, element=8, loop="1000A"))
        if not any(s.id == "PER" and s.el(1) == "IC" for s in hdr):
            out.append(_i("L2.1000A_PER", "1000A submitter contact (PER*IC) is required", nm1_41, t, loop="1000A"))
    if nm1_40 is None:
        out.append(_i("L2.1000B_MISSING", "Loop 1000B receiver name (NM1*40) is required", st, t, loop="1000B"))
    elif nm1_40.el(8) != "46" or not nm1_40.el(9):
        out.append(_i("L2.NM1_40_ID", "1000B NM108 must be 46 with receiver ID in NM109", nm1_40, t, element=8, loop="1000B"))

    # ---- HL hierarchy
    if not any(n.level_code == "20" for n in t.hl_nodes):
        out.append(_i("L2.2000A_MISSING", "At least one billing provider HL (HL03=20) is required", st, t, loop="2000A"))
    expected = 1
    ids = set()
    for n in t.hl_nodes:
        hl = n.hl
        if hl.el(1) != str(expected):
            out.append(_i("L2.HL01_SEQ", f"HL01 must be sequential; expected {expected}, found '{hl.el(1)}'",
                          hl, t, element=1))
        expected = (int(hl.el(1)) if hl.el(1).isdigit() else expected) + 1
        code = n.level_code
        if code not in ("20", "22", "23"):
            out.append(_i("L2.HL03", f"HL03 '{code}' is not valid for 837P (20, 22, 23)", hl, t, element=3))
        parent = hl.el(2)
        if code == "20" and parent:
            out.append(_i("L2.HL02_20", "Billing provider HL (20) must not have a parent", hl, t, element=2))
        if code in ("22", "23"):
            if parent not in ids:
                out.append(_i("L2.HL02_PARENT", f"HL02 parent '{parent}' does not reference a prior HL", hl, t, element=2))
            elif n.parent and n.parent.level_code != {"22": "20", "23": "22"}[code]:
                out.append(_i("L2.HL_NESTING", f"HL {code} must be a child of HL {'20' if code == '22' else '22'}",
                              hl, t, element=2))
        has_children = bool(n.children)
        if hl.el(4) not in ("0", "1") or (hl.el(4) == "1") != has_children:
            out.append(_i("L2.HL04", f"HL04 '{hl.el(4)}' does not match whether child HLs exist ({has_children})",
                          hl, t, element=4))
        ids.add(hl.el(1))
        out.extend(_check_hl_content(n, t))

    # ---- Claims
    if len(t.claims) > MAX_CLAIMS_PER_ST:
        out.append(_i("L2.CLAIM_LIMIT", f"More than {MAX_CLAIMS_PER_ST} claims in one transaction set", st, t, ik3_code="4"))
    if not t.claims:
        out.append(_i("L2.NO_CLAIMS", "Transaction contains no CLM segments", st, t, loop="2300"))
    for c in t.claims:
        out.extend(_check_claim(c, t))
    return out


def _check_hl_content(n, t) -> list[Issue]:
    out = []
    hl = n.hl
    code = n.level_code
    if code == "20":
        nm1 = n.first("NM1", "85")
        if nm1 is None:
            out.append(_i("L2.2010AA_MISSING", "Billing provider name (NM1*85) is required", hl, t, loop="2010AA"))
        else:
            if nm1.el(8) != "XX" or not nm1.el(9):
                out.append(_i("L2.2010AA_NPI", "Billing provider NM108 must be XX with an NPI in NM109",
                              nm1, t, element=8, loop="2010AA"))
            segs = n.segments
            i = segs.index(nm1)
            following = [s.id for s in segs[i + 1:i + 3]]
            if following[:1] != ["N3"] or following[1:2] != ["N4"]:
                out.append(_i("L2.2010AA_ADDR", "Billing provider N3 and N4 must follow NM1*85", nm1, t, loop="2010AA"))
            if not any(s.id == "REF" and s.el(1) in ("EI", "SY") for s in segs):
                out.append(_i("L2.2010AA_TIN", "Billing provider tax ID (REF*EI or REF*SY) is required",
                              nm1, t, loop="2010AA"))
    elif code == "22":
        sbr = n.first("SBR")
        if sbr is None:
            out.append(_i("L2.SBR_MISSING", "Subscriber information (SBR) is required in 2000B", hl, t, loop="2000B"))
        else:
            if sbr.el(1) not in SBR01:
                out.append(_i("L2.SBR01", f"SBR01 '{sbr.el(1)}' is not a valid payer responsibility code",
                              sbr, t, element=1, loop="2000B"))
            if sbr.el(9) not in SBR09:
                out.append(_i("L2.SBR09", f"SBR09 '{sbr.el(9)}' is not a valid claim filing indicator code",
                              sbr, t, element=9, loop="2000B"))
        if n.first("NM1", "IL") is None:
            out.append(_i("L2.2010BA_MISSING", "Subscriber name (NM1*IL) is required", hl, t, loop="2010BA"))
        if n.first("NM1", "PR") is None:
            out.append(_i("L2.2010BB_MISSING", "Payer name (NM1*PR) is required", hl, t, loop="2010BB"))
        elif n.first("NM1", "PR").el(8) != "PI":
            out.append(_i("L2.2010BB_ID", "Payer NM108 must be PI", n.first("NM1", "PR"), t, element=8, loop="2010BB"))
    elif code == "23":
        if n.first("PAT") is None:
            out.append(_i("L2.PAT_MISSING", "Patient information (PAT) is required in 2000C", hl, t, loop="2000C"))
        if n.first("NM1", "QC") is None:
            out.append(_i("L2.2010CA_MISSING", "Patient name (NM1*QC) is required", hl, t, loop="2010CA"))
        if n.first("DMG") is None:
            out.append(_i("L2.2010CA_DMG", "Patient demographics (DMG) is required", hl, t, loop="2010CA"))
    return out


def _check_claim(c, t) -> list[Issue]:
    out = []
    clm = c.clm
    kw = {"claim_id": c.id, "loop": "2300"}
    for n in (1, 2, 5, 6, 7, 8, 9):
        if not clm.el(n):
            out.append(_i(f"L2.CLM{n:02d}_MISSING", f"CLM{n:02d} is required", clm, t, element=n, ik4_code="1", **kw))
    pos, qual, freq = clm.comp(5, 1), clm.comp(5, 2), clm.comp(5, 3)
    if clm.el(5):
        if qual != "B":
            out.append(_i("L2.CLM05_2", "CLM05-2 facility code qualifier must be B", clm, t, element=5, component=2, **kw))
        if freq not in CLM05_3:
            out.append(_i("L2.CLM05_3", f"CLM05-3 frequency code '{freq}' must be 1, 6, 7 or 8",
                          clm, t, element=5, component=3, **kw))
        if not pos:
            out.append(_i("L2.CLM05_1", "CLM05-1 place of service is required", clm, t, element=5, component=1,
                          ik4_code="1", **kw))
    for n, allowed in ((6, {"Y", "N"}), (7, {"A", "B", "C"}), (8, {"N", "W", "Y"}), (9, {"I", "Y"})):
        if clm.el(n) and clm.el(n) not in allowed:
            out.append(_i(f"L2.CLM{n:02d}", f"CLM{n:02d} '{clm.el(n)}' must be one of {sorted(allowed)}",
                          clm, t, element=n, **kw))

    his = c.all("HI")
    principal = [h for h in his if h.comp(1, 1) in ("ABK", "BK")]
    if not his:
        out.append(_i("L2.HI_MISSING", "Health care diagnosis code (HI) is required", clm, t, loop="2300", claim_id=c.id))
    elif not principal:
        out.append(_i("L2.HI_PRINCIPAL", "First HI must carry the principal diagnosis (ABK)", his[0], t,
                      element=1, component=1, **kw))
    else:
        h = principal[0]
        if h.comp(1, 1) == "BK":
            out.append(_i("L2.HI_ICD9", "BK (ICD-9) is not allowed; use ABK (ICD-10-CM)", h, t, element=1, component=1, **kw))
        for e in range(2, 13):
            if h.el(e) and h.comp(e, 1) not in ("ABF", "BF"):
                out.append(_i("L2.HI_QUAL", f"HI{e:02d}-1 must be ABF for additional diagnoses", h, t,
                              element=e, component=1, **kw))
            if h.comp(e, 1) == "BF":
                out.append(_i("L2.HI_ICD9", "BF (ICD-9) is not allowed; use ABF (ICD-10-CM)", h, t,
                              element=e, component=1, **kw))

    if not c.lines:
        out.append(_i("L2.LX_MISSING", "At least one service line (LX) is required per claim", clm, t, **kw))
    if len(c.lines) > MAX_LINES:
        out.append(_i("L2.LX_LIMIT", f"Claim has {len(c.lines)} service lines; IG maximum is {MAX_LINES}",
                      c.lines[MAX_LINES].lx, t, ik3_code="4", **kw))
    for idx, line in enumerate(c.lines, start=1):
        lkw = {"claim_id": c.id, "loop": "2400"}
        if line.lx.el(1) != str(idx):
            out.append(_i("L2.LX01_SEQ", f"LX01 must be sequential from 1; expected {idx}, found '{line.lx.el(1)}'",
                          line.lx, t, element=1, **lkw))
        sv1 = line.first("SV1")
        if sv1 is None:
            out.append(_i("L2.SV1_MISSING", "Professional service (SV1) is required for each LX", line.lx, t, **lkw))
            continue
        if sv1.comp(1, 1) not in SV101_QUAL:
            out.append(_i("L2.SV101_1", f"SV101-1 qualifier '{sv1.comp(1, 1)}' must be one of {sorted(SV101_QUAL)}",
                          sv1, t, element=1, component=1, **lkw))
        if not sv1.comp(1, 2):
            out.append(_i("L2.SV101_2", "SV101-2 procedure code is required", sv1, t, element=1, component=2,
                          ik4_code="1", **lkw))
        for n in (2, 3, 4):
            if not sv1.el(n):
                out.append(_i(f"L2.SV10{n}_MISSING", f"SV10{n} is required", sv1, t, element=n, ik4_code="1", **lkw))
        if sv1.el(3) and sv1.el(3) not in SV103_UNIT:
            out.append(_i("L2.SV103", f"SV103 unit '{sv1.el(3)}' must be MJ or UN", sv1, t, element=3, **lkw))
        if not sv1.comp(7, 1):
            out.append(_i("L2.SV107_MISSING", "SV107-1 diagnosis code pointer is required", sv1, t, element=7,
                          component=1, ik4_code="1", **lkw))
    return out
