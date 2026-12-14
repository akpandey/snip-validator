"""Regenerate the sample 837P files in this folder.

Each broken sample starts from the clean claim set and applies one targeted
defect, so every file demonstrates a specific SNIP level failure. Envelope
counts (SE01/GE01/IEA01) are recomputed unless the defect is about them.

    python samples/make_samples.py
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from snip_validator.levels.level5 import npi_is_valid  # noqa: E402


def npi(base9: str) -> str:
    for d in "0123456789":
        if npi_is_valid(base9 + d):
            return base9 + d
    raise ValueError(base9)


BILLING_NPI = npi("123456789")      # 1234567893
RENDERING_NPI = npi("198765432")


def isa(control="000000101"):
    s = ("ISA*00*          *00*          *ZZ*SUBMITTERID    *ZZ*RECEIVERID     *"
         f"261210*1200*^*00501*{control}*1*T*:~")
    assert len(s) == 106, len(s)
    return s[:-1]


HEADER = [
    "BHT*0019*00*BATCH0001*20261210*1200*CH",
    "NM1*41*2*ACME BILLING SERVICE*****46*SUB12345",
    "PER*IC*JANE DOE*TE*5555551234",
    "NM1*40*2*SAMPLE CLEARINGHOUSE*****46*RECV6789",
]

BILLING = [
    "HL*1**20*1",
    "PRV*BI*PXC*207Q00000X",
    f"NM1*85*2*RIVERSIDE FAMILY MEDICINE*****XX*{BILLING_NPI}",
    "N3*100 MAIN STREET",
    "N4*SPRINGFIELD*IL*627011234",
    "REF*EI*371234567",
]

# Claim A: subscriber is the patient, two lines, totals balance
SUBSCRIBER_A = [
    "HL*2*1*22*0",
    "SBR*P*18*GRP001******CI",
    "NM1*IL*1*SMITH*JOHN****MI*ABC123456789",
    "N3*12 OAK AVENUE",
    "N4*SPRINGFIELD*IL*62704",
    "DMG*D8*19800115*M",
    "NM1*PR*2*BLUE SAMPLE HEALTH*****PI*PAYER01",
]
CLAIM_A = [
    "CLM*PCN-A-0001*150.00***11:B:1*Y*A*Y*Y",
    "HI*ABK:E119*ABF:I10",
    f"NM1*82*1*JONES*MARY****XX*{RENDERING_NPI}",
    "PRV*PE*PXC*207Q00000X",
    "LX*1",
    "SV1*HC:99214*110.00*UN*1***1:2",
    "DTP*472*D8*20261201",
    "LX*2",
    "SV1*HC:83036*40.00*UN*1***1",
    "DTP*472*D8*20261201",
    "REF*X4*12D3456789",
]

# Claim B: dependent patient, secondary claim with COB balancing (2320/2430)
SUBSCRIBER_B = [
    "HL*3*1*22*1",
    "SBR*S**GRP002******CI",
    "NM1*IL*1*DOE*ROBERT****MI*XYZ987654321",
    "N3*45 ELM STREET",
    "N4*SPRINGFIELD*IL*62702",
    "DMG*D8*19750520*M",
    "NM1*PR*2*ACME MUTUAL*****PI*PAYER02",
    "HL*4*3*23*0",
    "PAT*19",
    "NM1*QC*1*DOE*EMMA",
    "N3*45 ELM STREET",
    "N4*SPRINGFIELD*IL*62702",
    "DMG*D8*20150310*F",
]
CLAIM_B = [
    "CLM*PCN-B-0002*200.00***11:B:1*Y*A*Y*Y",
    "REF*X4*12D3456789",
    "HI*ABK:J069",
    "SBR*P*01*GRP777******CI",
    "AMT*D*120.00",
    "OI***Y***Y",
    "NM1*IL*1*DOE*ROBERT****MI*PRI555000111",
    "NM1*PR*2*PRIMARY HEALTH PLAN*****PI*PRIM01",
    "LX*1",
    "SV1*HC:99213*150.00*UN*1***1",
    "DTP*472*D8*20261202",
    "SVD*PRIM01*90.00*HC:99213**1",
    "CAS*CO*45*40.00",
    "CAS*PR*2*20.00",
    "DTP*573*D8*20261205",
    "LX*2",
    "SV1*HC:87880*50.00*UN*1***1",
    "DTP*472*D8*20261202",
    "SVD*PRIM01*30.00*HC:87880**1",
    "CAS*CO*45*20.00",
    "DTP*573*D8*20261205",
]


def build(body: list[str], *, isa_ctrl="000000101", st_ctrl="0001", se_count=None, se_ctrl=None,
          ge_count=None, iea_ctrl=None, st03="005010X222A1") -> str:
    txn = [f"ST*837*{st_ctrl}*{st03}"] + body
    txn.append(f"SE*{se_count if se_count is not None else len(txn) + 1}*{se_ctrl or st_ctrl}")
    segs = [isa(isa_ctrl), "GS*HC*SUBMITTERID*RECEIVERID*20261210*1200*101*X*005010X222A1"] + txn + \
           [f"GE*{ge_count if ge_count is not None else 1}*101", f"IEA*1*{iea_ctrl or isa_ctrl}"]
    return "~\n".join(segs) + "~\n"


def body(**over) -> list[str]:
    parts = dict(header=HEADER, billing=BILLING, sub_a=SUBSCRIBER_A, claim_a=CLAIM_A,
                 sub_b=SUBSCRIBER_B, claim_b=CLAIM_B)
    parts.update(over)
    return sum((list(parts[k]) for k in ("header", "billing", "sub_a", "claim_a", "sub_b", "claim_b")), [])


def replace(lines: list[str], old: str, new: str | None) -> list[str]:
    assert any(l == old for l in lines), old
    return [l if l != old else new for l in lines if not (l == old and new is None)]


SAMPLES = {
    # Clean file: passes Levels 1-6 (Level 7 depends on partner config)
    "00_valid_837p.edi": build(body()),

    # Level 1: SE01 count wrong, IEA02 mismatch, bad date, element too long
    "L1_integrity_errors.edi": build(
        body(claim_a=replace(CLAIM_A, "DTP*472*D8*20261201", "DTP*472*D8*20261301")),
        se_count=12, iea_ctrl="000000999")
        .replace("CLM*PCN-A-0001", "CLM*PCN-A-0001-THIS-CLAIM-ID-IS-FAR-TOO-LONG-FOR-X12"),

    # Level 2: wrong ST03, missing payer NM1*PR, bad SBR09, missing SV107 pointer
    "L2_requirement_errors.edi": build(
        body(sub_a=replace(replace(SUBSCRIBER_A, "SBR*P*18*GRP001******CI", "SBR*P*18*GRP001******XX"),
                           "NM1*PR*2*BLUE SAMPLE HEALTH*****PI*PAYER01", None),
             claim_a=replace(CLAIM_A, "SV1*HC:83036*40.00*UN*1***1", "SV1*HC:83036*40.00*UN*1")),
        st03="005010X222"),

    # Level 3: CLM02 != sum(SV102), COB AMT*D != sum(SVD02), line CAS imbalance
    "L3_balancing_errors.edi": build(
        body(claim_a=replace(CLAIM_A, "CLM*PCN-A-0001*150.00***11:B:1*Y*A*Y*Y", "CLM*PCN-A-0001*175.00***11:B:1*Y*A*Y*Y"),
             claim_b=replace(replace(CLAIM_B, "AMT*D*120.00", "AMT*D*125.00"), "CAS*PR*2*20.00", "CAS*PR*2*15.00"))),

    # Level 4: replacement claim w/o REF*F8, dx pointer 3 with only 2 dx, DOS after BHT date,
    #          SBR02=18 with a dependent HL, PO Box billing address
    "L4_situational_errors.edi": build(
        body(billing=replace(BILLING, "N3*100 MAIN STREET", "N3*PO BOX 1234"),
             claim_a=replace(replace(CLAIM_A, "CLM*PCN-A-0001*150.00***11:B:1*Y*A*Y*Y",
                                     "CLM*PCN-A-0001*150.00***11:B:7*Y*A*Y*Y"),
                             "SV1*HC:83036*40.00*UN*1***1", "SV1*HC:83036*40.00*UN*1***3"),
             sub_b=replace(SUBSCRIBER_B, "SBR*S**GRP002******CI", "SBR*S*18*GRP002******CI"),
             claim_b=replace(CLAIM_B, "DTP*472*D8*20261202", "DTP*472*D8*20261231"))),

    # Level 5: bad NPI check digit, invalid POS, ICD-10 with decimal, bad CPT, bad state, bad taxonomy
    "L5_codeset_errors.edi": build(
        body(billing=replace(replace(BILLING, f"NM1*85*2*RIVERSIDE FAMILY MEDICINE*****XX*{BILLING_NPI}",
                                     "NM1*85*2*RIVERSIDE FAMILY MEDICINE*****XX*1234567890"),
                             "PRV*BI*PXC*207Q00000X", "PRV*BI*PXC*207Q0000"),
             sub_a=replace(SUBSCRIBER_A, "N4*SPRINGFIELD*IL*62704", "N4*SPRINGFIELD*ZZ*6270"),
             claim_a=replace(replace(replace(CLAIM_A, "CLM*PCN-A-0001*150.00***11:B:1*Y*A*Y*Y",
                                             "CLM*PCN-A-0001*150.00***98:B:1*Y*A*Y*Y"),
                                     "HI*ABK:E119*ABF:I10", "HI*ABK:E11.9*ABF:I10"),
                             "SV1*HC:83036*40.00*UN*1***1", "SV1*HC:8303*40.00*UN*1***1"))),

    # Level 6: anesthesia in units, ambulance without CR1/pick-up/drop-off, J-code without NDC on Medicaid
    "L6_product_errors.edi": build(
        body(sub_a=replace(SUBSCRIBER_A, "SBR*P*18*GRP001******CI", "SBR*P*18*GRP001******MC"),
             claim_a=[
                 "CLM*PCN-A-0001*1200.00***41:B:1*Y*A*Y*Y",
                 "HI*ABK:S72001A",
                 "LX*1", "SV1*HC:A0427*900.00*UN*1***1", "DTP*472*D8*20261201",
                 "LX*2", "SV1*HC:00400*250.00*UN*4***1", "DTP*472*D8*20261201",
                 "LX*3", "SV1*HC:J1100*50.00*UN*1***1", "DTP*472*D8*20261201",
             ])),

    # Level 7 (run with config/partner_rules.example.json): bad member ID format for PAYER01,
    # MRI without prior auth REF*G1, and a procedure this payer does not accept
    "L7_partner_errors.edi": build(
        body(sub_a=replace(SUBSCRIBER_A, "NM1*IL*1*SMITH*JOHN****MI*ABC123456789", "NM1*IL*1*SMITH*JOHN****MI*12345"),
             claim_a=[
                 "CLM*PCN-A-0001*1360.00***11:B:1*Y*A*Y*Y",
                 "HI*ABK:G43909",
                 "LX*1", "SV1*HC:70551*1200.00*UN*1***1", "DTP*472*D8*20261201",
                 "LX*2", "SV1*HC:99214*110.00*UN*1***1", "DTP*472*D8*20261201",
                 "LX*3", "SV1*HC:99499*50.00*UN*1***1", "DTP*472*D8*20261201",
             ])),
}


def main() -> None:
    for name, text in SAMPLES.items():
        (HERE / name).write_text(text, encoding="utf-8")
        print("wrote", name)


if __name__ == "__main__":
    main()
