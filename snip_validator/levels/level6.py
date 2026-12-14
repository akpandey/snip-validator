"""SNIP Level 6: product types / line of service (specialty) rules.

Each product rule pack applies only to claims or lines that carry that type of
service. Enable or disable packs with ValidationContext.products.

Severity reflects the 837P IG wording: "Required" notes are errors, while
"Required when the payer requires / when known" notes are warnings, since
whether they apply depends on payer policy.
"""
from __future__ import annotations

import re

from ..model import Issue, make_issue
from ..x12 import Claim, Interchange, ServiceLine, Transaction

L = 6
ALL_PRODUCTS = ("ambulance", "anesthesia", "chiropractic", "dme", "drug", "lab", "mammography")
STC = {"stc_category": "A3", "stc_status": "21"}


def _proc(line: ServiceLine) -> str:
    sv1 = line.first("SV1")
    return sv1.comp(1, 2) if sv1 is not None else ""


def _num(code: str) -> int | None:
    return int(code) if re.fullmatch(r"\d{5}", code) else None


def is_anesthesia(code): n = _num(code); return n is not None and 100 <= n <= 1999
def is_chiro_cmt(code): return code in ("98940", "98941", "98942")
def is_lab(code): n = _num(code); return n is not None and 80047 <= n <= 89398
def is_mammo(code): return code in ("77065", "77066", "77067")
def is_ambulance(code): return bool(re.fullmatch(r"A0\d{3}", code))
def is_dme(code): return bool(re.fullmatch(r"[EK]\d{4}", code))
def is_drug(code): return bool(re.fullmatch(r"J\d{4}", code))


def check(ic: Interchange, ctx) -> list[Issue]:
    enabled = set(ctx.products or ALL_PRODUCTS)
    out: list[Issue] = []
    for g in ic.groups:
        for t in g.transactions:
            for c in t.claims:
                out.extend(_check_claim(c, t, enabled))
    return out


def _i(code, msg, seg, t, c, **kw):
    kw.setdefault("transaction", t.control_number)
    kw.setdefault("claim_id", c.id)
    for k, v in STC.items():
        kw.setdefault(k, v)
    return make_issue(L, code, msg, seg, **kw)


def _payer_filing_code(c: Claim) -> str:
    sub = c.hl.ancestor("22") if c.hl else None
    sbr = sub.first("SBR") if sub else None
    return sbr.el(9) if sbr is not None else ""


def _check_claim(c: Claim, t: Transaction, enabled: set[str]) -> list[Issue]:
    out = []
    claim_segs = c.claim_level_segments()
    pos = c.clm.comp(5, 1)
    filing = _payer_filing_code(c)

    # Ambulance
    amb_lines = [l for l in c.lines if is_ambulance(_proc(l))]
    if "ambulance" in enabled and (pos in ("41", "42") or amb_lines):
        has_cr1 = any(s.id == "CR1" for s in claim_segs) or any(l.first("CR1") for l in c.lines)
        if not has_cr1:
            out.append(_i("L6.AMB_CR1", "Ambulance claim requires ambulance transport information (CR1)",
                          c.clm, t, c, loop="2300"))
        for q, name, loop in (("PW", "pick-up location", "2310E"), ("45", "drop-off location", "2310F")):
            if not any(s.id == "NM1" and s.el(1) == q for s in claim_segs) and \
               not all(l.first("NM1", q) for l in amb_lines or c.lines):
                out.append(_i(f"L6.AMB_NM1_{q}", f"Ambulance claim requires the {name} (NM1*{q})",
                              c.clm, t, c, loop=loop))
        if amb_lines and not any(s.id == "CRC" and s.el(1) == "07" for s in claim_segs) \
           and not any(l.first("CRC", "07") for l in amb_lines):
            out.append(_i("L6.AMB_CRC07", "Ambulance certification (CRC*07) is usually required for ambulance "
                          "transport claims", c.clm, t, c, loop="2300", severity="warning"))

    for line in c.lines:
        code = _proc(line)
        sv1 = line.first("SV1")
        lkw = {"loop": "2400"}
        n = line.lx.el(1)
        if "anesthesia" in enabled and is_anesthesia(code) and sv1.el(3) != "MJ":
            out.append(_i("L6.ANES_MINUTES", f"Line {n}: anesthesia code {code} must be billed in minutes (SV103=MJ)",
                          sv1, t, c, element=3, **lkw))
        if "chiropractic" in enabled and is_chiro_cmt(code):
            if not any(s.id == "CR2" for s in claim_segs):
                out.append(_i("L6.CHIRO_CR2", f"Line {n}: spinal manipulation {code} usually requires spinal "
                              "manipulation service information (CR2)", sv1, t, c, severity="warning", **lkw))
            if not any(s.id == "DTP" and s.el(1) in ("454", "304") for s in claim_segs):
                out.append(_i("L6.CHIRO_DATES", f"Line {n}: chiropractic claims should carry initial treatment "
                              "(DTP*454) or last seen (DTP*304) date", sv1, t, c, severity="warning", **lkw))
        if "dme" in enabled and is_dme(code):
            mods = {sv1.comp(1, k) for k in (3, 4, 5, 6)}
            if "RR" in mods and line.first("CR3") is None:
                out.append(_i("L6.DME_CR3", f"Line {n}: DME rental {code}-RR should include DME certification (CR3)",
                              sv1, t, c, severity="warning", **lkw))
        if "drug" in enabled and is_drug(code):
            lin = next((s for s in line.segments if s.id == "LIN" and s.el(2) == "N4"), None)
            if lin is None:
                sev = "error" if filing == "MC" else "warning"
                out.append(_i("L6.DRUG_NDC", f"Line {n}: drug code {code} requires the NDC (LIN*N4 in 2410)"
                              + (" for Medicaid" if filing == "MC" else " for most payers"),
                              sv1, t, c, severity=sev, loop="2410"))
            elif not any(s.id == "CTP" for s in line.segments):
                out.append(_i("L6.DRUG_CTP", f"Line {n}: NDC requires drug quantity (CTP) in 2410", lin, t, c,
                              loop="2410"))
        if "lab" in enabled and is_lab(code):
            if not any(s.id == "REF" and s.el(1) == "X4" for s in claim_segs) and line.first("REF", "X4") is None:
                sev = "error" if filing == "MB" else "warning"
                out.append(_i("L6.LAB_CLIA", f"Line {n}: lab service {code} requires the CLIA number (REF*X4)",
                              sv1, t, c, severity=sev, **lkw))
        if "mammography" in enabled and is_mammo(code):
            if line.first("REF", "EW") is None and not any(s.id == "REF" and s.el(1) == "EW" for s in claim_segs):
                out.append(_i("L6.MAMMO_CERT", f"Line {n}: mammography {code} requires the mammography "
                              "certification number (REF*EW)", sv1, t, c, severity="warning", **lkw))
    return out
