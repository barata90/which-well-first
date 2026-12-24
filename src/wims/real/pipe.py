"""Pressure ratings of casing from its size, weight and steel.

Burst is the API minimum internal yield pressure (Barlow with 87.5% wall); collapse uses the four classic API 5C3
regimes. Wall thickness comes from the API size table where the size and weight are listed, otherwise from the weight.
"""

from __future__ import annotations

import math

# fmt: off
# (outside diameter in, nominal weight lb/ft) -> wall thickness in, API 5CT sizes
API_WALL = {
    (4.5, 9.5): .205, (4.5, 10.5): .224, (4.5, 11.6): .250, (4.5, 13.5): .290, (4.5, 15.1): .337,
    (5.0, 11.5): .220, (5.0, 13.0): .253, (5.0, 15.0): .296, (5.0, 18.0): .362, (5.0, 21.4): .437, (5.0, 23.2): .478,
    (5.5, 14.0): .244, (5.5, 15.5): .275, (5.5, 17.0): .304, (5.5, 20.0): .361, (5.5, 23.0): .415,
    (6.625, 20.0): .288, (6.625, 24.0): .352, (6.625, 28.0): .417, (6.625, 32.0): .475,
    (7.0, 20.0): .272, (7.0, 23.0): .317, (7.0, 26.0): .362, (7.0, 29.0): .408, (7.0, 32.0): .453, (7.0, 35.0): .498,
    (7.0, 38.0): .540,
    (7.625, 24.0): .300, (7.625, 26.4): .328, (7.625, 29.7): .375, (7.625, 33.7): .430, (7.625, 39.0): .500,
    (7.625, 42.8): .562, (7.75, 46.1): .595,
    (8.625, 24.0): .264, (8.625, 28.0): .304, (8.625, 32.0): .352, (8.625, 36.0): .400, (8.625, 40.0): .450,
    (8.625, 44.0): .500, (8.625, 49.0): .557,
    (9.625, 32.3): .312, (9.625, 36.0): .352, (9.625, 40.0): .395, (9.625, 43.5): .435, (9.625, 47.0): .472,
    (9.625, 53.5): .545, (9.875, 62.8): .625,
    (10.75, 32.75): .279, (10.75, 40.5): .350, (10.75, 45.5): .400, (10.75, 51.0): .450, (10.75, 55.5): .495,
    (10.75, 60.7): .545, (10.75, 65.7): .595,
    (11.75, 42.0): .333, (11.75, 47.0): .375, (11.75, 54.0): .435, (11.75, 60.0): .489, (11.75, 65.0): .534,
    (11.875, 71.8): .582,
    (13.375, 48.0): .330, (13.375, 54.5): .380, (13.375, 61.0): .430, (13.375, 68.0): .480, (13.375, 72.0): .514,
    (13.625, 88.2): .625,
    (16.0, 65.0): .375, (16.0, 75.0): .438, (16.0, 84.0): .495, (16.0, 97.0): .575,
    (18.625, 87.5): .435,
    (20.0, 94.0): .438, (20.0, 106.5): .500, (20.0, 133.0): .635,
}
# fmt: on


def wall_thickness(od: float, weight: float) -> float | None:
    """Wall in inches. Plain-end weight is 10.69 (D - t) t; threaded pipe up to 14 in weighs about 1.5% more than that."""
    if not od or not weight or od <= 0 or weight <= 0:
        return None
    listed = API_WALL.get((round(od, 3), round(weight, 2)))
    if listed:
        return listed
    plain = weight * (0.985 if od < 14 else 1.0)
    inside = od * od - 4 * plain / 10.69
    if inside <= 0:
        return None
    wall = (od - math.sqrt(inside)) / 2
    return wall if 0.01 <= wall / od <= 0.16 else None


def burst(od: float, wall: float, yield_psi: float) -> float:
    return 0.875 * 2 * yield_psi * wall / od


def collapse(od: float, wall: float, yield_psi: float) -> float:
    y, slim = yield_psi, od / wall
    a = 2.8762 + 0.10679e-5 * y + 0.21301e-10 * y**2 - 0.53132e-16 * y**3
    b = 0.026233 + 0.50609e-6 * y
    c = -465.93 + 0.030867 * y - 0.10483e-7 * y**2 + 0.36989e-13 * y**3
    r = 3 * (b / a) / (2 + b / a)
    f = 46.95e6 * r**3 / (y * (r - b / a) * (1 - r) ** 2)
    g = f * b / a
    yield_limit = (math.sqrt((a - 2) ** 2 + 8 * (b + c / y)) + (a - 2)) / (2 * (b + c / y))
    plastic_limit = y * (a - f) / (c + y * (b - g))
    transition_limit = (2 + b / a) / (3 * b / a)
    if slim <= yield_limit:
        return 2 * y * (slim - 1) / slim**2
    if slim <= plastic_limit:
        return y * (a / slim - b) - c
    if slim <= transition_limit:
        return y * (f / slim - g)
    return 46.95e6 / (slim * (slim - 1) ** 2)


def ratings(od: float, weight: float, yield_psi: float | None) -> tuple[float, float, float] | None:
    """(wall in, burst psi, collapse psi) or None when an input is missing or impossible."""
    wall = wall_thickness(od, weight)
    if wall is None or not yield_psi:
        return None
    return wall, burst(od, wall, yield_psi), collapse(od, wall, yield_psi)
