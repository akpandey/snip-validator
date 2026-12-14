"""SNIP Level 4: situational and inter-segment rules from the 837P IG.

Each rule here encodes a "Required when..." / "Do not send when..." note from
005010X222A1, or a cross-segment consistency check (dates, pointers).
"""
from __future__ import annotations

import re

from ..model import Issue, make_issue
from ..x12 import Claim, HLNode, Interchange, Transaction
from .common import parse_ccyymmdd, parse_dtp_range

L = 4
STC = {"stc_category": "A3", "stc_status": "21"}   # 21: Missing or invalid information


def check(ic: Interchange, ctx) -> list[Issue]:
    out: list[Issue] = []
    for g in ic.groups:
        for t in g.transactions:
            out.extend(_check_hierarchy(t))
            bht = t.segments[1] if len(t.segments) > 1 and t.segments[1].id == "BHT" else None
            created = parse_ccyymmdd(bht.el(4)) if bht else None
            for c in t.claims:
                out.extend(_check_claim(c, t, created or ctx.today))
            for n in t.hl_nodes:
                out.extend(_check_names(n, t))
    return out


def _i(code, msg, seg, t: Transaction, c: Claim | None = None, **kw):
    kw.setdefault("transaction", t.control_number)
    if c is not None:
        kw.setdefault("claim_id", c.id)
        for k, v in STC.items():
            kw.setdefault(k, v)
    return make_issue(L, code, msg, seg, **kw)


def _check_hierarchy(t: Transaction) -> list[Issue]:
    out = []
    for n in t.hl_nodes:
        if n.level_code != "22":
            continue
        sbr = n.first("SBR")
        if sbr is None:
            continue
        has_patient = any(ch.level_code == "23" for ch in n.children)
        if sbr.el(2) == "18" and has_patient:
            out.append(_i("L4.SBR02_PATIENT", "SBR02=18 (subscriber is patient) but a patient HL (23) follows",
                          sbr, t, element=2, loop="2000B"))
        if has_patient and sbr.el(2) and sbr.el(2) != "18":
            out.append(_i("L4.SBR02_NOT_USED", "SBR02 must be empty when the patient is not the subscriber (2000C present)",
                          sbr, t, element=2, loop="2000B"))
        if not has_patient and sbr.el(2) != "18":
            out.append(_i("L4.SBR02_REQUIRED", "SBR02 must be 18 when the subscriber is the patient (no 2000C)",
                          sbr, t, element=2, loop="2000B"))
        if not has_patient and n.first("DMG") is None:
            out.append(_i("L4.2010BA_DMG", "Subscriber DMG is required when the subscriber is the patient",
                          n.hl, t, loop="2010BA"))
        if has_patient and n.claims:
            out.append(_i("L4.CLAIM_UNDER_SUBSCRIBER", "Claims must sit under the patient HL when 2000C is present",
                          n.claims[0].clm, t, loop="2300"))
    return out


def _check_names(n: HLNode, t: Transaction) -> list[Issue]:
    out = []
    for s in n.segments:
        if s.id != "NM1":
            continue
        if s.el(2) == "2" and any(s.el(k) for k in (4, 5, 7)):
            out.append(_i("L4.NM1_ORG_PERSON_FIELDS", f"NM1*{s.el(1)}: first/middle name and suffix must be empty "
                          "for a non-person entity (NM102=2)", s, t, element=4))
        if s.el(2) == "1" and s.el(1) in ("IL", "QC") and not s.el(4):
            out.append(_i("L4.NM1_FIRST_NAME", f"NM1*{s.el(1)}: first name NM104 is required for a person",
                          s, t, element=4, severity="warning"))
        if s.el(1) == "85":
            idx = n.segments.index(s)
            n3 = n.segments[idx + 1] if idx + 1 < len(n.segments) else None
            if n3 is not None and n3.id == "N3" and re.search(r"\b(P\.?\s*O\.?\s*BOX|LOCK\s*BOX|LOCKBOX)\b",
                                                              " ".join(n3.elements[1:]).upper()):
                out.append(_i("L4.2010AA_PO_BOX", "Billing provider address must be a street address, not a PO Box "
                              "or lock box (use 2010AB pay-to address)", n3, t, element=1, loop="2010AA"))
    return out


