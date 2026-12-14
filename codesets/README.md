Put external code lists here (or anywhere) and pass `--codesets codesets/`.

| File | Source | Notes |
|---|---|---|
| icd10cm.txt | CMS ICD-10-CM order file | No decimal points. Refresh every Oct 1. |
| procedures.txt | AMA CPT (licensed) + CMS HCPCS Level II | One code per line. |
| modifiers.txt | AMA + CMS | |
| taxonomy.txt | NUCC Health Care Provider Taxonomy | Refresh Jan 1 / Jul 1. |
| carc.txt | X12 Claim Adjustment Reason Codes | |
| pos.txt | CMS Place of Service | Optional: overrides the built-in list. |

Format: one code per line, optionally `CODE<TAB>description`. Lines starting with `#` are ignored.
