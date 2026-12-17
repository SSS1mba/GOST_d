#!/usr/bin/env python3
"""Generate an ESKD (GOST 2.104-2006) engineering frame as a Draw.io file.

Layers:
  * "Рамка"       - frame, title block, additional graphs (locked-style background layer)
  * "Содержимое"  - empty layer where the user places the drawing/scheme content

Supported:
  * formats A0..A4, portrait/landscape (GOST 2.301-68: margins 20/5/5/5 mm)
  * GOST 2.104-2006, form 1 (drawings/schemes, 185x55) and form 2a (subsequent sheets, 185x15)
  * font: OpenGOST type B (GOST 2.304-81) from assets/font, or any installed font family

Usage example:
  python make_frame.py --format A3 --orientation landscape --form 1 \
      --designation "К.Р. 24КИ09026 - 01 91 01" --title "Логическая схема БД" \
      --razrab "Голубев М.С" --prov "Кириллов В.Ю." --utv "Кириллов В.Ю." \
      --litera "У" --scale "1:1" --sheet 1 --total-sheets 2 \
      --org "КФ МГТУ" --org "ИУК5-51Б" --output frame.drawio
"""
import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    from fontTools.ttLib import TTFont
except Exception:  # pragma: no cover
    TTFont = None

K = 100.0 / 25.4          # drawio px (1/100 inch) per mm
PT2PX = 1.0 / 0.72        # drawio style font px per PDF/CSS pt (calibrated by export)
THICK = 0.7               # mm, сплошная основная линия (принята по референсу; ГОСТ 2.303: s=0,5..1,4)
THIN = 0.35               # mm, сплошная тонкая линия (s/2 при s=0,7)

FORMATS = {               # mm, portrait (w, h)
    "A4": (210, 297),
    "A3": (297, 420),
    "A2": (420, 594),
    "A1": (594, 841),
    "A0": (841, 1189),
}

# Reference sizes from GOST 2.104-2006 / reference frames (pt)
FS_LABEL = 12.0
FS_DESIGNATION = 33.7
FS_TITLE = 24.1
FS_VALUE = 16.9
FS_EXTRA = 24.1


def mm(v):
    return v * K


def text_vshift(pt):
    """Vertical draw.io baseline offset (PNG/canvas render) vs reference PDF (mm), subtracted from y."""
    if pt >= 30:
        return 2.15
    if pt >= 20:
        return 1.45
    if pt >= 14:
        return 0.95
    return 0.40


class FontMetrics:
    def __init__(self, font_file):
        self.font = None
        if TTFont and font_file and Path(font_file).exists():
            try:
                self.font = TTFont(str(font_file))
                self.cmap = self.font.getBestCmap()
                self.hmtx = self.font["hmtx"]
                self.upm = self.font["head"].unitsPerEm
            except Exception as exc:  # битый/невалидный шрифт — работаем с fallback
                print("WARN: не удалось прочитать шрифт %s (%s); используется приблизительная ширина"
                      % (font_file, exc))
                self.font = None

    def width_mm(self, text, pt):
        if not self.font:
            # rough fallback: 0.55 em average
            return len(text) * pt * 0.55 * 25.4 / 72.0
        size_mm = pt * 25.4 / 72.0
        total = 0
        for ch in text:
            g = self.cmap.get(ord(ch))
            if g is None:
                total += self.upm * 0.55
            else:
                total += self.hmtx[g][0]
        return total / self.upm * size_mm

    def fits(self, lines, avail_w_mm, avail_h_mm, pt):
        if not lines:
            return True
        size_mm = pt * 25.4 / 72.0
        maxw = max(self.width_mm(line, pt) for line in lines)
        pitch = size_mm * 0.91
        total_h = (len(lines) - 1) * pitch + size_mm * 0.8
        return maxw <= avail_w_mm and total_h <= avail_h_mm

    def fit_pt(self, lines, avail_w_mm, avail_h_mm, default_pt, min_pt=5.0):
        """Shrink font size so all lines fit box (max 2..3 lines)."""
        pt = default_pt
        while pt > min_pt:
            if self.fits(lines, avail_w_mm, avail_h_mm, pt):
                return pt
            pt -= 0.2
        return min_pt


