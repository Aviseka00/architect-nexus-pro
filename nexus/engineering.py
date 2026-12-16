"""Engineering report: concrete mix design, steel percentages and member utilisation.

Everything here is derived from the structural design (nexus.structure) - no new analysis.
A utilisation of 1.00 means the member uses its full design capacity; above 1.00 fails.
"""
from __future__ import annotations

import math

from . import codes as C


def r(v, n=2):
    return round(float(v), n)


# ---------------------------------------------------------------------------------------------
# Concrete mix design - IS 10262:2019 procedure, IS 456:2000 limits
# ---------------------------------------------------------------------------------------------
_WATER_20MM = 186.0          # kg/m3, 20 mm angular aggregate, 25-50 mm slump (IS 10262 Table 4)
_CA_FRACTION_ZONE2 = 0.62    # volume of coarse aggregate per unit total aggregate at w/c 0.50 (Table 5, zone II)
_SG = dict(cement=3.15, fa=2.65, ca=2.74)
_EXPOSURE = {  # IS 456 Table 5: (min cement kg/m3, max w/c, min grade)
    "mild": (300, 0.55, 20), "moderate": (300, 0.50, 25), "severe": (320, 0.45, 30)}


def mix_design(fck: float, exposure: str = "moderate", slump_mm: int = 75, std_dev: float = 4.0) -> dict:
    target = fck + 1.65 * std_dev                                    # IS 10262 cl. 4.2
    min_cem, max_wc, min_grade = _EXPOSURE[exposure]
    design_fck = fck
    fck = max(fck, min_grade)                                          # durability may govern the grade
    wc = min(max_wc, 0.45 if fck <= 25 else 0.42)                     # OPC 53, from IS 10262 Fig. 1 trend
    water = _WATER_20MM * (1 + 0.03 * max(0, (slump_mm - 50) / 25))  # +3 % per 25 mm slump above 50
    cement = max(water / wc, min_cem)
    if cement > 450:                                                  # IS 456 cl. 8.2.4.2
        cement = 450.0
        water = cement * wc
    ca_frac = _CA_FRACTION_ZONE2 + 0.01 * (0.50 - wc) / 0.05          # +0.01 per 0.05 lower w/c
    air = 0.01
    v_agg = 1 - air - cement / (_SG["cement"] * 1000) - water / 1000
    ca = v_agg * ca_frac * _SG["ca"] * 1000
    fa = v_agg * (1 - ca_frac) * _SG["fa"] * 1000
    ratio = (1, fa / cement, ca / cement)
    return dict(
        grade=f"M{int(fck)}", design_grade=f"M{int(design_fck)}",
        grade_note=(f"Structure is designed for M{int(design_fck)} strength; {exposure} exposure needs at least M{int(min_grade)} "
                    f"(IS 456 Table 5), so M{int(fck)} concrete is specified - this is conservative for strength.")
                   if fck > design_fck else "", method="IS 10262:2019 design mix (trial mix to be confirmed in a lab)",
        exposure=exposure, target_mean_MPa=r(target, 1), std_dev_MPa=std_dev, slump_mm=slump_mm,
        max_aggregate_mm=20, cement_type="OPC 53 (IS 269) or PPC (IS 1489)", fine_aggregate="Zone II river or M-sand",
        w_c=r(wc, 2), per_m3=dict(cement_kg=round(cement), water_kg=round(water), fine_aggregate_kg=round(fa),
                                  coarse_aggregate_kg=round(ca)),
        ratio_by_weight=f"1 : {ratio[1]:.2f} : {ratio[2]:.2f}", ratio_values=[1, r(ratio[1]), r(ratio[2])],
        cement_bags_per_m3=r(cement / 50, 1),
        checks=[dict(item="Minimum cement content (IS 456 Table 5)", value=f"{round(cement)} kg/m³", limit=f"≥ {min_cem}",
                     ok=cement >= min_cem),
                dict(item="Maximum cement content (IS 456 cl. 8.2.4.2)", value=f"{round(cement)} kg/m³", limit="≤ 450",
                     ok=cement <= 450),
                dict(item="Maximum w/c ratio (IS 456 Table 5)", value=f"{wc:.2f}", limit=f"≤ {max_wc:.2f}", ok=wc <= max_wc),
                dict(item="Target mean strength f'ck = fck + 1.65 s", value=f"{target:.1f} MPa", limit=f"s = {std_dev} MPa", ok=True)],
        site_batching=dict(per_bag_cement=dict(sand_kg=round(50 * ratio[1]), aggregate_kg=round(50 * ratio[2]),
                                               water_litres=round(50 * wc, 1)),
                           note="Weigh-batch where possible. If sand is damp, reduce added water by its free moisture."),
        nominal_references=[
            dict(grade="M20", ratio="1 : 1.5 : 3", use="IS 456 Table 9 nominal mix (only where design mix is not possible)"),
            dict(grade="M15", ratio="1 : 2 : 4", use="Nominal mix - non-structural"),
            dict(grade="PCC", ratio="1 : 4 : 8", use="Lean concrete below footings and floors")],
        curing="Keep moist at least 7 days (10 days with PPC or in hot weather); strike beam soffits at 14 days, slabs at 7-14 days "
               "per IS 456 cl. 11.3.",
        testing="Cube tests per IS 516: 3 cubes per 1-5 m³ pour (IS 456 cl. 15.2.2); 28-day acceptance per IS 456 Table 11.")


