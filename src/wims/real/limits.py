"""From casing records to the pressure each annulus may hold.

The rule is the one US regulators published for offshore wells (MMS NTL 2009-G01, taken from API RP 90). For the annulus
between an outer and an inner string the limit is the lowest of

* 50% of the burst rating of the outer string,
* 80% of the burst rating of the next string outside it,
* 75% of the collapse rating of the inner string;

and for the last pressure string of the well, the lower of 30% of its burst rating and 75% of the inner collapse rating.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .grades import read_grade
from .pipe import ratings

DRIVE_PIPE_OD = 24.0  # drive and structural pipe is not a pressure barrier
SURFACE_TOP_FT = 500.0  # a string whose top is deeper than this is a liner
SHALLOW_SHOE_FT = 1500.0  # outermost shoe no deeper than this: shallow water, casing comes back to the platform
MIN_CLEARANCE_IN = 0.75  # less room than this between two strings: one crossover string, not two
SHARES = {"outer": 0.50, "next_outer": 0.80, "inner": 0.75, "last_outer": 0.30}


@dataclass
class String:
    od_in: float
    shoe_ft: float
    wall_in: float | None
    burst_psi: float | None
    collapse_psi: float | None
    problem: str | None  # why no rating could be computed
    sections: int = 1

    @property
    def inside(self) -> float:
        return self.od_in - 2 * (self.wall_in or 0.4)


def rate_section(
    od: float, weight: float, grade_text: str
) -> tuple[float | None, float | None, float | None, str | None]:
    grade = read_grade(grade_text)
    missing = [
        name
        for name, bad in (("size", not od), ("weight", not weight), ("steel grade", grade.rule == "missing"))
        if bad
    ]
    if missing:
        return None, None, None, " and ".join(missing) + " missing"
    if grade.yield_psi is None:
        return None, None, None, "steel grade not readable"
    rated = ratings(od, weight, grade.yield_psi)
    if rated is None:
        return None, None, None, "weight does not fit the size"
    return (*rated, None)


def surface_strings(sections: pd.DataFrame) -> list[String]:
    """Strings that come back to the wellhead, largest first. ``sections`` holds one well: od, weight, grade, top, shoe."""
    s = sections[(sections.top_ft <= SURFACE_TOP_FT) & (sections.string_type != "LINER")]
    s = s[(s.od_in > 0) & (s.od_in < DRIVE_PIPE_OD)]
    strings: list[String] = []
    for od, g in sorted(s.groupby("od_in"), key=lambda x: -x[0]):
        x = _weakest(float(od), g)
        if strings and strings[-1].inside - x.od_in < MIN_CLEARANCE_IN:
            _join(strings[-1], x)  # no room for a gap: a crossover, so one string of two sizes
        else:
            strings.append(x)
    return strings


def _weakest(od: float, g: pd.DataFrame) -> String:
    """One string out of its sections. Pressure finds the weakest one."""
    rated = [rate_section(od, w, t) for w, t in zip(g.weight_ppf, g.grade_raw, strict=True)]
    good = [r for r in rated if r[3] is None]
    if not good:
        return String(od, float(g.shoe_ft.max()), None, None, None, rated[0][3], len(g))
    wall = min(good, key=lambda r: r[1])[0]
    return String(od, float(g.shoe_ft.max()), wall, min(r[1] for r in good), min(r[2] for r in good), None, len(g))


def _join(a: String, x: String) -> None:
    a.shoe_ft, a.sections = max(a.shoe_ft, x.shoe_ft), a.sections + x.sections
    if a.burst_psi and x.burst_psi:
        a.burst_psi, a.collapse_psi = min(a.burst_psi, x.burst_psi), min(a.collapse_psi, x.collapse_psi)
    elif x.burst_psi:
        a.wall_in, a.burst_psi, a.collapse_psi, a.problem = x.wall_in, x.burst_psi, x.collapse_psi, None


def annulus_limits(strings: list[String]) -> list[dict]:
    """One row per gap between casing strings, named from the inside out: B, C, D ... (A is inside the innermost one)."""
    rows = []
    for k in range(len(strings) - 1):  # k = outer string, k + 1 = inner string, k - 1 = the next one out
        outer, inner, beyond = strings[k], strings[k + 1], strings[k - 1] if k else None
        problem = next((x.problem for x in (outer, inner, beyond) if x and x.problem), None)
        row = {
            "annulus": "BCDEFG"[len(strings) - 2 - k],
            "outer_od": outer.od_in,
            "inner_od": inner.od_in,
            "next_od": beyond.od_in if beyond else None,
            "limit_psi": None,
            "governed_by": None,
            "problem": problem,
        }
        if problem is None:
            if beyond:
                parts = {
                    "outer casing burst": SHARES["outer"] * outer.burst_psi,
                    "next casing burst": SHARES["next_outer"] * beyond.burst_psi,
                }
            else:
                parts = {"last casing burst": SHARES["last_outer"] * outer.burst_psi}
            parts["inner casing collapse"] = SHARES["inner"] * inner.collapse_psi
            weak_spot = min(parts, key=parts.get)
            row |= {"governed_by": weak_spot, "limit_psi": parts[weak_spot]}
            row["parts"] = {name: round(v) for name, v in parts.items()}
        rows.append(row)
    return rows[::-1]