class FrameBuilder:
    def __init__(self, width_mm, height_mm, font_family, metrics):
        self.W = width_mm
        self.H = height_mm
        self.ff = font_family
        self.metrics = metrics
        self.cells = []
        self.n = 0

    def _id(self, prefix):
        self.n += 1
        return "%s-%d" % (prefix, self.n)

    def rect(self, x, y, w, h, sw_mm=THICK):
        cid = self._id("rect")
        style = ("rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=#000000;"
                 "strokeWidth=%s;" % round(sw_mm * K, 3))
        c = ET.Element("mxCell", {"id": cid, "parent": "frame-layer", "vertex": "1", "style": style})
        ET.SubElement(c, "mxGeometry", {"x": "%.3f" % mm(x), "y": "%.3f" % mm(y),
                                        "width": "%.3f" % mm(w), "height": "%.3f" % mm(h),
                                        "as": "geometry"})
        self.cells.append(c)

    def line(self, x1, y1, x2, y2, sw_mm=THIN):
        cid = self._id("line")
        style = ("endArrow=none;startArrow=none;html=0;rounded=0;strokeColor=#000000;"
                 "strokeWidth=%s;" % round(sw_mm * K, 3))
        c = ET.Element("mxCell", {"id": cid, "parent": "frame-layer", "edge": "1", "style": style})
        g = ET.SubElement(c, "mxGeometry", {"relative": "1", "as": "geometry"})
        ET.SubElement(g, "mxPoint", {"x": "%.3f" % mm(x1), "y": "%.3f" % mm(y1), "as": "sourcePoint"})
        ET.SubElement(g, "mxPoint", {"x": "%.3f" % mm(x2), "y": "%.3f" % mm(y2), "as": "targetPoint"})
        self.cells.append(c)

    def text(self, value, x, y, w, h, pt, align="center", valign="middle",
             fontstyle=2, rotation=0):
        if value is None or value == "":
            return
        cid = self._id("text")
        style = ("text;html=0;align=%s;verticalAlign=%s;fillColor=none;strokeColor=none;"
                 "spacing=0;resizable=0;movable=0;fontFamily=%s;fontSize=%s;"
                 "fontColor=#000000;fontStyle=%d;"
                 % (align, valign, self.ff, ("%.2f" % (pt * PT2PX)).rstrip("0").rstrip("."),
                    fontstyle))
        if rotation:
            style += "rotation=%s;" % rotation
        if rotation == 180:
            # draw.io рисует текст, повёрнутый на 180°, примерно на 1.45 мм выше центра бокса
            y += 1.45
        elif not rotation:
            y -= text_vshift(pt)
        c = ET.Element("mxCell", {"id": cid, "parent": "frame-layer", "vertex": "1",
                                  "style": style, "value": value})
        ET.SubElement(c, "mxGeometry", {"x": "%.3f" % mm(x), "y": "%.3f" % mm(y),
                                        "width": "%.3f" % mm(w), "height": "%.3f" % mm(h),
                                        "as": "geometry"})
        self.cells.append(c)

    def text_center(self, value, cx, cy, w, h, pt, **kw):
        self.text(value, cx - w / 2.0, cy - h / 2.0, w, h, pt, **kw)

    def cell_text(self, value, x1, y1, x2, y2, pt, align="center", pad_left=0.0):
        """Text in cell rectangle; pad_left used for left-aligned labels."""
        if align == "left":
            self.text(value, x1 + pad_left, y1, (x2 - x1) - pad_left, y2 - y1, pt, align="left")
        else:
            self.text(value, x1, y1, x2 - x1, y2 - y1, pt, align="center")