# ---------------------------------------------------------------------------------------------
# Member checks
# ---------------------------------------------------------------------------------------------
def _util(a, b):
    return a / b if b > 0 else (0.0 if a <= 0 else 9.99)


def _status(u, warn=0.9):
    return "fail" if u > 1.0 + 1e-6 else ("tight" if u > warn else "ok")


def beam_checks(beams, fck, fy):
    out = []
    pmin = max(0.24 * math.sqrt(fck) / fy, 0.85 / fy) * 100
    for b in beams:
        bd = b["b_mm"] * b["d_mm"]
        cap = b["capacity_kNm"]
        ends = b.get("Mu_hog_ends_kNm") or [b["Mu_hog_kNm"]] * 2
        u_flex = max(_util(b["Mu_sag_kNm"], cap["sag"]), _util(ends[0], cap["hog_left"]), _util(ends[1], cap["hog_right"]))
        tcmax = 0.62 * math.sqrt(fck)        # IS 456 Table 20 closed form (3.1 MPa for M25)
        u_shear = _util(b["tau_v"], tcmax)
        dfl = b["deflection"]
        u_def = _util(dfl["l_over_d"], dfl["allowed"])
        sp = b["steel_prov_mm2"]
        pt_bot = 100 * sp["bottom"] / bd
        pt_top = 100 * max(sp["top_left"], sp["top_right"]) / bd
        steel_ok = min(pt_bot, pt_top) >= pmin - 1e-6 and max(pt_bot, pt_top) <= 2.5
        u = max(u_flex, u_shear, u_def)
        gov = max((("Bending", u_flex), ("Shear", u_shear), ("Deflection", u_def)), key=lambda t: t[1])[0]
        out.append(dict(id=b["id"], type=b.get("type", ""), level=b["level"], size=f"{b['b_mm']}×{b['D_mm']}",
                        span_m=b["span_m"], pt_bottom=r(pt_bot), pt_top=r(pt_top), pt_min=r(pmin), pt_max=2.5,
                        util_bending=r(u_flex), util_shear=r(u_shear), util_deflection=r(u_def), utilisation=r(u),
                        governs=gov, steel_ok=steel_ok, status="fail" if (u > 1 + 1e-6 or not steel_ok or b.get("note")) else _status(u),
                        note=b.get("note", "")))
    return out


def column_checks(columns):
    out = []
    for c in columns:
        for s in c["storeys"]:
            u = s["interaction_ratio"]
            p = s["steel_percent"]
            steel_ok = 0.8 - 1e-6 <= p <= 4.0
            out.append(dict(id=c["id"], type=c.get("type", ""), storey=s["name"], size=f"{c['b_mm']}×{c['h_mm']}", bars=s["bars"],
                            Pu_kN=s["Pu_kN"], Mux_kNm=s["Mux_kNm"], Muy_kNm=s["Muy_kNm"], pt=r(p), pt_min=0.8, pt_max=4.0,
                            slenderness=s["slenderness"], short=s["slenderness"] <= 12, utilisation=r(u),
                            governs="Axial + biaxial bending (IS 456 39.6)", steel_ok=steel_ok,
                            status="fail" if (u > 1 + 1e-6 or not steel_ok) else _status(u)))
    return out


def footing_checks(footings):
    out = []
    for f in footings:
        dia, sp = f["bar"]
        ast_m = math.pi * dia * dia / 4 * 1000 / sp
        pt = 100 * ast_m / (1000 * f["d_mm"])
        pt_min = 0.12 * f["depth_mm"] / f["d_mm"]          # 0.12 % of gross section, expressed on d
        u_g = _util(f["bearing_pressure_kPa"], f["sbc_kPa"])
        u_e = _util(f["seismic_pressure_kPa"], 1.25 * f["sbc_kPa"])
        u = max(u_g, u_e)
        out.append(dict(id=f["id"], type=f.get("type", ""), size=f"{f['size_m']}×{f['size_m']} m × {f['depth_mm']} mm",
                        bars=f["bars"], pressure_kPa=f["bearing_pressure_kPa"], seismic_kPa=f["seismic_pressure_kPa"],
                        sbc_kPa=f["sbc_kPa"], util_bearing=r(u_g), util_seismic=r(u_e), pt=r(pt), pt_min=r(pt_min, 2),
                        utilisation=r(u), governs="Soil bearing" if u_g >= u_e else "Soil bearing (seismic, +25 %)",
                        steel_ok=pt >= pt_min - 1e-6, status="fail" if (u > 1 + 1e-6 or pt < pt_min - 1e-6) else _status(u)))
    return out


