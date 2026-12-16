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

_PDF_SAFE = str.maketrans({"•": "-", "φ": "Ø", "₹": "Rs ", "—": "-", "–": "-", "’": "'", "“": '"', "”": '"', "≤": "<=", "≥": ">="})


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
        count += 1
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
            pad = 1.0
            sx = (self.w) / (x1 - x0 + 2 * pad)
            sy = (self.h - 18 * mm) / (y1 - y0 + 2 * pad)
            s = min(sx, sy)
            den = round(1000 / (s / mm))
            den = next((d for d in (20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500) if d >= den), den)
            s = 1000 / den * mm

            def P(p):
                return ((p[0] - x0 + pad) * s, (p[1] - y0 + pad) * s)
            c.setFont("Helvetica-Bold", 16)
            c.drawString(0, self.h - 8 * mm, pdf_safe(self.sheet.title))
            c.setFont("Helvetica", 9)
            c.setFillColor(colors.HexColor("#4b5563"))
            c.drawString(0, self.h - 13 * mm, pdf_safe(self.sheet.subtitle + f"  ·  Scale 1:{den} on A3"))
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
        ["Combinations", ", ".join(st["combinations"])],
        ["Grid spans (m)", f"{st['grid']['spans_u']} x {st['grid']['spans_v']}"],
    ], widths=[45 * mm, 330 * mm]))
    story += [P_("Notes", H2)] + [P_("• " + n, BODY) for n in st["notes"]]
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
        z.writestr("NEXUS-project.json", json.dumps(project, indent=1, default=str))
        for i, sh in enumerate(sheets):
            z.writestr(f"drawings/{i + 1:02d}-{sh.title.lower().replace(' ', '-').replace('+', 'and')}.svg", to_svg(sh))
        z.writestr("README.txt",
                   "NEXUS Pro design package\n\n"
                   "NEXUS-design-report.pdf  drawings, schedules, compliance and cost (A3)\n"
                   "NEXUS-drawings.dxf       plans, elevation and framing plans in millimetres (AutoCAD/LibreCAD)\n"
                   "NEXUS-model.ifc          IFC4 BIM model (open in BlenderBIM/Bonsai, FreeCAD, Revit, BIMvision)\n"
                   "NEXUS-boq.csv            bill of quantities (Excel)\n"
                   "drawings/*.svg           individual drawing sheets\n\n" + project["disclaimer"] + "\n")
    return buf.getvalue()