def build_frame(args):
    w_mm, h_mm = FORMATS[args.format]
    if args.orientation == "landscape":
        w_mm, h_mm = h_mm, w_mm
    metrics = FontMetrics(args.font_file)
    fb = FrameBuilder(w_mm, h_mm, args.font_family, metrics)

    # ---- frame and top-left additional graph (graph 26, rotated 180°) ----
    fb.rect(20, 5, w_mm - 25, h_mm - 10, THICK)
    fb.rect(20, 5, 70, 14, THICK)

    if args.form == "1":
        # ---- title block 185 x 55 (GOST 2.104-2006, form 1) ----
        x0 = w_mm - 5 - 185.0   # 230 for A3 landscape
        y0 = h_mm - 5 - 55.0    # 237 for A3 landscape
        fb.rect(x0, y0, 185, 55, THICK)
        # main vertical and horizontal block lines (thick)
        fb.line(x0 + 65, y0, x0 + 65, y0 + 55, THICK)          # 295
        fb.line(x0, y0 + 20, x0 + 65, y0 + 20, THICK)          # 257
        fb.line(x0, y0 + 25, x0 + 65, y0 + 25, THICK)          # 262
        for dx in (7, 17, 40, 55):                              # 237,247,270,285 (295 уже нарисована)
            y2 = y0 + 25 if dx == 7 else y0 + 55
            fb.line(x0 + dx, y0, x0 + dx, y2, THICK)
        # thin horizontal grid of the left 65 mm block
        for dy in (5, 10, 15, 30, 35, 40, 45, 50):              # 242,247,252,267,272,277,282,287
            fb.line(x0, y0 + dy, x0 + 65, y0 + dy, THIN)
        # right 120 mm block
        fb.line(x0 + 65, y0 + 15, x0 + 185, y0 + 15, THICK)    # 252
        fb.line(x0 + 135, y0 + 15, x0 + 135, y0 + 55, THICK)   # 365
        fb.line(x0 + 150, y0 + 15, x0 + 150, y0 + 35, THICK)   # 380
        fb.line(x0 + 167, y0 + 15, x0 + 167, y0 + 35, THICK)   # 397
        fb.line(x0 + 135, y0 + 35, x0 + 185, y0 + 35, THICK)   # 272
        fb.line(x0 + 155, y0 + 35, x0 + 155, y0 + 40, THICK)   # 385
        fb.line(x0 + 65, y0 + 40, x0 + 185, y0 + 40, THICK)    # 277
        fb.line(x0 + 135, y0 + 20, x0 + 185, y0 + 20, THIN)    # 257
        fb.line(x0 + 140, y0 + 20, x0 + 140, y0 + 35, THIN)    # 370
        fb.line(x0 + 145, y0 + 20, x0 + 145, y0 + 35, THIN)    # 375

        # labels of the left block
        fb.cell_text("Изм.", x0, y0 + 20, x0 + 7, y0 + 25, FS_LABEL)
        fb.cell_text("Лист", x0 + 7, y0 + 20, x0 + 17, y0 + 25, FS_LABEL)
        fb.cell_text("№ докум.", x0 + 17, y0 + 20, x0 + 40, y0 + 25, FS_LABEL)
        fb.cell_text("Подп.", x0 + 40, y0 + 20, x0 + 55, y0 + 25, FS_LABEL)
        fb.cell_text("Дата", x0 + 55, y0 + 20, x0 + 65, y0 + 25, FS_LABEL)
        roles = [
            ("Разраб.", args.razrab, 25, 30),
            ("Пров.", args.prov, 30, 35),
            ("Т. контр.", args.tcontrol, 35, 40),
            (None, None, 40, 45),
            ("Н. контр.", args.ncontrol, 45, 50),
            ("Утв.", args.utv, 50, 55),
        ]
        for role, name, dy1, dy2 in roles:
            if role:
                fb.cell_text(role, x0, y0 + dy1, x0 + 17, y0 + dy2, FS_LABEL, align="left", pad_left=0.8)
            if name:
                fb.cell_text(name, x0 + 17, y0 + dy1, x0 + 40, y0 + dy2, FS_LABEL, align="left", pad_left=0.8)
        # designation (top right 120x15)
        des_full = args.designation or ""
        pt = metrics.fit_pt([des_full], 185 - 65 - 6, 55 - 4, FS_DESIGNATION)
        if des_full and not metrics.fits([des_full], 185 - 65 - 6, 55 - 4, pt):
            print("WARN: обозначение не помещается в графу 120x15 даже при минимальном кегле")
        fb.cell_text(des_full, x0 + 65, y0, x0 + 185, y0 + 15, pt)
        # title (70x25)
        title_lines = args.title or []
        pt_t = metrics.fit_pt(title_lines, 70 - 3.2, 25 - 2.0, FS_TITLE)
        if title_lines and not metrics.fits(title_lines, 70 - 3.2, 25 - 2.0, pt_t):
            print("WARN: наименование не помещается в графу 70x25 при минимальном кегле — сократи текст")
        if title_lines:
            pitch = pt_t * 25.4 / 72.0 * 0.91
            cy = y0 + 15 + 12.5
            for i, line in enumerate(title_lines):
                c = cy + (i - (len(title_lines) - 1) / 2.0) * pitch
                fb.text_center(line, x0 + 65 + 35, c, 70 - 2.0, 6.0, pt_t)
        # Лит / Масса / Масштаб headers
        fb.cell_text("Лит.", x0 + 135, y0 + 15, x0 + 150, y0 + 20, FS_LABEL)
        fb.cell_text("Масса", x0 + 150, y0 + 15, x0 + 167, y0 + 20, FS_LABEL)
        fb.cell_text("Масштаб", x0 + 167, y0 + 15, x0 + 185, y0 + 20, FS_LABEL)
        # values row
        if args.litera:
            fb.cell_text(args.litera, x0 + 135, y0 + 20, x0 + 140, y0 + 35, FS_VALUE)
        if args.mass:
            fb.cell_text(args.mass, x0 + 150, y0 + 20, x0 + 167, y0 + 35, FS_VALUE)
        if args.scale:
            fb.cell_text(args.scale, x0 + 167, y0 + 20, x0 + 185, y0 + 35, FS_VALUE)
        # Лист / Листов row
        fb.cell_text("Лист", x0 + 135, y0 + 35, x0 + 145, y0 + 40, FS_LABEL, align="left", pad_left=0.8)
        fb.cell_text(str(args.sheet or "1"), x0 + 145, y0 + 35, x0 + 155, y0 + 40, FS_LABEL)
        fb.cell_text("Листов", x0 + 155, y0 + 35, x0 + 168, y0 + 40, FS_LABEL, align="left", pad_left=0.8)
        if args.total_sheets:
            fb.cell_text(str(args.total_sheets), x0 + 168, y0 + 35, x0 + 185, y0 + 40, FS_LABEL)
        # organization (50x15)
        org = args.org or []
        if org:
            pt_org = metrics.fit_pt(org, 48.0, 13.0, FS_VALUE, min_pt=5.0)
            if not metrics.fits(org, 48.0, 13.0, pt_org):
                print("WARN: организация не помещается в графу 50x15 — сократи число/длину строк")
            pitch = pt_org * 25.4 / 72.0 * 0.92
            cy = y0 + 40 + 7.5
            for i, line in enumerate(org):
                c = cy + (i - (len(org) - 1) / 2.0) * pitch
                fb.text_center(line, x0 + 135 + 25, c, 50 - 2.0, 6.5, pt_org)

    elif args.form == "2a":
        # ---- title block 185 x 15 (GOST 2.104-2006, form 2a) ----
        x0 = w_mm - 5 - 185.0
        y0 = h_mm - 5 - 15.0    # 277 for A3 landscape
        fb.rect(x0, y0, 185, 15, THICK)
        for dx in (7, 17, 40, 55, 65, 175, 185):   # 237,247,270,285,295,405,415
            fb.line(x0 + dx, y0, x0 + dx, y0 + 15, THICK)
        fb.line(x0, y0 + 5, x0 + 65, y0 + 5, THIN)     # 282 thin in left block
        fb.line(x0, y0 + 10, x0 + 65, y0 + 10, THICK)  # 287
        fb.line(x0 + 175, y0 + 5, x0 + 185, y0 + 5, THICK)  # 282 right block
        fb.cell_text("Изм.", x0, y0 + 10, x0 + 7, y0 + 15, FS_LABEL)
        fb.cell_text("Лист", x0 + 7, y0 + 10, x0 + 17, y0 + 15, FS_LABEL)
        fb.cell_text("№ докум.", x0 + 17, y0 + 10, x0 + 40, y0 + 15, FS_LABEL)
        fb.cell_text("Подп.", x0 + 40, y0 + 10, x0 + 55, y0 + 15, FS_LABEL)
        fb.cell_text("Дата", x0 + 55, y0 + 10, x0 + 65, y0 + 15, FS_LABEL)
        des_full = args.designation or ""
        pt = metrics.fit_pt([des_full], 110 - 4, 15 - 2, FS_DESIGNATION)
        if des_full and not metrics.fits([des_full], 110 - 4, 15 - 2, pt):
            print("WARN: обозначение не помещается в графу 110x15 даже при минимальном кегле")
        fb.cell_text(des_full, x0 + 65, y0, x0 + 175, y0 + 15, pt)
        fb.cell_text("Лист", x0 + 175, y0, x0 + 185, y0 + 5, FS_LABEL)
        if args.sheet:
            fb.cell_text(str(args.sheet), x0 + 175, y0 + 5, x0 + 185, y0 + 15, FS_VALUE)

    # ---- top-left additional graph (graph 26): designation rotated 180° ----
    des_full = args.designation or ""
    # split into two lines as in reference: try to split tokens so both lines fit 66 mm at 24.1 pt
    tokens = des_full.split()
    lines = [des_full]
    if args.designation_line2 and not des_full:
        print("WARN: --designation-line2 задан при пустом --designation — игнорируется")
    elif args.designation_line2:
        lines = [des_full, args.designation_line2]
    elif des_full and metrics.width_mm(des_full, FS_EXTRA) > 66:
        best = None
        for i in range(1, len(tokens)):
            l1 = " ".join(tokens[:i])
            l2 = " ".join(tokens[i:])
            wmax = max(metrics.width_mm(l1, FS_EXTRA), metrics.width_mm(l2, FS_EXTRA))
            if wmax <= 66:
                # prefer taking as much as possible into the first line
                best = (l1, l2)
        if best:
            lines = [best[0], best[1]]
        elif len(tokens) == 1 and len(des_full) > 6:
            # длинное обозначение без пробелов — делим примерно пополам
            mid = len(des_full) // 2
            lines = [des_full[:mid].rstrip(), des_full[mid:].lstrip()]
    if lines and lines[0]:
        pt = FS_EXTRA
        wmax = max(metrics.width_mm(l, pt) for l in lines)
        if wmax > 66:
            pt = max(6.0, pt * 66 / wmax)
        if any(metrics.width_mm(l, pt) > 66 for l in lines):
            print("WARN: строка обозначения в графе 26 шире 70 мм даже при минимальном кегле")
        pitch = pt * 25.4 / 72.0 * 0.92
        cy = 12.0  # center of box y 5..19 (поправка на отрисовку rotation=180 — в text())
        # normal reading order top->bottom is lines[0], lines[1]; after 180° flip lines[0] goes to bottom
        n = len(lines)
        for i, line in enumerate(lines):
            visual_index_from_top = (n - 1 - i)
            c = cy + (visual_index_from_top - (n - 1) / 2.0) * pitch
            fb.text_center(line, 55.0, c, 66.0, 6.0, pt, rotation=180)

    return fb, w_mm, h_mm


