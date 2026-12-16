"""Exports: DXF drawings, IFC4 BIM model, PDF design report, ZIP bundle."""
from __future__ import annotations

import csv
import io
import json
import math
import tempfile
import zipfile
from datetime import date

from .drawing import LAYER_STYLE, Sheet, all_sheets, to_svg
from .layout import transform_for

_PDF_SAFE = str.maketrans({"→": "to", "Σ": "Sum ", "√": "sqrt", "−": "-", "τ": "tau", "•": "-", "φ": "Ø", "₹": "Rs ", "—": "-", "–": "-", "’": "'", "“": '"', "”": '"', "≤": "<=", "≥": ">="})


def pdf_safe(s) -> str:
    return str(s).translate(_PDF_SAFE).encode("latin-1", "replace").decode("latin-1")


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


# --- DXF ----------------------------------------------------------------------
def to_dxf(project: dict, brief) -> bytes:
    import ezdxf
    from ezdxf.enums import TextEntityAlignment

    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4  # mm
    msp = doc.modelspace()
    for name, (stroke, _, fill) in LAYER_STYLE.items():
        if name not in doc.layers:
            lay = doc.layers.add(name)
            if stroke:
                lay.rgb = _hex(stroke)
    sheets = all_sheets(brief, project["scheme"], project["structure"], transform_for(brief))
    sheets += [sh for _, _, sh in detail_sheets(project)]
    ox = 0.0
    for sh in sheets:
        x0, y0, x1, y1 = sh.bounds()
        dx = ox - x0 + 2.0

        def P(p):
            return ((p[0] + dx) * 1000, (p[1] - y0) * 1000)

        for kind, layer, g in sh.items:
            attrs = {"layer": layer}
            if g.get("dash"):
                attrs["linetype"] = "DASHED"
            if kind == "line":
                msp.add_line(P(g["a"]), P(g["b"]), dxfattribs=attrs)
            elif kind == "poly":
                pts = [P(p) for p in g["pts"]]
                if g.get("fill") and layer in ("WALL", "COLUMN"):
                    h = msp.add_hatch(color=7 if layer == "COLUMN" else 8, dxfattribs={"layer": layer})
                    h.paths.add_polyline_path(pts, is_closed=True)
                msp.add_lwpolyline(pts, close=g.get("closed", True), dxfattribs=attrs)
            elif kind == "circle":
                msp.add_circle(P(g["c"]), g["r"] * 1000, dxfattribs=attrs)
            elif kind == "arc":
                msp.add_arc(P(g["c"]), g["r"] * 1000, g["a0"], g["a1"], dxfattribs=attrs)
            elif kind == "text":
                t = msp.add_text(pdf_safe(g["s"]), height=g["size"] * 1000 * 0.8,
                                 dxfattribs={"layer": layer, "rotation": g["rot"]})
                align = {"middle": TextEntityAlignment.MIDDLE_CENTER, "start": TextEntityAlignment.MIDDLE_LEFT,
                         "end": TextEntityAlignment.MIDDLE_RIGHT}[g["anchor"]]
                t.set_placement(P(g["p"]), align=align)
        title = msp.add_text(pdf_safe(sh.title), height=450, dxfattribs={"layer": "TITLE"})
        title.set_placement(((ox + 2.0) * 1000, (y1 - y0 + 1.5) * 1000))
        sub = msp.add_text(pdf_safe(sh.subtitle), height=250, dxfattribs={"layer": "TITLE"})
        sub.set_placement(((ox + 2.0) * 1000, (y1 - y0 + 0.9) * 1000))
        ox += (x1 - x0) + 6.0
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