def slab_checks(panels, slab_t_mm):
    out = []
    for p in panels:
        dx, sx = p["bars"]["short"]
        ast = math.pi * dx * dx / 4 * 1000 / sx
        pt = 100 * ast / (1000 * p["d_mm"])
        pt_min = 0.12 * slab_t_mm / p["d_mm"]
        u = _util(p["deflection"]["l_over_d"], p["deflection"]["allowed"])
        out.append(dict(id=f"L{p['level']} {p['cell']}", level=p["level"], span=f"{p['lx']}×{p['ly']}", type=p["type"],
                        bars=p["short_bottom"], pt=r(pt), pt_min=r(pt_min), utilisation=r(u), governs="Deflection (span/d)",
                        steel_ok=pt >= pt_min - 1e-6,
                        status="fail" if (u > 1 + 1e-6 or pt < pt_min - 1e-6) else _status(u)))
    return out


def report(struct: dict, brief=None) -> dict:
    fck, fy = C.FCK, C.FY
    exposure = "moderate"
    if brief is not None and getattr(brief, "city", "") in {"Mumbai", "Chennai", "Kochi", "Visakhapatnam", "Goa", "Mangalore", "Puri"}:
        exposure = "severe"
    groups = dict(beams=beam_checks(struct["beams"], fck, fy), columns=column_checks(struct["columns"]),
                  footings=footing_checks(struct["footings"]),
                  slabs=slab_checks(struct["slabs"]["panels"], struct["slabs"]["thickness_mm"]))
    summary = {}
    for k, rows in groups.items():
        if not rows:
            continue
        worst = max(rows, key=lambda x: x["utilisation"])
        summary[k] = dict(count=len(rows), fail=sum(x["status"] == "fail" for x in rows), tight=sum(x["status"] == "tight" for x in rows),
                          max_utilisation=worst["utilisation"], governing=worst["id"] + (f" ({worst['storey']})" if "storey" in worst else ""),
                          governs=worst["governs"])
    global_checks = [
        dict(item="Storey drift (IS 1893 cl. 7.11.1)", value=f"{struct['drift']['max_ratio']:.4f}", limit="≤ 0.004",
             utilisation=r(struct["drift"]["max_ratio"] / 0.004), ok=struct["drift"]["ok"]),
        dict(item="Strong column - weak beam (IS 13920 cl. 7.2.1)",
             value=f"{struct['strong_column']['min_ratio']}" if struct["strong_column"]["rows"] else "n/a (no intermediate floors)",
             limit="≥ 1.4", utilisation=r(1.4 / struct["strong_column"]["min_ratio"]) if struct["strong_column"]["rows"] else None,
             ok=struct["strong_column"]["ok"]),
        dict(item="Torsional regularity (IS 1893 Table 5)", value="irregular" if struct["drift"]["torsion_irregular"] else "regular",
             limit="max/avg drift ≤ 1.5", utilisation=None, ok=not struct["drift"]["torsion_irregular"]),
        dict(item="Stair riser/tread (NBC 2016)", value=f"{struct['stair']['riser_mm']} / {struct['stair']['tread_mm']} mm",
             limit="≤ 190 / ≥ 250", utilisation=None, ok=struct["stair"]["nbc_ok"]),
    ]
    if struct["seismic"]["zone"] == "II":          # IS 13920 ductile detailing is advisory, not mandatory, in zone II
        g = global_checks[1]
        g["advisory"] = True
        g["item"] += " - advisory in zone II"
    n_fail = sum(s["fail"] for s in summary.values()) + sum(not g["ok"] and not g.get("advisory") for g in global_checks)
    n_adv = sum(not g["ok"] and g.get("advisory", False) for g in global_checks)
    conc = (sum(b["concrete_m3"] for b in struct["beams"]) + sum(c["concrete_m3"] for c in struct["columns"])
            + sum(f["concrete_m3"] for f in struct["footings"]))
    slab_area = sum(p["lx"] * p["ly"] for p in struct["slabs"]["panels"])
    conc += slab_area * struct["slabs"]["thickness_mm"] / 1000
    steel = struct["bbs"]["total_kg"]
    return dict(
        verdict=("All members pass" + (f" ({n_adv} advisory item to review)" if n_adv else "")) if n_fail == 0
        else f"{n_fail} check(s) need attention",
        ok=n_fail == 0, summary=summary, global_checks=global_checks, **groups,
        mix=mix_design(fck, exposure),
        intensity=dict(concrete_m3=r(conc, 1), steel_kg=round(steel), steel_kg_per_m3=round(steel / conc) if conc else 0,
                       basis="Concrete in footings, columns, beams and slabs; steel from the bar bending schedule"),
        legend="Utilisation = demand ÷ capacity. ≤ 0.90 ok · 0.90-1.00 tight · > 1.00 fails. Steel % = Ast ÷ (b·d) × 100 "
               "(columns: Asc ÷ gross area).",
        limits=[dict(member="Beams", min="0.24√fck/fy ≈ 0.24 % (IS 13920 cl. 6.2.1)", max="2.5 % (IS 13920 cl. 6.2.2)"),
                dict(member="Columns", min="0.8 % (IS 456 cl. 26.5.3.1)", max="4 % practical (6 % absolute)"),
                dict(member="Slabs / footings", min="0.12 % of gross section, Fe500 (IS 456 cl. 26.5.2.1)", max="-")])
