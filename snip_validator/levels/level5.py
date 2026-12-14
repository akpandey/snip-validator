"""SNIP Level 5: external code sets.

Real checks: NPI check digit (Luhn with 80840 prefix), CMS place of service,
US state codes, ZIP format, CAS group codes, ICD-10/CPT/HCPCS/modifier/taxonomy
formats. Membership checks for ICD-10-CM, CPT/HCPCS, modifiers, taxonomy and
CARC run only when the code list is supplied (see codesets.py).
"""
from __future__ import annotations

import re

from ..model import Issue, make_issue
from ..x12 import Interchange, Segment, Transaction
from ..codesets import CAS_GROUP_CODES, US_STATES

L = 5
STC_DX = {"stc_category": "A7", "stc_status": "255"}    # 255: Diagnosis code
STC_PROC = {"stc_category": "A7", "stc_status": "454"}  # 454: Procedure code for services rendered
STC_GEN = {"stc_category": "A7", "stc_status": "21"}

ICD10_RE = re.compile(r"^[A-Z][0-9][0-9A-Z][0-9A-Z]{0,4}$")
CPT_RE = re.compile(r"^\d{4}[0-9FTU]$")
HCPCS_RE = re.compile(r"^[A-V]\d{4}$")
MOD_RE = re.compile(r"^[A-Z0-9]{2}$")
TAXONOMY_RE = re.compile(r"^\d{3}[0-9A-Z]{6}X$")
ZIP_RE = re.compile(r"^\d{5}(\d{4})?$")
NDC_RE = re.compile(r"^\d{11}$")


def npi_is_valid(npi: str) -> bool:
    """CMS NPI check digit: Luhn over '80840' + first 9 digits."""
    if not re.fullmatch(r"\d{10}", npi or ""):
        return False
    digits = [int(c) for c in "80840" + npi[:9]]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - total % 10) % 10 == int(npi[9])


def check(ic: Interchange, ctx) -> list[Issue]:
    cs = ctx.codesets
    out: list[Issue] = []
    for g in ic.groups:
        for t in g.transactions:
            claim_of = {}
            for c in t.claims:
                for s in c.segments:
                    claim_of[id(s)] = c.id
                for line in c.lines:
                    for s in line.segments:
                        claim_of[id(s)] = c.id
            for seg in t.segments:
                cid = claim_of.get(id(seg))
                out.extend(_check_segment(seg, t, cid, cs))
    return out


def _i(code, msg, seg: Segment, t: Transaction, cid, stc=STC_GEN, **kw):
    kw.setdefault("transaction", t.control_number)
    if cid:
        kw.setdefault("claim_id", cid)
        for k, v in stc.items():
            kw.setdefault(k, v)
    return make_issue(L, code, msg, seg, **kw)


def _membership(cs, key, code, seg, t, cid, stc, label, **kw) -> list[Issue]:
    found = cs.contains(key, code)
    if found is False:
        return [_i(f"L5.{key.upper()}_UNKNOWN", f"{label} '{code}' is not in the loaded {key} code list",
                   seg, t, cid, stc, rule_source="external-list", **kw)]
    return []