# --- IFC ----------------------------------------------------------------------
def to_ifc(project: dict, brief) -> bytes:
    import numpy as np
    import ifcopenshell
    import ifcopenshell.api.aggregate
    import ifcopenshell.api.context
    import ifcopenshell.api.geometry
    import ifcopenshell.api.root
    import ifcopenshell.api.sequence
    import ifcopenshell.api.spatial
    import ifcopenshell.api.unit
    api = ifcopenshell.api

    f = ifcopenshell.file(schema="IFC4")
    proj = api.root.create_entity(f, ifc_class="IfcProject", name="NEXUS Pro house")
    api.unit.assign_unit(f)
    model = api.context.add_context(f, context_type="Model")
    body = api.context.add_context(f, context_type="Model", context_identifier="Body", target_view="MODEL_VIEW", parent=model)
    site = api.root.create_entity(f, ifc_class="IfcSite", name=f"Plot {brief.plot_width}x{brief.plot_depth} {brief.unit}")
    bldg = api.root.create_entity(f, ifc_class="IfcBuilding", name="House")
    api.aggregate.assign_object(f, products=[site], relating_object=proj)
    api.aggregate.assign_object(f, products=[bldg], relating_object=site)
    H = brief.floor_height_m
    storeys = {}
    names = {-1: "Foundation", 0: "Ground floor", 1: "First floor", 2: "Second floor", 3: "Roof"}
    for k in range(-1, brief.floors + 1):
        st = api.root.create_entity(f, ifc_class="IfcBuildingStorey", name=names.get(k, f"Level {k}"))
        api.aggregate.assign_object(f, products=[st], relating_object=bldg)
        m = np.eye(4)
        m[2, 3] = -1.5 if k < 0 else 0.45 + k * H
        api.geometry.edit_object_placement(f, product=st, matrix=m)
        storeys[k] = st
    cls = {"wall": ("IfcWall", None), "parapet": ("IfcWall", "PARAPET"), "slab": ("IfcSlab", "FLOOR"),
           "plinth": ("IfcSlab", "BASESLAB"), "column": ("IfcColumn", "COLUMN"), "beam": ("IfcBeam", "BEAM"),
           "footing": ("IfcFooting", "PAD_FOOTING"), "door": ("IfcDoor", "DOOR"), "glass": ("IfcWindow", "WINDOW")}
    count = 0
    by_phase = {}
    for e in project["model"]["elements"]:
        if e["kind"] == "floor":
            ifc_class, ptype = "IfcSpace", "INTERNAL"
        elif e["kind"] in cls:
            ifc_class, ptype = cls[e["kind"]]
        else:
            continue
        name = e.get("room") or e.get("id") or e["kind"]
        el = api.root.create_entity(f, ifc_class=ifc_class, predefined_type=ptype, name=name)
        h = e["h"] if e["kind"] != "floor" else H - project["structure"]["slabs"]["thickness_mm"] / 1000
        rep = api.geometry.add_wall_representation(f, context=body, length=max(e["w"], 0.01), height=max(h, 0.01),
                                                   thickness=max(e["d"], 0.01))
        api.geometry.assign_representation(f, product=el, representation=rep)
        m = np.eye(4)
        m[0, 3], m[1, 3], m[2, 3] = e["x"], e["y"], e["z"] + (0.02 if e["kind"] == "floor" else 0)
        api.geometry.edit_object_placement(f, product=el, matrix=m)
        lvl = e.get("level", 0)
        if e["kind"] in ("footing",):
            lvl = -1
        if e["kind"] in ("slab", "beam") and lvl > 0:
            lvl = min(lvl, brief.floors)
        if ifc_class == "IfcSpace":
            api.aggregate.assign_object(f, products=[el], relating_object=storeys[lvl])
        else:
            api.spatial.assign_container(f, products=[el], relating_structure=storeys[max(-1, min(lvl, brief.floors))])
        by_phase.setdefault(e.get("phase"), []).append(el)
        count += 1
    # 4D: work schedule with tasks linked to the elements they build (opens in BlenderBIM/Bonsai, Navisworks, Synchro)
    sc = project.get("schedule")
    if sc:
        plan = api.sequence.add_work_plan(f, name="Construction plan")
        ws = api.sequence.add_work_schedule(f, name="NEXUS construction programme", work_plan=plan)
        made = {}
        for t in sc["tasks"]:
            task = api.sequence.add_task(f, work_schedule=ws, name=t["name"], identification=t["id"],
                                         predefined_type="CONSTRUCTION")
            tt = api.sequence.add_task_time(f, task=task)
            api.sequence.edit_task_time(f, task_time=tt, attributes={
                "ScheduleStart": t["start_date"] + "T08:00:00", "ScheduleFinish": t["end_date"] + "T17:00:00",
                "ScheduleDuration": f"P{t['days']}D", "IsCritical": bool(t["critical"])})
            made[t["id"]] = task
            for el in by_phase.get(t["id"], []):
                api.sequence.assign_product(f, relating_product=el, related_object=task)
        for t in sc["tasks"]:
            for a_ in t["after"]:
                api.sequence.assign_sequence(f, relating_process=made[a_], related_process=made[t["id"]])
    with tempfile.NamedTemporaryFile(suffix=".ifc") as tmp:
        f.write(tmp.name)
        return open(tmp.name, "rb").read()


