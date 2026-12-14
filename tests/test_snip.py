from datetime import date
from pathlib import Path

import pytest

from snip_validator import ValidationContext, validate_file, validate_text
from snip_validator.ack999 import build_999
from snip_validator.codesets import CodeSets
from snip_validator.levels.level5 import npi_is_valid
from snip_validator.levels.level7 import load_partner_config

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
PARTNER = ROOT / "config" / "partner_rules.example.json"


def ctx(**kw):
    kw.setdefault("today", date(2026, 12, 14))
    return ValidationContext(**kw)


def codes(report, level=None, severity="error"):
    return sorted({i.code for i in report.issues
                   if (level is None or i.level == level) and (severity is None or i.severity == severity)})


def run(name, **kw):
    return validate_file(SAMPLES / name, ctx=ctx(**kw))[0]


def test_valid_file_passes_all_levels_including_partner_rules():
    r = run("00_valid_837p.edi", partner_config=load_partner_config(PARTNER))
    assert r.issues == [], r.to_text()
    assert r.transactions == {"0001": "accepted"}
    assert [c.status for c in r.claims] == ["accepted", "accepted"]


def test_level1_integrity():
    r = run("L1_integrity_errors.edi")
    assert codes(r, 1) == ["L1.BAD_DATE", "L1.IEA_CONTROL", "L1.SE_COUNT", "L1.TOO_LONG"]
    assert r.transactions["0001"] == "rejected"
    assert all(c.status == "rejected-999" for c in r.claims)


def test_level2_requirements():
    r = run("L2_requirement_errors.edi")
    assert codes(r, 1) == []
    assert codes(r, 2) == ["L2.2010BB_MISSING", "L2.SBR09", "L2.ST03", "L2.SV107_MISSING"]
    assert r.transactions["0001"] == "rejected"


def test_level3_balancing():
    r = run("L3_balancing_errors.edi")
    assert codes(r, 1) == codes(r, 2) == []
    assert codes(r, 3) == ["L3.AMT_D_SVD02", "L3.CLM02_SV102", "L3.SV102_SVD_CAS"]
    assert r.transactions["0001"] == "accepted"
    assert {c.claim_id: c.status for c in r.claims} == {"PCN-A-0001": "rejected", "PCN-B-0002": "rejected"}
    assert all(i.stc_category == "A3" for i in r.issues if i.level == 3)


def test_level4_situational():
    r = run("L4_situational_errors.edi")
    assert codes(r, 4) == ["L4.2010AA_PO_BOX", "L4.DOS_FUTURE", "L4.REF_F8", "L4.SBR02_PATIENT", "L4.SV107_POINTER"]
    assert set(codes(r)) == set(codes(r, 4))


def test_level5_code_sets_format_only():
    r = run("L5_codeset_errors.edi")
    assert codes(r, 5) == ["L5.ICD10_DECIMAL", "L5.NPI_CHECK_DIGIT", "L5.POS_CODE", "L5.PROC_FORMAT",
                           "L5.STATE_CODE", "L5.TAXONOMY_FORMAT", "L5.ZIP_FORMAT"]
    # billing-provider NPI error inherits down to every claim under that HL
    b = next(c for c in r.claims if c.claim_id == "PCN-B-0002")
    assert b.status == "rejected" and {"L5.NPI_CHECK_DIGIT", "L5.TAXONOMY_FORMAT"} <= {i.code for i in b.issues}
    assert any("format-only" in n for n in r.notes)


def test_level5_with_external_code_lists(tmp_path):
    (tmp_path / "icd10cm.txt").write_text("E119\nI10\n")          # J069 deliberately missing
    (tmp_path / "procedures.txt").write_text("99214\n83036\n99213\n87880\n")
    r = run("00_valid_837p.edi", codesets=CodeSets(tmp_path))
    assert codes(r, 5) == ["L5.ICD10CM_UNKNOWN"]
    assert r.issues[0].value == "ABK:J069" and r.issues[0].rule_source == "external-list"


