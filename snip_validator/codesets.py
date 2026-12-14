"""External code set provider for SNIP Level 5.

Licensed or frequently-updated code sets (ICD-10-CM, CPT, HCPCS, CARC, NUCC
taxonomy) are NOT bundled. Drop plain-text files (one code per line, optional
`code<TAB>description`) into a directory and pass it with `--codesets DIR`:

    icd10cm.txt     ICD-10-CM codes without the decimal point (CMS, annual Oct 1)
    procedures.txt  CPT and HCPCS Level II codes (AMA license for CPT; CMS for HCPCS)
    modifiers.txt   CPT/HCPCS modifiers
    taxonomy.txt    NUCC provider taxonomy codes
    carc.txt        Claim adjustment reason codes (X12)
    pos.txt         CMS place-of-service codes (overrides the built-in list)

When a list is missing, Level 5 falls back to a format check and marks the
finding source as "placeholder" so it is clear membership was not verified.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

# CMS place of service codes (built-in; refresh from cms.gov when CMS publishes updates)
BUILTIN_POS = {
    "01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16", "17",
    "18", "19", "20", "21", "22", "23", "24", "25", "26", "27", "31", "32", "33", "34", "41", "42", "49",
    "50", "51", "52", "53", "54", "55", "56", "57", "58", "60", "61", "62", "65", "66", "71", "72", "81", "99",
}

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY",
    "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH",
    "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
    "AS", "GU", "MP", "PR", "VI", "FM", "MH", "PW", "AA", "AE", "AP",
}

CAS_GROUP_CODES = {"CO", "CR", "OA", "PI", "PR"}

FILES = {
    "icd10cm": "icd10cm.txt",
    "procedures": "procedures.txt",
    "modifiers": "modifiers.txt",
    "taxonomy": "taxonomy.txt",
    "carc": "carc.txt",
    "pos": "pos.txt",
}


class CodeSets:
    def __init__(self, directory: Optional[str | Path] = None):
        self.lists: dict[str, set[str]] = {}
        if directory:
            d = Path(directory)
            for key, fname in FILES.items():
                p = d / fname
                if p.exists():
                    self.lists[key] = {
                        line.split("\t")[0].strip().upper().replace(".", "")
                        for line in p.read_text(encoding="utf-8").splitlines()
                        if line.strip() and not line.startswith("#")
                    }
        self.lists.setdefault("pos", BUILTIN_POS)

    def has(self, key: str) -> bool:
        return key in self.lists

    def contains(self, key: str, code: str) -> Optional[bool]:
        """True/False if the list is loaded, None if not available."""
        lst = self.lists.get(key)
        if lst is None:
            return None
        return code.upper() in lst

    @property
    def loaded(self) -> list[str]:
        return sorted(self.lists)