# --- PDF report -----------------------------------------------------------------
def to_pdf(project: dict, brief) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (Flowable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    scheme, st, cost, mep = project["scheme"], project["structure"], project["cost"], project["mep"]
    page = landscape(A3)
    buf = io.BytesIO()
    styles = getSampleStyleSheet()
    H1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=20, spaceAfter=8)
    H2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=14, spaceBefore=10, spaceAfter=6)
    BODY = ParagraphStyle("B", parent=styles["BodyText"], fontSize=9.5, leading=13)
    SMALL = ParagraphStyle("S", parent=BODY, fontSize=8, leading=10, textColor=colors.HexColor("#4b5563"))

    class SheetFlow(Flowable):
        def __init__(self, sheet: Sheet, w, h):
            super().__init__()
            self.sheet, self.w, self.h = sheet, w, h

        def wrap(self, aw, ah):
            return self.w, self.h

        def draw(self):
            c = self.canv
            x0, y0, x1, y1 = self.sheet.bounds()
            pad = min(1.0, 0.05 * max(x1 - x0, y1 - y0))
            sx = (self.w) / (x1 - x0 + 2 * pad)
            sy = (self.h - 18 * mm) / (y1 - y0 + 2 * pad)
            s = min(sx, sy)
            den = round(1000 / (s / mm))
            if not getattr(self.sheet, "chart", False):      # drawings snap to a standard scale; charts fill the page
                den = next((d for d in (10, 15, 20, 25, 30, 40, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500) if d >= den), den)
                s = 1000 / den * mm

            def P(p):
                return ((p[0] - x0 + pad) * s, (p[1] - y0 + pad) * s)
            c.setFont("Helvetica-Bold", 16)
            c.drawString(0, self.h - 8 * mm, pdf_safe(self.sheet.title))
            c.setFont("Helvetica", 9)
            c.setFillColor(colors.HexColor("#4b5563"))
            c.drawString(0, self.h - 13 * mm, pdf_safe(self.sheet.subtitle + ("" if getattr(self.sheet, "chart", False) else f"  ·  Scale 1:{den} on A3")))
            for kind, layer, g in self.sheet.items:
                stroke, sw, _ = LAYER_STYLE.get(layer, ("#000000", 0.18, None))
                c.setLineWidth(max(0.3, sw * 1.6))
                c.setStrokeColor(colors.HexColor(stroke) if stroke else colors.white)
                if g.get("dash"):
                    c.setDash([max(1, d * s) for d in g["dash"]])
                else:
                    c.setDash([])
                if kind == "line":
                    (ax, ay), (bx, by) = P(g["a"]), P(g["b"])
                    c.line(ax, ay, bx, by)
                elif kind == "poly":
                    path = c.beginPath()
                    pts = [P(p) for p in g["pts"]]
                    path.moveTo(*pts[0])
                    for p in pts[1:]:
                        path.lineTo(*p)
                    if g.get("closed", True):
                        path.close()
                    fill = g.get("fill")
                    if fill:
                        c.setFillColor(colors.HexColor(fill))
                    c.drawPath(path, stroke=1 if stroke else 0, fill=1 if fill else 0)
                elif kind == "circle":
                    cx, cy = P(g["c"])
                    c.setFillColor(colors.HexColor(g.get("fill") or "#ffffff"))
                    c.circle(cx, cy, g["r"] * s, stroke=1, fill=1)
                elif kind == "arc":
                    cx, cy = P(g["c"])
                    r = g["r"] * s
                    c.setDash([2, 2])
                    c.arc(cx - r, cy - r, cx + r, cy + r, g["a0"], g["a1"] - g["a0"])
                elif kind == "text":
                    x, y = P(g["p"])
                    fs = max(4, g["size"] * s * 0.95)
                    col = LAYER_STYLE.get(layer, ("#111827",))[0] or "#111827"
                    c.setFillColor(colors.HexColor(col))
                    c.setFont("Helvetica-Bold" if g["bold"] else "Helvetica", fs)
                    c.saveState()
                    c.translate(x, y - fs * 0.35)
                    if g["rot"]:
                        c.rotate(g["rot"])
                    txt = pdf_safe(g["s"])
                    {"middle": c.drawCentredString, "start": c.drawString, "end": c.drawRightString}[g["anchor"]](0, 0, txt)
                    c.restoreState()
            c.setDash([])

    def table(rows, widths=None, header=True, font=8):
        data = [[Paragraph(pdf_safe(x), SMALL if i else ParagraphStyle("th", parent=SMALL, textColor=colors.white,
                                                                        fontName="Helvetica-Bold")) if isinstance(x, str) else x
                 for x in row] for i, row in enumerate(rows)]
        t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f766e")),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f1f5f9")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("FONTSIZE", (0, 0), (-1, -1), font),
        ]))
        return t

    def P_(t, s=BODY):
        return Paragraph(pdf_safe(t), s)

    def inr(v):
        s = f"{int(round(v)):,}"
        return "Rs " + s

    story = []
    a = scheme["areas"]
    story += [P_("NEXUS Pro — House design package", H1),
              P_(f"Generated {date.today().isoformat()} · Scheme {scheme['id']} · {brief.floors} storey(s), "
                 f"{brief.bedrooms} bedrooms, {brief.facing}-facing plot in {brief.city} (seismic zone {st['seismic']['zone']})", BODY),
              Spacer(1, 6),
              P_("<b>Important:</b> " + project["disclaimer"], BODY), Spacer(1, 8)]
    story.append(table([
        ["Item", "Value", "Item", "Value"],
        ["Plot", f"{brief.plot_width} x {brief.plot_depth} {brief.unit} ({a['plot_m2']} m²)", "Built-up area", f"{a['builtup_m2']} m² ({a['builtup_ft2']} ft²)"],
        ["Ground coverage", f"{a['coverage'] * 100:.0f}% (limit {brief.max_coverage * 100:.0f}%)", "FAR", f"{a['far']} (limit {brief.max_far})"],
        ["Setbacks (m)", ", ".join(f"{k} {v}" for k, v in scheme["plot"]["setbacks"].items()), "Vastu score", f"{scheme['scores']['vastu']}/100"],
        ["NBC room checks", f"{scheme['scores']['compliance']}% pass", "Estimated cost", f"{inr(cost['total'])} ({inr(cost['per_ft2'])}/ft², {cost['quality']})"],
        ["Structure", f"RCC frame {st['materials']['concrete']}/{st['materials']['steel']}, slab {st['slabs']['thickness_mm']} mm", "Steel / cement",
         f"{cost['material_summary']['steel_tonnes']} t / {cost['material_summary']['cement_bags']} bags"],
    ], widths=[45 * mm, 120 * mm, 45 * mm, 120 * mm]))
    if scheme["issues"]:
        story += [P_("Design notes and items to resolve", H2)] + [P_("• " + i, BODY) for i in scheme["issues"]]
    story.append(PageBreak())
    sheets = all_sheets(brief, scheme, st, transform_for(brief))
    fw, fh = page[0] - 30 * mm - 14, page[1] - 28 * mm - 14
    for sh in sheets:
        story += [SheetFlow(sh, fw, fh), PageBreak()]
    story.append(P_("Room schedule and NBC 2016 checks", H2))
    rows = [["Level", "Room", "Size (m)", "Area m²", "Area ft²", "Vastu zone", "NBC min area / width", "Daylight", "OK"]]
    nbc = {(c["level"], c["room"]): c for c in scheme["nbc"]}
    for r in scheme["rooms"]:
        c = nbc.get((r["level"], r["name"]))
        rows.append([str(r["level"]), r["name"], f"{r['w']:.2f} x {r['d']:.2f}", f"{r['area_m2']}", f"{r['area_ft2']}", r["zone"],
                     f"{c['min_area_m2']} / {c['min_width_m']}" if c else "-", ("yes" if c["daylight"] else "NO") if c else "-",
                     ("yes" if c["ok"] else "NO") if c else "-"])
    story.append(table(rows))
    story.append(P_("Vastu review", H2))
    story.append(table([["Element", "Level", "Zone", "Score", "Verdict"]] +
                       [[v["room"], str(v["level"]), v["zone"], str(v["score"]), v["verdict"]] for v in scheme["vastu"]]))
    story.append(PageBreak())
    story.append(P_("Structural design basis", H2))
    sz = st["seismic"]
    story.append(table([
        ["Parameter", "Value"],
        ["Codes", "IS 456:2000, IS 875 (Parts 1, 2, 5), IS 1893 (Part 1):2016, IS 13920:2016, NBC 2016"],
        ["Materials", f"Concrete {st['materials']['concrete']}, steel {st['materials']['steel']}, covers (mm): " +
         ", ".join(f"{k} {v}" for k, v in st["materials"]["cover_mm"].items())],
        ["Loads", f"Slab {st['loads']['slab_thickness_mm']} mm; dead (kPa) {st['loads']['dead_kPa']}; live (kPa) {st['loads']['live_kPa']}; "
                  f"external wall {st['loads']['external_wall_kN_per_m']} kN/m; parapet {st['loads']['parapet_kN_per_m']} kN/m"],
        ["Seismic", f"Zone {sz['zone']} (Z = {sz['Z']}), I = {sz['I']}, R = {sz['R']}, soil {sz['soil']}; W = {sz['seismic_weight_kN']} kN; "
                    f"Ah = {sz['u']['Ah']} / {sz['v']['Ah']}; VB = {sz['u']['VB_kN']} / {sz['v']['VB_kN']} kN (two directions)"],
        ["System", sz["system"]],
        ["Analysis", f"{st['analysis']['method']}; {st['analysis']['nodes']} nodes, {st['analysis']['members']} members, "
                     f"{st['analysis']['combinations']} load combinations"],
        ["Combinations", "1.5(DL+LL); 1.2(DL+LL±EL); 1.5(DL±EL); 0.9DL±1.5EL - each with ±5% accidental eccentricity and "
                         "100% + 30% orthogonal effects (IS 1893 cl. 6.3.4, 7.8.2)"],
        ["Grid spans (m)", f"{st['grid']['spans_u']} x {st['grid']['spans_v']}"],
        ["Development length", st["materials"]["development_length"]],
    ], widths=[45 * mm, 330 * mm]))
    story += [P_("Notes", H2)] + [P_("• " + n, BODY) for n in st["notes"]]
    cl = st["calc"]
    story += [PageBreak(), P_("Load calculations", H1), P_("1. Slab loads (IS 875 Parts 1 and 2)", H2)]
    for sl in cl["slabs"]:
        rows = [["Item", "Calculation", "kN/m²"]] + [[i["item"], i["formula"], f"{i['value']:.2f}"] for i in sl["items"]]
        rows += [["Total dead load", "", f"{sl['dead_kPa']:.2f}"], ["Imposed load", sl["live_basis"], f"{sl['live_kPa']:.2f}"],
                 ["Factored load wu", sl["factored_formula"], f"{sl['factored_kPa']:.2f}"]]
        story += [P_(sl["name"], BODY), table(rows, widths=[60 * mm, 200 * mm, 30 * mm]), Spacer(1, 4)]
    sz2 = cl["seismic"]
    story.append(P_("2. Seismic weight and base shear (IS 1893 Part 1: 2016)", H2))
    for w_ in sz2["weights"]:
        rows = [["Component", "Calculation", "kN"]] + [[p_["item"], p_["formula"], f"{p_['value']:.1f}"] for p_ in w_["parts"]]
        rows.append([f"Seismic weight W{w_['level']}", "", f"{w_['total']:.1f}"])
        story += [P_(f"Level {w_['level']}", BODY), table(rows, widths=[70 * mm, 190 * mm, 30 * mm]), Spacer(1, 4)]
    for dname, d_ in (("X (along grid numbers)", sz2["u"]), ("Y (along grid letters)", sz2["v"])):
        story.append(P_(f"Direction {dname}: {d_['T_formula']}; Sa/g = {d_['Sa_g']} ({d_['Sa_basis']}); {d_['Ah_formula']}; "
                        f"{d_['VB_formula']}; {d_['distribution']}; storey forces {d_['storey_forces_kN']} kN; "
                        f"accidental eccentricity ±{d_['eccentricity_m']} m.", BODY))
    story.append(P_("3. Beam loads (equivalent UDL, kN/m)", H2))
    rows = [["Beam", "Load source", "Calculation", "Dead", "Live"]]
    for bl in cl["beams"]:
        for i, c_ in enumerate(bl["components"]):
            rows.append([bl["id"] if i == 0 else "", c_["source"], c_["formula"], f"{c_['dead']:.2f}", f"{c_['live']:.2f}"])
        rows.append(["", "Total (factored 1.5(D+L) = " + f"{bl['factored']:.2f})", "", f"{bl['dead']:.2f}", f"{bl['live']:.2f}"])
    story.append(table(rows, widths=[32 * mm, 80 * mm, 160 * mm, 20 * mm, 20 * mm], font=7))
    story.append(P_("4. Column load take-down from the 3D analysis (kN)", H2))
    rows = [["Column", "Segment", "Dead", "Live", "1.5(D+L)"]]
    for t_ in cl["takedown"]:
        for i, s_ in enumerate(t_["storeys"]):
            rows.append([t_["column"] if i == 0 else "", s_["name"], f"{s_['P_dead']:.1f}", f"{s_['P_live']:.1f}", f"{s_['Pu_gravity']:.1f}"])
    story.append(table(rows, widths=[25 * mm, 50 * mm, 30 * mm, 30 * mm, 30 * mm]))
    story.append(P_("5. Storey drift (IS 1893 cl. 7.11.1)", H2))
    dr = st["drift"]
    story.append(table([["Direction", "Storey", "Drift mm", "Height m", "Ratio", "Limit", "Max/avg", "OK"]] +
                       [[r_["direction"], str(r_["storey"]), str(r_["drift_mm"]), str(r_["height_m"]), f"{r_['ratio']:.5f}", "0.004",
                         str(r_["max_over_avg"]), "yes" if r_["ok"] else "NO"] for r_ in dr["rows"]]))
    sc = st["strong_column"]
    story.append(P_(f"6. Strong column - weak beam ({sc['basis']}): minimum ratio {sc['min_ratio']}", H2))
    if sc["rows"]:
        story.append(table([["Joint", "Direction", "ΣMc kNm", "ΣMb kNm", "Ratio", "OK"]] +
                           [[r_["joint"], r_["direction"], str(r_["sum_Mc"]), str(r_["sum_Mb"]), str(r_["ratio"]),
                             "yes" if r_["ok"] else "NO"] for r_ in sc["rows"]]))
    eng = project.get("engineering")
    if eng:
        story.append(PageBreak())
        story.append(P_(f"Engineering checks: {eng['verdict']}", H2))
        story.append(P_(eng["legend"], BODY))
        story.append(table([["Check", "Value", "Limit", "Utilisation", "OK"]] +
                           [[g["item"], g["value"], g["limit"], "-" if g["utilisation"] is None else f"{g['utilisation']:.2f}",
                             "yes" if g["ok"] else ("advisory" if g.get("advisory") else "NO")] for g in eng["global_checks"]]))
        names = dict(beams="Beams", columns="Columns", footings="Footings", slabs="Slabs")
        story.append(table([["Group", "Members", "Pass", "Tight", "Max utilisation", "Governing member", "Governed by"]] +
                           [[names[k], str(v["count"]), str(v["count"] - v["fail"]), str(v["tight"]), f"{v['max_utilisation']:.2f}",
                             v["governing"], v["governs"]] for k, v in eng["summary"].items()]))
        rows = [["Beam", "Size", "Steel % bot / top", "Bending", "Shear", "Deflection", "Status"]]
        rows += [[b["id"], b["size"], f"{b['pt_bottom']:.2f} / {b['pt_top']:.2f}", f"{b['util_bending']:.2f}", f"{b['util_shear']:.2f}",
                  f"{b['util_deflection']:.2f}", b["status"]] for b in eng["beams"]]
        story.append(P_("Beam utilisation and steel percentage", H2))
        story.append(table(rows))
        rows = [["Column", "Storey", "Size", "Bars", "Steel %", "Slenderness", "Interaction", "Status"]]
        rows += [[c["id"], c["storey"], c["size"], c["bars"], f"{c['pt']:.2f}", str(c["slenderness"]), f"{c['utilisation']:.2f}",
                  c["status"]] for c in eng["columns"]]
        story.append(P_("Column utilisation and steel percentage", H2))
        story.append(table(rows))
        rows = [["Footing", "Size", "Pressure / SBC kPa", "Seismic kPa", "Steel %", "Bearing", "Status"]]
        rows += [[x["id"], x["size"], f"{x['pressure_kPa']} / {x['sbc_kPa']}", str(x["seismic_kPa"]), f"{x['pt']:.2f}",
                  f"{x['utilisation']:.2f}", x["status"]] for x in eng["footings"]]
        story.append(P_("Footing utilisation", H2))
        story.append(table(rows))
        m = eng["mix"]
        q = m["per_m3"]
        story.append(P_(f"Concrete mix design: {m['grade']} - {m['ratio_by_weight']} by weight, w/c {m['w_c']}", H2))
        story.append(P_(f"{m['method']}. {m['exposure'].capitalize()} exposure, slump {m['slump_mm']} mm, {m['max_aggregate_mm']} mm "
                        f"aggregate, target mean strength {m['target_mean_MPa']} MPa. {m['grade_note']}", BODY))
        sb = m["site_batching"]["per_bag_cement"]
        story.append(table([["Per m³", "Cement kg", "Water kg", "Sand kg", "20 mm aggregate kg", "Bags"],
                            ["Design mix", str(q["cement_kg"]), str(q["water_kg"]), str(q["fine_aggregate_kg"]),
                             str(q["coarse_aggregate_kg"]), str(m["cement_bags_per_m3"])],
                            ["Per 50 kg bag", "50", f"{sb['water_litres']} L", str(sb["sand_kg"]), str(sb["aggregate_kg"]), "1"]]))
        story.append(table([["Check", "Value", "Limit", "OK"]] + [[c["item"], c["value"], c["limit"], "yes" if c["ok"] else "NO"]
                                                                  for c in m["checks"]]))
        story.append(P_(m["curing"] + " " + m["testing"], BODY))
    story.append(PageBreak())
    story.append(P_("Column schedule", H2))
    rows = [["Column", "Size (mm)", "Storey", "Pu (kN)", "Main bars", "Steel %", "Ratio", "Ties"]]
    for c in st["columns"]:
        for s in c["storeys"]:
            rows.append([c["id"], f"{c['b_mm']} x {c['h_mm']}", s["name"], str(s["Pu_kN"]), s["bars"], str(s["steel_percent"]),
                         str(s["interaction_ratio"]), s["ties"]])
    story.append(table(rows, widths=[20 * mm, 25 * mm, 32 * mm, 20 * mm, 25 * mm, 18 * mm, 15 * mm, 220 * mm]))
    story.append(P_("Beam schedule", H2))
    rows = [["Beam", "Span m", "b x D mm", "Mu+ / Mu- kNm", "Vu kN", "Bottom", "Top", "Stirrups", "Note"]]
    for b in st["beams"]:
        rows.append([b["id"], str(b["span_m"]), f"{b['b_mm']} x {b['D_mm']}", f"{b['Mu_sag_kNm']} / {b['Mu_hog_kNm']}", str(b["Vu_kN"]),
                     b["bottom"], b["top"], b["stirrups"], b["note"] or ("" if b["deflection_ok"] else "check deflection")])
    story.append(table(rows, widths=[32 * mm, 16 * mm, 22 * mm, 28 * mm, 16 * mm, 20 * mm, 20 * mm, 150 * mm, 70 * mm]))
    story.append(P_("Footing schedule", H2))
    rows = [["Footing", "Service load kN", "Size m", "Depth mm", "Bars", "Pressure / SBC kPa", "Founding depth m"]]
    for f_ in st["footings"]:
        rows.append([f_["id"], str(f_["service_load_kN"]), f"{f_['size_m']} x {f_['size_m']}", str(f_["depth_mm"]), f_["bars"],
                     f"{f_['bearing_pressure_kPa']} / {f_['sbc_kPa']}", str(f_["founding_depth_m"])])
    story.append(table(rows))
    story.append(P_("Slab panels", H2))
    rows = [["Level", "Panel", "lx x ly m", "Type", "Short bottom", "Long bottom", "Top at supports"]]
    for p in st["slabs"]["panels"]:
        rows.append([str(p["level"]), p["cell"], f"{p['lx']} x {p['ly']}", f"{p['type']} ({p['edge_case']})", p["short_bottom"],
                     p["long_bottom"], p["top_at_supports"]])
    story.append(table(rows))
    s_ = st["stair"]
    story += [P_("Stair", H2), P_(f"{s_['type']}: {s_['risers_per_floor']} risers of {s_['riser_mm']} mm, treads {s_['tread_mm']} mm, "
                                  f"flight width {s_['flight_width_mm']} mm, waist {s_['waist_mm']} mm with {s_['main_bars']} main and "
                                  f"{s_['distribution']} distribution bars.", BODY), PageBreak()]
    half = (fh - 10) / 2
    dets = detail_sheets(project)
    for k, (kind, typ, sh) in enumerate(dets):
        story.append(SheetFlow(sh, fw, half))
        if k % 2 == 1 or k == len(dets) - 1:
            story.append(PageBreak())
    bb = st["bbs"]
    story.append(P_("Bar bending schedule", H1))
    story.append(table([["Element", "Weight kg"]] + [[g, f"{v:,.1f}"] for g, v in bb["totals"].items()] +
                       [["By diameter: " + ", ".join(f"{d} = {v:,.0f} kg" for d, v in bb["by_dia"].items()), ""],
                        ["Total incl. 3% wastage", f"{bb['total_kg']:,.1f}"]], widths=[200 * mm, 40 * mm]))
    story.append(P_(bb["note"], SMALL))
    rows = [["Member", "Mark", "Description", "Dia", "Nos", "Cut length m", "Total m", "kg", "Shape"]]
    for r_ in bb["rows"]:
        rows.append([r_["member"], r_["mark"], r_["description"], str(r_["dia"]), str(r_["nos"]), f"{r_['cut_length_m']:.3f}",
                     f"{r_['total_length_m']:.2f}", f"{r_['weight_kg']:.1f}", r_["shape"]])
    story.append(table(rows, widths=[35 * mm, 12 * mm, 110 * mm, 12 * mm, 14 * mm, 24 * mm, 22 * mm, 20 * mm, 80 * mm], font=7))
    story.append(PageBreak())
    e = mep["electrical"]
    story.append(P_("Electrical (preliminary)", H2))
    story.append(table([["Item", "Value"], ["Points", f"{e['total_points']} ({e['totals']})"],
                        ["Load", f"Connected {e['connected_load_kW']} kW, demand {e['demand_kW']} kW (diversity {e['diversity']})"],
                        ["Supply", f"{e['supply']}, design current {e['design_current_A']} A, {e['main_switch']}"],
                        ["Circuits", "; ".join(f"{c['type']}: {c['count']} × {c['cable']} on {c['mcb']} MCB" for c in e["circuits"])],
                        ["Earthing", e["earthing"]], ["Note", e["note"]]], widths=[40 * mm, 335 * mm]))
    pl = mep["plumbing"]
    story.append(P_("Plumbing, rainwater and solar (preliminary)", H2))
    story.append(table([["Item", "Value"], ["Demand", f"{pl['occupants']} persons x 135 L = {pl['demand_L_per_day']} L/day ({pl['basis']})"],
                        ["Storage", f"Overhead tank {pl['overhead_tank_L']} L, sump {pl['sump_L']} L, {pl['pump']}"],
                        ["Fixtures", ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in pl["fixtures"].items())],
                        ["Pipes", "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in pl["pipes"].items())],
                        ["Sewage", pl["sewage"]],
                        ["Rainwater", f"Roof {mep['rainwater']['roof_area_m2']} m², recharge {mep['rainwater']['recharge_volume_L']} L ({mep['rainwater']['basis']})"],
                        ["Solar", f"{mep['solar']['pv_kWp']} kWp PV ({mep['solar']['panels']} panels), {mep['solar']['water_heater_LPD']} LPD solar water heater"]],
                       widths=[40 * mm, 335 * mm]))
    story.append(PageBreak())
    if project.get("schedule"):
        story += [SheetFlow(gantt_sheet(project["schedule"]), fw, fh), PageBreak()]
    story.append(P_(f"Bill of quantities and cost estimate ({cost['quality']} specification)", H2))
    rows = [["Group", "Item", "Qty", "Unit", "Rate", "Amount"]]
    for it in cost["items"]:
        rows.append([it["group"], it["item"], f"{it['qty']:,}", it["unit"], inr(it["rate"]), inr(it["amount"])])
    story.append(table(rows, widths=[50 * mm, 140 * mm, 30 * mm, 20 * mm, 30 * mm, 40 * mm]))
    story.append(Spacer(1, 6))
    rows = [["Summary", "Amount"]] + [[s["group"], inr(s["amount"])] for s in cost["summary"]] + \
           [["TOTAL", inr(cost["total"])], ["Per ft² of built-up area", inr(cost["per_ft2"])]]
    story.append(table(rows, widths=[120 * mm, 60 * mm]))
    story += [Spacer(1, 6), P_(cost["note"], SMALL)]

    def footer(c, d):
        c.saveState()
        c.setFont("Helvetica", 7.5)
        c.setFillColor(colors.HexColor("#6b7280"))
        c.drawString(15 * mm, 8 * mm, pdf_safe("NEXUS Pro preliminary design — not for construction without review and "
                                               "signature by a licensed architect and structural engineer."))
        c.drawRightString(page[0] - 15 * mm, 8 * mm, f"Page {d.page}")
        c.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title="NEXUS Pro house design", author="NEXUS Pro")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def detail_sheets(project):
    """One representative detail sheet per beam, column and footing type."""
    from .detailing import beam_detail, column_detail, footing_detail
    st = project["structure"]
    out, seen = [], set()
    for b in st["beams"]:
        if b["type"] not in seen:
            seen.add(b["type"])
            out.append(("beam", b["type"], beam_detail(b, st["slabs"]["thickness_mm"])))
    for c in st["columns"]:
        if c["type"] not in seen:
            seen.add(c["type"])
            out.append(("column", c["type"], column_detail(c)))
    for f in st["footings"]:
        if f["type"] not in seen:
            seen.add(f["type"])
            out.append(("footing", f["type"], footing_detail(f)))
    return out