def _check_claim(c: Claim, t: Transaction, created) -> list[Issue]:
    out = []
    clm = c.clm
    claim_segs = c.claim_level_segments()

    # Replacement / void claims need the payer's original claim number
    freq = clm.comp(5, 3)
    if freq in ("7", "8") and not any(s.id == "REF" and s.el(1) == "F8" for s in claim_segs):
        out.append(_i("L4.REF_F8", f"CLM05-3={freq} (replacement/void) requires REF*F8 payer claim control number",
                      clm, t, c, element=5, component=3, loop="2300"))

    # Accident related
    accident = {clm.comp(11, k) for k in (1, 2, 3)} & {"AA", "EM", "OA"}
    if accident and not any(s.id == "DTP" and s.el(1) == "439" for s in claim_segs):
        out.append(_i("L4.DTP_439", "Accident related claim (CLM11) requires accident date DTP*439",
                      clm, t, c, element=11, loop="2300"))
    if "AA" in accident and not clm.comp(11, 4):
        out.append(_i("L4.CLM11_4", "Auto accident (CLM11=AA) requires the state code in CLM11-4",
                      clm, t, c, element=11, component=4, loop="2300"))

    # Inpatient POS requires admission date
    if clm.comp(5, 1) in ("21", "51", "61") and not any(s.id == "DTP" and s.el(1) == "435" for s in claim_segs):
        out.append(_i("L4.DTP_435", f"Place of service {clm.comp(5, 1)} (inpatient) requires admission date DTP*435",
                      clm, t, c, loop="2300"))

    # Diagnosis pointers must reference existing HI codes
    hi = next((s for s in claim_segs if s.id == "HI" and s.comp(1, 1) in ("ABK", "BK")), None)
    dx_count = sum(1 for e in range(1, 13) if hi is not None and hi.el(e)) if hi else 0
    claim_dos = next((s for s in claim_segs if s.id == "DTP" and s.el(1) == "472"), None)

    # Patient DOB
    patient_hl = c.hl
    dmg = patient_hl.first("DMG") if patient_hl else None
    dob = parse_ccyymmdd(dmg.el(2)) if dmg is not None and dmg.el(1) == "D8" else None

    for line in c.lines:
        sv1 = line.first("SV1")
        lkw = {"loop": "2400"}
        if sv1 is not None:
            ptrs = [sv1.comp(7, k) for k in (1, 2, 3, 4) if sv1.comp(7, k)]
            for p in ptrs:
                if not p.isdigit() or not 1 <= int(p) <= 12:
                    out.append(_i("L4.SV107_RANGE", f"Line {line.lx.el(1)}: diagnosis pointer '{p}' must be 1-12",
                                  sv1, t, c, element=7, **lkw))
                elif int(p) > dx_count:
                    out.append(_i("L4.SV107_POINTER", f"Line {line.lx.el(1)}: diagnosis pointer {p} references a "
                                  f"diagnosis that is not on the claim (only {dx_count} present)",
                                  sv1, t, c, element=7, **lkw))
            if len(ptrs) != len(set(ptrs)):
                out.append(_i("L4.SV107_DUP", f"Line {line.lx.el(1)}: duplicate diagnosis pointers", sv1, t, c,
                              element=7, **lkw))
        dtp = line.first("DTP", "472") or claim_dos
        if dtp is None:
            out.append(_i("L4.DTP_472", f"Line {line.lx.el(1)}: service date DTP*472 is required at line level "
                          "(or claim level)", line.lx, t, c, **lkw))
            continue
        start, end = parse_dtp_range(dtp.el(2), dtp.el(3))
        if start is None:
            continue   # malformed dates are reported by Level 1
        if end and start > end:
            out.append(_i("L4.DTP_RANGE", f"Service date range {dtp.el(3)} has from-date after to-date",
                          dtp, t, c, element=3, **lkw))
        if created and end and end > created:
            out.append(_i("L4.DOS_FUTURE", f"Service date {dtp.el(3)} is after the transaction creation date",
                          dtp, t, c, element=3, **lkw))
        if dob and start < dob:
            out.append(_i("L4.DOS_BEFORE_DOB", f"Service date {dtp.el(3)} is before the patient's birth date",
                          dtp, t, c, element=3, **lkw))
    if dob and created and dob > created:
        out.append(_i("L4.DOB_FUTURE", "Patient birth date is in the future", dmg, t, c, element=2))
    return out
