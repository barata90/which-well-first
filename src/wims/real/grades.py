"""Turn free-text steel grades into a grade and a yield strength.

The offshore casing reports hold about a thousand spellings of the same few dozen steels ("X-80", "X 80", "X--80",
"X80", "N-8O" with the letter O). The rules below run from the most specific to the most general, and every spelling
ends up in the ``grade_alias`` table with the rule that decided it, so a person can check or overrule any of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# yield strengths (ksi) that exist for casing, line pipe and proprietary steels
KNOWN_KSI = (
    35,
    40,
    42,
    46,
    50,
    52,
    55,
    56,
    60,
    65,
    70,
    75,
    80,
    85,
    90,
    95,
    100,
    105,
    110,
    115,
    120,
    125,
    130,
    135,
    140,
    150,
    155,
)

# names of threads and couplings that carry numbers of their own and would be mistaken for a grade
_CONNECTIONS = [
    r"\bXT ?-?\d?[- ]?\d*\s?GT?B?\b",
    r"\bXT\d\S*",
    r"\b(?:S|H|SQ[- ]?S|HDX?)[- ]?90\S*",
    r"\b90 ?D?ME?\b",
    r"\bW(?:EDGE|EDG)?[ -]?[56]\d\d\w*",
    r"\bSLIJ[- ]?\w*",
    r"\bMAC[- ]?(?:II|2|I)?\b",
    r"\b(?:BU?RST|BURSTY|BUSRT|RUPTURE|RUP)\.? ?(?:DIS[CK]S?|DSK)?\S*(?: \d{4,5})?",
    r"\bVAM ?\w*",
    r"\bTSH\b.*$",
    r"\bQT/?MT\b",
    r"\b\d+(?:\.\d+)?[\"¿'] ?",
    r"\b10K\b",
    r"\bDQ[- ]?S60D?\b",
    r"\bWLSF\b",
    r"\bSLSF\b",
    r"\bPBR\b",
]
_API = {  # letter in front of the number -> grade family
    "H": {40},
    "J": {55},
    "K": {55},
    "M": {65},
    "N": {80},
    "L": {80},
    "R": {95},
    "S": {95, 80, 105, 135},
    "T": {95},
    "C": {75, 90, 95, 100, 110},
    "P": {105, 110},
    "Q": {125},
    "V": {150},
    "X": {42, 46, 50, 52, 56, 60, 65, 70, 80, 85},
}


@dataclass(frozen=True)
class Grade:
    code: str | None  # e.g. "Q-125", "PROP-140"; None when the text cannot be read
    yield_psi: int | None
    rule: str  # which rule decided


def _tidy(text: str) -> str:
    s = text.upper().replace("\u00a0", " ").strip()
    s = re.sub(r"(?<=\d)O\b|(?<=[A-Z][- ])O(?=\d)", "0", s)  # N-8O -> N-80
    for pattern in _CONNECTIONS:
        s = re.sub(pattern, " ", s)
    s = re.sub(r"[\"'`=.,;:_/\\()+*#&]+", " ", s)
    s = re.sub(r"\s*-[\s-]*", "-", s)
    return re.sub(r"\s+", " ", s).strip(" -")


def read_grade(text: str | None) -> Grade:
    raw = (text or "").strip()
    if raw in ("", "0", "0.0", "00", "N/A", "NA", "UNKNOWN", "UNK", "?", "-"):
        return Grade(None, None, "missing")
    s = _tidy(raw)
    if not s:
        return Grade(None, None, "no grade in the text")
    # 1. API letter directly in front of its number: Q-125, HCP 110, EX80, N-80/L-80
    for letters, number in re.findall(r"([A-Z]+)[- ]?(\d{2,3})(?!\d)", s):
        letter, ksi = letters[-1], int(number)
        if ksi in _API.get(letter, ()) and not letters.endswith(("CR", "TN", "SM", "VM", "JFE", "SD", "NK")):
            family = "X" if letter == "X" else letter
            return Grade(f"{family}-{ksi}", ksi * 1000, "API letter and number")
    # 2. grade B and A25 line pipe
    if re.fullmatch(r"(?:GR(?:ADE)?[- ]?)?B(?: SMLS)?", s):
        return Grade("B", 35_000, "line pipe grade B")
    # 3. proprietary steels: the last number that is a known strength (VM125HC, TN-125, SM13CRS-110, 110CR13S)
    numbers = [int(n) for n in re.findall(r"(?<!\d)(\d{2,3})(?!\d)", s)]
    hits = [n for n in numbers if n in KNOWN_KSI and n >= 40]
    if hits:
        return Grade(f"PROP-{max(hits)}", max(hits) * 1000, "strength number in a trade name")
    return Grade(None, None, "not readable")