def write_drawio(fb, w_mm, h_mm, out_path, diagram_name):
    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "type": "device", "compressed": "false"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": "gost-frame", "name": diagram_name})
    model = ET.SubElement(diagram, "mxGraphModel", {
        "dx": "1200", "dy": "800", "grid": "1", "gridSize": "10", "guides": "1",
        "tooltips": "1", "connect": "1", "arrows": "1", "fold": "1", "page": "1",
        "pageScale": "1", "pageWidth": "%.2f" % mm(w_mm), "pageHeight": "%.2f" % mm(h_mm),
        "background": "#FFFFFF", "math": "0", "shadow": "0",
    })
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "frame-layer", "value": "Рамка", "parent": "0"})
    ET.SubElement(root, "mxCell", {"id": "content-layer", "value": "Содержимое", "parent": "0"})
    for c in fb.cells:
        root.append(c)
    ET.indent(mxfile, space="  ")
    tree = ET.ElementTree(mxfile)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    tree.write(out_path, encoding="utf-8", xml_declaration=True)


def main():
    here = Path(__file__).resolve().parent
    default_font_file = here.parent / "assets" / "font" / "OpenGOSTtypeB-Regular.ttf"
    p = argparse.ArgumentParser(description="Generate GOST 2.104-2006 engineering frame as Draw.io file")
    p.add_argument("--format", choices=sorted(FORMATS), default="A4")
    p.add_argument("--orientation", choices=["portrait", "landscape"], default="portrait")
    p.add_argument("--gost", default="ГОСТ 2.104-2006")
    p.add_argument("--form", choices=["1", "2a"], default="1")
    p.add_argument("--designation", default="")
    p.add_argument("--designation-line2", default="")
    p.add_argument("--title", action="append", default=[], help="строка наименования; можно повторять")
    p.add_argument("--razrab", default="")
    p.add_argument("--prov", default="")
    p.add_argument("--tcontrol", default="")
    p.add_argument("--ncontrol", default="")
    p.add_argument("--utv", default="")
    p.add_argument("--litera", default="")
    p.add_argument("--mass", default="")
    p.add_argument("--scale", default="1:1")
    p.add_argument("--sheet", default="", help="номер листа; для формы 1 по умолчанию 1, для 2а не ставится")

    p.add_argument("--total-sheets", default="")
    p.add_argument("--org", action="append", default=[], help="строка организации; можно повторять")
    p.add_argument("--font-family", default="OpenGOST type B")
    p.add_argument("--font-file", default=str(default_font_file))
    p.add_argument("--output", required=True)
    args = p.parse_args()

    if "2.104" not in args.gost.replace("ГОСТ", "").replace(" ", ""):
        print("Внимание: скрипт реализует геометрию ГОСТ 2.104-2006. "
              "Для другого ГОСТа сверь размеры по открытому источнику (docs.cntd.ru, rags.ru, "
              "vsegost.com, opengost.ru).")

    fb, w_mm, h_mm = build_frame(args)
    name = "Рамка %s %s форма %s" % (args.format, "ландшафт" if args.orientation == "landscape" else "портрет", args.form)
    write_drawio(fb, w_mm, h_mm, args.output, name)
    print("Created:", args.output)
    print("Page: %.1f x %.1f mm; layers: Рамка / Содержимое; font: %s" % (w_mm, h_mm, args.font_family))


if __name__ == "__main__":
    main()
