# SNIP Level 1–7 validator for X12 837P

A dependency-free Python (3.10+) validator for HIPAA X12 **837 Professional (005010X222A1)** files
that runs the seven WEDI SNIP test types and reports every finding by level, with a 999 / 277CA
disposition for each transaction set and claim.

```bash
python -m snip_validator samples/00_valid_837p.edi                       # text report, all 7 levels
python -m snip_validator samples/*.edi --levels 1-5 --format json         # JSON for pipelines
python -m snip_validator claims.edi --codesets codesets/ \
       --partner-config config/partner_rules.example.json --ack999 out.999
python -m pytest -q                                                       # 22 tests
```

Exit code is 0 when no errors are found, 1 otherwise (warnings do not fail).

## What each level checks

| Level | Name | Checks implemented | Real or placeholder |
|---|---|---|---|
| 1 | Integrity | ISA fixed width (106 chars, 16 elements, field widths), ISA date/time/version/usage; IEA/GE/SE counts and control numbers; duplicate GS06/ST02; missing ST/SE/GS/GE/IEA; unknown segment IDs; X12 character set; element count; data types AN/ID/N0/R/DT/TM; min/max length; mandatory standard elements; DTP D8/RD8 dates | Real. Element dictionary covers the ~45 segments used by 837P, not the full X12 dictionary. |
| 2 | Implementation guide | ST/GS version 005010X222A1, BHT codes, 1000A/1000B, HL hierarchy (sequence, parent, nesting 20→22→23, HL04), 2010AA NPI + N3/N4 + tax ID, SBR01/SBR09 code values, 2010BA/BB, 2000C PAT/NM1*QC/DMG, CLM required elements and CLM05/06/07/08/09 values, HI principal ABK + ABF, no ICD-9, LX sequence, 50-line and 5000-claim limits, SV1 required elements and qualifiers | Real, from the 837P TR3. Not every TR3 element usage note is encoded. |
| 3 | Balancing | CLM02 = ΣSV102; per other payer AMT*D = ΣSVD02; per line SV102 = SVD02 + ΣCAS; AMT*F5 ≤ CLM02 | Real. |
| 4 | Situational | SBR02=18 vs presence of 2000C; subscriber DMG when patient; claims under the right HL; REF*F8 for frequency 7/8; DTP*439 and CLM11-4 for accidents; DTP*435 for inpatient POS; SV107 pointers exist, are 1–12 and unique; DTP*472 present; date range order; DOS not after BHT04; DOS not before DOB; no PO Box in 2010AA; person vs org name fields | Real, from TR3 situational notes. A representative set, not exhaustive. |
| 5 | External code sets | NPI check digit (Luhn, 80840 prefix); CMS place of service list; US state codes; ZIP format; EIN format; gender; CAS group codes; NDC 11-digit format; format checks for ICD-10-CM (incl. no decimal), CPT, HCPCS, modifiers, NUCC taxonomy | NPI, POS, states, CAS group are **real**. ICD-10, CPT/HCPCS, modifiers, taxonomy and CARC are **format-only placeholders** until you supply lists via `--codesets` (CPT is AMA-licensed, so it is not bundled). Then membership is checked for real. |
| 6 | Product type / line of service | Ambulance (CR1, NM1*PW, NM1*45, CRC*07), anesthesia in minutes, chiropractic CR2 / dates, DME rental CR3, J-code NDC (error for Medicaid SBR09=MC), lab CLIA REF*X4 (error for Medicare Part B), mammography REF*EW | Rules are real TR3 notes; severity for "required when the payer requires" notes is a **policy choice** (warning) you should tune. Packs can be switched off with `--products`. |
| 7 | Trading partner | JSON rule DSL keyed by payer ID (2010BB NM109): `element_pattern`, `allowed_values`, `required_segment` (with `when_procedure` / `when_pos`), `max_claim_charge`, `max_lines`, `disallowed_procedures`, `receiver_id` | Engine is real; the bundled payer rules in `config/partner_rules.example.json` are **illustrative examples**, not real payer companion guide rules. |

## Dispositions (how a clearinghouse would respond)

* **Levels 1–2** errors reject the whole transaction set and are reported on a **999**
  (`--ack999 FILE` writes one with AK1/AK2/IK3/IK4/IK5/AK9). Claims show `rejected-999`.
* **Levels 3–7** errors reject individual claims and map to a **277CA** (each issue carries an
  `stc_category` such as A3/A7 and a suggested `stc_status`). Errors on provider, subscriber or
  patient segments are inherited by every claim under that HL.
* `--stop-on-failure` stops at the first level with errors, like a gated pipeline.

## Sample files (`samples/`)

| File | Demonstrates |
|---|---|
| `00_valid_837p.edi` | Clean file: 2 claims, dependent patient, COB secondary claim with 2320/2430. Passes all 7 levels with the example partner config. |
| `L1_integrity_errors.edi` | SE01 count, IEA02 mismatch, CLM01 too long, invalid date |
| `L2_requirement_errors.edi` | Wrong ST03, missing payer loop, bad SBR09, missing diagnosis pointer |
| `L3_balancing_errors.edi` | CLM02 vs lines, AMT*D vs SVD02, line SV102 vs SVD02 + CAS |
| `L4_situational_errors.edi` | Replacement claim without REF*F8, bad dx pointer, future DOS, SBR02 conflict, PO Box |
| `L5_codeset_errors.edi` | Bad NPI check digit, invalid POS, ICD-10 with decimal, bad CPT, state, ZIP, taxonomy |
| `L6_product_errors.edi` | Ambulance without CR1 / pick-up / drop-off, anesthesia in units, J-code without NDC on Medicaid |
| `L7_partner_errors.edi` | Member ID format, MRI without prior auth, disallowed code (use with the example config) |

`python samples/make_samples.py` regenerates them; envelope counts are recomputed automatically.

## Layout

```
snip_validator/
  x12.py         tolerant tokenizer + envelope/HL/claim/line model (never raises on bad structure)
  model.py       Issue / Report, text + JSON output, 999 vs 277CA routing
  engine.py      runs levels, computes transaction and claim dispositions
  codesets.py    pluggable external code lists + built-in POS / state lists
  ack999.py      999 generator
  levels/level1..7.py
config/partner_rules.example.json
codesets/README.md
samples/  tests/
```

## Known limits

* 837P only. 837I (X223A2) and 837D (X224A2) need their own Level 2 / 6 rule packs; the parser,
  Level 1, 3, 5 and 7 are largely reusable.
* The loop model is a positional HL/CLM/LX walker, not a full schema-driven loop parser, so
  segment-order (IK304=7) checks within a loop are not implemented.
* One interchange per file. Repetition separators are detected but not used by any rule yet.
* For a missing segment, the 999 IK3 names the parent segment (e.g. the HL) rather than the
  missing segment ID.
* 277CA is reported as data on each issue (category / status codes); an X12 277CA file is not
  generated yet.