def bbs_csv(project) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Group", "Member", "Bar mark", "Description", "Dia (mm)", "Nos", "Cut length (m)", "Total length (m)",
                "Weight (kg)", "Shape"])
    for r in project["structure"]["bbs"]["rows"]:
        w.writerow([r["group"], r["member"], r["mark"], r["description"], r["dia"], r["nos"], r["cut_length_m"],
                    r["total_length_m"], r["weight_kg"], r["shape"]])
    b = project["structure"]["bbs"]
    w.writerow([])
    for g, v in b["totals"].items():
        w.writerow(["Total", g, "", "", "", "", "", "", v, ""])
    for d, v in b["by_dia"].items():
        w.writerow(["Total by diameter", d, "", "", "", "", "", "", v, ""])
    w.writerow(["Grand total incl. 3% wastage", "", "", "", "", "", "", "", b["total_kg"], ""])
    return out.getvalue().encode("utf-8-sig")


def gantt_sheet(sc) -> Sheet:
    sh = Sheet("CONSTRUCTION PROGRAMME (4D)", f"{sc['working_days']} working days (~{sc['months']} months) · "
                                              f"{sc['start']} to {sc['finish']} · red = critical path")
    sh.chart = True
    T = sc["tasks"]
    D = sc["working_days"]
    left, width, row = 9.0, 22.0, 0.55
    n = len(T)
    for i, t in enumerate(T):
        y = (n - i) * row
        sh.text((0, y), t["name"][:60], "TEXT", 0.22, anchor="start")
        x0, x1 = left + width * t["start"] / D, left + width * t["end"] / D
        sh.poly([(x0, y - 0.17), (x1, y - 0.17), (x1, y + 0.17), (x0, y + 0.17)], "ROOM",
                fill="#ef4444" if t["critical"] else "#14b8a6")
        sh.text((x1 + 0.1, y), f"{t['start_date'][5:]} → {t['end_date'][5:]}", "DIM", 0.18, anchor="start")
    for m in range(0, D + 1, 30):
        x = left + width * m / D
        sh.line((x, 0), (x, (n + 0.6) * row), "DIM", dash=(0.1, 0.1))
        sh.text((x, -0.1), f"day {m}", "DIM", 0.18)
    return sh


