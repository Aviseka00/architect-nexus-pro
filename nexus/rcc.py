"""IS 456:2000 limit-state design helpers (N, mm, MPa unless noted)."""
from __future__ import annotations

import math

from .codes import ES, FCK, FY

BARS = (8, 10, 12, 16, 20, 25)


def bar_area(d):
    return math.pi * d * d / 4


def xu_max_ratio(fy=FY):
    return 0.0035 / (0.0055 + 0.87 * fy / ES)   # 0.46 for Fe500


def mu_lim(b, d, fck=FCK, fy=FY):
    k = xu_max_ratio(fy)
    return 0.36 * k * (1 - 0.42 * k) * fck * b * d * d   # N mm


def ast_required(Mu, b, d, fck=FCK, fy=FY):
    """Tension steel for a singly reinforced section (IS 456 G-1.1 b). Mu in N mm."""
    if Mu <= 0:
        return 0.0
    disc = 1 - 4.6 * Mu / (fck * b * d * d)
    if disc < 0:
        return math.inf
    return 0.5 * fck / fy * (1 - math.sqrt(disc)) * b * d


def tau_c(pt, fck=FCK):
    """Design shear strength of concrete, IS 456 Table 19 (closed form). pt in %."""
    pt = min(max(pt, 0.15), 3.0)
    beta = max(1.0, 0.8 * fck / (6.89 * pt))
    return 0.85 * math.sqrt(0.8 * fck) * (math.sqrt(1 + 5 * beta) - 1) / (6 * beta)


def tau_c_max(fck=FCK):
    return {20: 2.8, 25: 3.1, 30: 3.5, 35: 3.7}.get(int(fck), 3.1)


def choose_bars(area, n_min=2, n_max=6, dias=(12, 16, 20, 25)):
    """Fewest/smallest bars giving at least `area` mm2. Returns (n, dia, provided)."""
    best = None
    for dia in dias:
        for n in range(n_min, n_max + 1):
            prov = n * bar_area(dia)
            if prov >= area:
                cand = (prov, n, dia)
                if best is None or prov < best[0] - 1e-6:
                    best = cand
                break
    if best is None:
        dia = dias[-1]
        n = math.ceil(area / bar_area(dia))
        best = (n * bar_area(dia), n, dia)
    return best[1], best[2], best[0]


def slab_spacing(ast_per_m, d, dia_opts=(8, 10, 12), D=None):
    """Bar dia and spacing (mm) for a slab strip, IS 456 26.3.3 limits."""
    smax = min(3 * d, 300)
    for dia in dia_opts:
        s = 1000 * bar_area(dia) / max(ast_per_m, 1e-6)
        s = math.floor(min(s, smax) / 10) * 10
        if s >= 100:
            return dia, int(s), 1000 * bar_area(dia) / s
    dia = dia_opts[-1]
    return dia, 100, 1000 * bar_area(dia) / 100


def deflection_mf(pt, fs):
    """Modification factor for tension steel, IS 456 Fig. 4 (fitted)."""
    pt = max(pt, 0.1)
    mf = 1 / (0.225 + 0.00322 * fs - 0.625 * math.log10(1 / pt))
    return min(max(mf, 0.8), 2.0)


# --- column interaction by strain compatibility (IS 456 cl. 38 / 39) ---------
def _concrete_stress(eps, fck=FCK):
    if eps <= 0:
        return 0.0
    if eps >= 0.002:
        return 0.446 * fck
    r = eps / 0.002
    return 0.446 * fck * (2 * r - r * r)


def _steel_stress(eps, fy=FY):
    s = ES * eps
    lim = 0.87 * fy
    return max(-lim, min(lim, s))


def section_capacity(b, D, bars, xu, fck=FCK, fy=FY, layers=40):
    """Axial force and moment (about centroid) for neutral axis depth xu.

    bars: list of (y_from_top, area). Returns (P [N], M [N mm]).
    """
    if xu <= D:
        e_top = 0.0035
        def strain(y):
            return e_top * (xu - y) / xu
    else:
        e_top = 0.0035 / (1 + 0.75 * (xu - D) / xu)   # IS 456 39.1 (b)
        e_top = max(e_top, 0.002)
        def strain(y):
            return e_top * (xu - y) / xu
    P = M = 0.0
    dy = D / layers
    for i in range(layers):
        y = (i + 0.5) * dy
        f = _concrete_stress(strain(y), fck)
        P += f * b * dy
        M += f * b * dy * (D / 2 - y)
    for y, a in bars:
        e = strain(y)
        fs = _steel_stress(e, fy)
        fc = _concrete_stress(e, fck)
        P += (fs - fc) * a
        M += (fs - fc) * a * (D / 2 - y)
    return P, M


def uniaxial_mu(b, D, bars, Pu, fck=FCK, fy=FY):
    """Moment capacity (N mm) at axial load Pu (N) by bisection on xu."""
    lo, hi = 0.05 * D, 6 * D
    Plo, _ = section_capacity(b, D, bars, lo, fck, fy)
    Phi, _ = section_capacity(b, D, bars, hi, fck, fy)
    if Pu <= Plo:
        return section_capacity(b, D, bars, lo, fck, fy)[1]
    if Pu >= Phi:
        return 0.0
    for _ in range(40):
        mid = (lo + hi) / 2
        P, _ = section_capacity(b, D, bars, mid, fck, fy)
        lo, hi = (mid, hi) if P < Pu else (lo, mid)
    return max(0.0, section_capacity(b, D, bars, (lo + hi) / 2, fck, fy)[1])


def column_bars(b, D, n, dia, cover=40):
    """Bars distributed on the perimeter (n >= 4, even). Returns layout for both axes."""
    a = bar_area(dia)
    edge = cover + 8 + dia / 2
    per_side = max(2, n // 4 + 1)
    pts = set()
    for i in range(per_side):
        t = i / (per_side - 1)
        x = edge + t * (b - 2 * edge)
        y = edge + t * (D - 2 * edge)
        pts |= {(round(x, 3), edge), (round(x, 3), D - edge), (edge, round(y, 3)), (b - edge, round(y, 3))}
    pts = sorted(pts)
    return pts, a


def biaxial_ok(b, D, n, dia, Pu, Mux, Muy, fck=FCK, fy=FY, cover=40):
    """IS 456 39.6 interaction check. Forces in N, N mm. Returns (ratio, details)."""
    pts, a = column_bars(b, D, n, dia, cover)
    Asc = a * len(pts)
    bars_x = [(y, a) for (x, y) in pts]          # bending about x: depth D
    bars_y = [(x, a) for (x, y) in pts]          # bending about y: depth b
    Mux1 = uniaxial_mu(b, D, bars_x, Pu, fck, fy)
    Muy1 = uniaxial_mu(D, b, bars_y, Pu, fck, fy)
    Puz = 0.45 * fck * (b * D - Asc) + 0.75 * fy * Asc
    if Pu >= Puz or Mux1 <= 0 or Muy1 <= 0:
        return math.inf, dict(Asc=Asc, bars=len(pts), Puz=Puz)
    r = Pu / Puz
    an = 1.0 if r <= 0.2 else 2.0 if r >= 0.8 else 1.0 + (r - 0.2) / 0.6
    ratio = (Mux / Mux1) ** an + (Muy / Muy1) ** an
    return ratio, dict(Asc=Asc, bars=len(pts), Puz=Puz, Mux1=Mux1, Muy1=Muy1, alpha_n=an)