def test_level6_product_types():
    r = run("L6_product_errors.edi")
    assert codes(r, 6) == ["L6.AMB_CR1", "L6.AMB_NM1_45", "L6.AMB_NM1_PW", "L6.ANES_MINUTES", "L6.DRUG_NDC"]
    assert codes(r, 6, "warning") == ["L6.AMB_CRC07"]


def test_level6_products_can_be_disabled():
    r = run("L6_product_errors.edi", products=["anesthesia"])
    assert codes(r, 6) == ["L6.ANES_MINUTES"]


def test_level7_partner_rules():
    r = run("L7_partner_errors.edi", partner_config=load_partner_config(PARTNER))
    assert codes(r, 7) == ["L7.BSH-001", "L7.BSH-003", "L7.BSH-004"]
    assert set(codes(r)) == set(codes(r, 7))


def test_level7_skipped_without_config():
    r = run("L7_partner_errors.edi")
    assert r.passed
    assert any("Level 7 skipped" in n for n in r.notes)


@pytest.mark.parametrize("npi,ok", [("1234567893", True), ("1234567890", False), ("123456789", False)])
def test_npi_check_digit(npi, ok):
    assert npi_is_valid(npi) is ok


def test_999_ack_for_rejected_transaction():
    r, ic = validate_file(SAMPLES / "L1_integrity_errors.edi", ctx=ctx(), levels=[1, 2])
    ack = build_999(r, ic)
    segs = [s.strip() for s in ack.split("~") if s.strip()]
    assert segs[2] == "ST*999*0001*005010X231A1"
    assert "IK4*1**5*PCN-A-0001-THIS-CLAIM-ID-IS-FAR-TOO-LONG-FOR-X12" in segs
    assert "IK5*R*4*5" in segs           # 4 = SE count mismatch, 5 = segment errors
    assert "AK9*R*1*1*0" in segs
    se = next(s for s in segs if s.startswith("SE*"))
    st_idx = segs.index("ST*999*0001*005010X231A1")
    assert se == f"SE*{segs.index(se) - st_idx + 1}*0001"


def test_999_ack_accepts_clean_file():
    r, ic = validate_file(SAMPLES / "00_valid_837p.edi", ctx=ctx())
    ack = build_999(r, ic)
    assert "IK5*A~" in ack and "AK9*A*1*1*1~" in ack


def test_stop_on_failure():
    r, _ = validate_file(SAMPLES / "L2_requirement_errors.edi", ctx=ctx(), stop_on_failure=True)
    assert r.levels_run == [1, 2]
    assert max(i.level for i in r.issues) == 2


def test_level_selection():
    r, _ = validate_file(SAMPLES / "L3_balancing_errors.edi", ctx=ctx(), levels=[1, 2])
    assert r.passed


def test_unparseable_input():
    r, ic = validate_text("this is not x12", ctx=ctx())
    assert ic is None and codes(r) == ["L1.UNPARSEABLE"]


def test_missing_trailers_reported():
    raw = (SAMPLES / "00_valid_837p.edi").read_text()
    truncated = raw[: raw.index("SE*")]
    r, _ = validate_text(truncated, ctx=ctx(), levels=[1])
    assert {"L1.SE_MISSING", "L1.GE_MISSING", "L1.IEA_MISSING"} <= set(codes(r, 1))


def test_alternate_delimiters():
    raw = (SAMPLES / "00_valid_837p.edi").read_text()
    alt = raw.replace("*", "|").replace("~", "\n").replace("\n\n", "\n")
    r, _ = validate_text(alt, ctx=ctx())
    assert r.passed, r.to_text()


def test_json_report_shape():
    import json
    r = run("L3_balancing_errors.edi")
    d = json.loads(r.to_json())
    assert d["summary"]["3"]["errors"] == 3
    assert d["issues"][0]["response"] == "277CA"