def schedule_csv(project) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["ID", "Task", "Group", "Start", "Finish", "Working days", "Predecessors", "Critical", "Linked 3D phase"])
    for t in project["schedule"]["tasks"]:
        w.writerow([t["id"], t["name"], t["group"], t["start_date"], t["end_date"], t["days"], " ".join(t["after"]),
                    "yes" if t["critical"] else "", t["phase"] or ""])
    return out.getvalue().encode("utf-8-sig")


def boq_csv(project) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Group", "Item", "Qty", "Unit", "Rate (INR)", "Amount (INR)"])
    for it in project["cost"]["items"]:
        w.writerow([it["group"], it["item"], it["qty"], it["unit"], it["rate"], it["amount"]])
    for s in project["cost"]["summary"]:
        w.writerow([s["group"], "", "", "", "", s["amount"]])
    w.writerow(["TOTAL", "", "", "", "", project["cost"]["total"]])
    return out.getvalue().encode("utf-8-sig")


def to_zip(project: dict, brief) -> bytes:
    buf = io.BytesIO()
    sheets = all_sheets(brief, project["scheme"], project["structure"], transform_for(brief))
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("NEXUS-design-report.pdf", to_pdf(project, brief))
        z.writestr("NEXUS-drawings.dxf", to_dxf(project, brief))
        z.writestr("NEXUS-model.ifc", to_ifc(project, brief))
        z.writestr("NEXUS-boq.csv", boq_csv(project))
        z.writestr("NEXUS-bar-bending-schedule.csv", bbs_csv(project))
        z.writestr("NEXUS-construction-schedule.csv", schedule_csv(project))
        from .archlang import export as to_arch
        z.writestr("nexus.arch", to_arch(project, brief))
        for kind, typ, sh in detail_sheets(project):
            z.writestr(f"details/{kind}-{typ}.svg", to_svg(sh, px_per_m=170 if kind == "beam" else 110, pad=0.3))
        z.writestr("NEXUS-project.json", json.dumps(project, indent=1, default=str))
        for i, sh in enumerate(sheets):
            z.writestr(f"drawings/{i + 1:02d}-{sh.title.lower().replace(' ', '-').replace('+', 'and')}.svg", to_svg(sh))
        z.writestr("README.txt",
                   "NEXUS Pro design package\n\n"
                   "NEXUS-design-report.pdf  drawings, schedules, compliance and cost (A3)\n"
                   "NEXUS-drawings.dxf       plans, elevation and framing plans in millimetres (AutoCAD/LibreCAD)\n"
                   "NEXUS-model.ifc          IFC4 BIM model with 4D work schedule (BlenderBIM/Bonsai, FreeCAD, Revit, BIMvision)\n"
                   "NEXUS-construction-schedule.csv  4D programme: tasks, dates, predecessors, critical path\n"
                   "nexus.arch               ArchLang plan (compile with: npx @chanmeng666/archlang compile nexus.arch)\n"
                   "NEXUS-boq.csv            bill of quantities (Excel)\n"
                   "NEXUS-bar-bending-schedule.csv  bar bending schedule with cut lengths and weights\n"
                   "details/*.svg            reinforcement details for every beam, column and footing type\n"
                   "drawings/*.svg           individual drawing sheets\n\n" + project["disclaimer"] + "\n")
    return buf.getvalue()