def _check_segment(seg: Segment, t: Transaction, cid, cs) -> list[Issue]:
    out: list[Issue] = []
    sid = seg.id
    if sid == "NM1" and seg.el(8) == "XX" and seg.el(9):
        if not npi_is_valid(seg.el(9)):
            out.append(_i("L5.NPI_CHECK_DIGIT", f"NM1*{seg.el(1)} NPI '{seg.el(9)}' fails the NPI check digit",
                          seg, t, cid, element=9))
    elif sid == "REF" and seg.el(1) == "EI" and not re.fullmatch(r"\d{9}", seg.el(2)):
        out.append(_i("L5.EIN_FORMAT", f"Employer ID '{seg.el(2)}' must be 9 digits with no dash", seg, t, cid, element=2))
    elif sid == "N4":
        country = seg.el(4)
        if not country or country == "US":
            if seg.el(2) not in US_STATES:
                out.append(_i("L5.STATE_CODE", f"N402 '{seg.el(2)}' is not a valid US state code", seg, t, cid, element=2))
            if not ZIP_RE.match(seg.el(3)):
                out.append(_i("L5.ZIP_FORMAT", f"N403 '{seg.el(3)}' must be a 5 or 9 digit ZIP", seg, t, cid, element=3))
    elif sid == "PRV" and seg.el(2) == "PXC":
        code = seg.el(3)
        if not TAXONOMY_RE.match(code):
            out.append(_i("L5.TAXONOMY_FORMAT", f"Taxonomy '{code}' is not a valid NUCC format (10 chars ending X)",
                          seg, t, cid, element=3))
        else:
            out.extend(_membership(cs, "taxonomy", code, seg, t, cid, STC_GEN, "Taxonomy", element=3))
    elif sid == "DMG" and seg.el(3) and seg.el(3) not in ("F", "M", "U"):
        out.append(_i("L5.GENDER", f"DMG03 '{seg.el(3)}' must be F, M or U", seg, t, cid, element=3))
    elif sid == "CLM":
        pos = seg.comp(5, 1)
        if pos and not cs.contains("pos", pos):
            out.append(_i("L5.POS_CODE", f"CLM05-1 '{pos}' is not a CMS place of service code", seg, t, cid,
                          element=5, component=1))
    elif sid == "SV1":
        pos = seg.el(5)
        if pos and not cs.contains("pos", pos):
            out.append(_i("L5.POS_CODE", f"SV105 '{pos}' is not a CMS place of service code", seg, t, cid, element=5))
        qual, code = seg.comp(1, 1), seg.comp(1, 2)
        if qual == "HC" and code:
            if not (CPT_RE.match(code) or HCPCS_RE.match(code)):
                out.append(_i("L5.PROC_FORMAT", f"SV101-2 '{code}' is not a valid CPT or HCPCS code format",
                              seg, t, cid, STC_PROC, element=1, component=2))
            else:
                out.extend(_membership(cs, "procedures", code, seg, t, cid, STC_PROC, "Procedure code",
                                       element=1, component=2))
        for k in (3, 4, 5, 6):
            m = seg.comp(1, k)
            if m:
                if not MOD_RE.match(m):
                    out.append(_i("L5.MODIFIER_FORMAT", f"Modifier '{m}' must be 2 alphanumeric characters",
                                  seg, t, cid, STC_PROC, element=1, component=k))
                else:
                    out.extend(_membership(cs, "modifiers", m, seg, t, cid, STC_PROC, "Modifier",
                                           element=1, component=k))
    elif sid == "HI":
        for e in range(1, 13):
            qual, code = seg.comp(e, 1), seg.comp(e, 2)
            if not code or qual not in ("ABK", "ABF", "ABJ", "ABN", "APR"):
                continue
            if "." in code:
                out.append(_i("L5.ICD10_DECIMAL", f"ICD-10 code '{code}' must be sent without the decimal point",
                              seg, t, cid, STC_DX, element=e, component=2))
            elif not ICD10_RE.match(code):
                out.append(_i("L5.ICD10_FORMAT", f"'{code}' is not a valid ICD-10-CM code format", seg, t, cid,
                              STC_DX, element=e, component=2))
            else:
                out.extend(_membership(cs, "icd10cm", code, seg, t, cid, STC_DX, "ICD-10-CM code",
                                       element=e, component=2))
    elif sid == "CAS":
        if seg.el(1) not in CAS_GROUP_CODES:
            out.append(_i("L5.CAS_GROUP", f"CAS01 '{seg.el(1)}' is not a valid claim adjustment group code",
                          seg, t, cid, element=1))
        for rp in range(2, 20, 3):
            r = seg.el(rp)
            if r:
                out.extend(_membership(cs, "carc", r, seg, t, cid, STC_GEN, "Adjustment reason code", element=rp))
    elif sid == "LIN" and seg.el(2) == "N4" and not NDC_RE.match(seg.el(3)):
        out.append(_i("L5.NDC_FORMAT", f"NDC '{seg.el(3)}' must be 11 digits (5-4-2) with no dashes",
                      seg, t, cid, element=3))
    return out
