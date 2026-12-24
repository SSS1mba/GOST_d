#!/usr/bin/env python3
"""Generate an ESKD (GOST 2.104-2006 / GOST R 2.104-2023) engineering frame as Draw.io.

Layers:
  * "Рамка"       - frame, title block, additional graphs (locked-style background layer)
  * "Содержимое"  - empty layer where the user places the drawing/scheme content

Supported:
  * formats A0..A4, portrait/landscape (GOST 2.301-68: margins 20/5/5/5 mm)
  * GOST 2.104-2006 and GOST R 2.104-2023, form 1 and form 2a:
    basic title block, graphs 19-23, 24-25 (form 1), 26-29/34 (form 1), 26 (form 2a),
    30, 31/32, 35 "Вер." (2023)
  * font: GOST Type BU (тип Б, ГОСТ 2.304-81) from assets/font, or any installed family

Usage example:
  python make_frame.py --format A3 --orientation landscape --form 1 \
      --designation "К.Р. 24КИ09026 - 01 91 01" --title "Логическая схема БД" \
      --razrab "Голубев М.С" --prov "Кириллов В.Ю." --utv "Кириллов В.Ю." \
      --litera "У" --scale "1:1" --sheet 1 --total-sheets 2 \
      --org "КФ МГТУ" --org "ИУК5-51Б" --output frame.drawio
"""
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCALE_RE = re.compile(r"^\d+(?:[.,]\d+)?\s*:\s*\d+(?:[.,]\d+)?$")


def frame_edition(gost_value):
    s = str(gost_value or "")
    return "2023" if "2023" in s else "2006"


def validate_frame_args(args):
    """Обязательные поля штампа: масштаб, номер листа, число листов, реквизиты."""
    scale = (args.scale or "").strip()
    if not scale:
        raise ValueError("--scale (масштаб) обязателен (для схем/чертежей обычно 1:1)")
    if not SCALE_RE.match(scale):
        raise ValueError("--scale должен быть вида 1:1, 2:1, 1:2 (получено %r)" % scale)
    args.scale = scale

    # Не выдумывать реквизиты за пользователя: без них скрипт останавливается,
    # пока агент не спросит данные (или пользователь явно разрешит пустые поля).
    if args.form == "1" and not getattr(args, "allow_empty_fields", False):
        def has_text(v):
            if isinstance(v, (list, tuple)):
                return any(str(x).strip() for x in v)
            return bool(str(v or "").strip())

        required = [
            ("designation", "обозначение документа (графа 2)"),
            ("title", "наименование (графа 1)"),
            ("org", "организация (графа 9)"),
            ("razrab", "ФИО разработавшего (графы 10–11)"),
        ]
        missing = [label for attr, label in required if not has_text(getattr(args, attr, ""))]
        if missing:
            raise ValueError(
                "не заполнены обязательные поля штампа: %s — спросите данные у пользователя "
                "(не придумывайте ФИО/организацию); если поля должны остаться пустыми по решению "
                "пользователя, передайте --allow-empty-fields" % "; ".join(missing))

    def parse_int(raw, name):
        try:
            val = int(str(raw).strip())
        except (TypeError, ValueError):
            raise ValueError("%s должен быть целым числом (получено %r)" % (name, raw))
        if val < 1:
            raise ValueError("%s должен быть >= 1" % name)
        return val

    raw_sheet = str(args.sheet or "").strip()
    raw_total = str(args.total_sheets or "").strip()
    edition = frame_edition(args.gost)
    if args.form == "1":
        if edition == "2023":
            # ГОСТ Р 2.104-2023: «Лист» можно не заполнять для однолистового;
            # «Листов» обязательно для странично-ориентированных КД (1/1 — норма).
            if not raw_sheet and not raw_total:
                args.sheet = "1"
                args.total_sheets = "1"
            elif not raw_sheet and raw_total:
                total = parse_int(raw_total, "--total-sheets")
                args.sheet = "1"
                args.total_sheets = str(total)
            elif raw_sheet and not raw_total:
                sheet = parse_int(raw_sheet, "--sheet")
                if sheet > 1:
                    raise ValueError("--sheet %d без --total-sheets: укажите общее число листов "
                                     "(--total-sheets) по ГОСТ Р 2.104-2023" % sheet)
                args.sheet = "1"
                args.total_sheets = "1"
            else:
                sheet = parse_int(raw_sheet, "--sheet")
                total = parse_int(raw_total, "--total-sheets")
                if sheet > total:
                    raise ValueError("--sheet (%d) не может быть больше --total-sheets (%d)" % (sheet, total))
                if sheet != 1:
                    raise ValueError("для формы 1 (первый лист) --sheet должен быть 1 (получено %d)" % sheet)
                args.sheet = str(sheet)
                args.total_sheets = str(total)
        else:
            # ГОСТ 2.104-2006 п. 6.1: на однолистовом графу 7 «Лист» не заполняют;
            # графа 8 «Листов» — реквизит «о» (пусто по умолчанию или «1»);
            # для N>1 — «Лист 1» и «Листов N». «1/1» — только отклонение по методичке.
            if not raw_sheet and not raw_total:
                args.sheet = ""
                args.total_sheets = ""
            elif not raw_sheet and raw_total:
                total = parse_int(raw_total, "--total-sheets")
                if total == 1:
                    args.sheet = ""
                    args.total_sheets = ""
                else:
                    args.sheet = "1"
                    args.total_sheets = str(total)
            elif raw_sheet and not raw_total:
                sheet = parse_int(raw_sheet, "--sheet")
                if sheet == 1:
                    print("WARN: для однолистового документа графы «Лист»/«Листов» не заполняются "
                          "(ГОСТ 2.104-2006 п. 6.1)")
                    args.sheet = ""
                    args.total_sheets = ""
                else:
                    raise ValueError("--sheet %d без --total-sheets: укажите общее число листов "
                                     "(--total-sheets)" % sheet)
            else:
                sheet = parse_int(raw_sheet, "--sheet")
                total = parse_int(raw_total, "--total-sheets")
                if sheet > total:
                    raise ValueError("--sheet (%d) не может быть больше --total-sheets (%d)" % (sheet, total))
                if sheet == 1 and total == 1:
                    print("WARN: «Лист 1 / Листов 1» на однолистовом документе — по ГОСТ 2.104-2006 п. 6.1 "
                          "графы не заполняют; оставляем только как отклонение по методичке")
                elif sheet != 1:
                    raise ValueError("для формы 1 (первый лист) --sheet должен быть 1 (получено %d)" % sheet)
                args.sheet = str(sheet)
                args.total_sheets = str(total)
    else:
        if not raw_sheet:
            raise ValueError("для формы 2а нужен --sheet (номер последующего листа, >= 2)")
        sheet = parse_int(raw_sheet, "--sheet")
        if sheet < 2:
            raise ValueError("для формы 2а --sheet должен быть >= 2 (получено %d)" % sheet)
        args.sheet = str(sheet)
        if raw_total:
            total = parse_int(raw_total, "--total-sheets")
            if sheet > total:
                raise ValueError("--sheet (%d) не может быть больше --total-sheets (%d)" % (sheet, total))
            args.total_sheets = str(total)
        else:
            args.total_sheets = ""
    return args

try:
    from fontTools.ttLib import TTFont
except Exception:  # pragma: no cover
    TTFont = None

K = 100.0 / 25.4          # drawio px (1/100 inch) per mm
THICK = 0.7               # mm, сплошная основная линия (принята по референсу; ГОСТ 2.303: s=0,5..1,4)
THIN = 0.35               # mm, сплошная тонкая линия (s/2 при s=0,7)

FORMATS = {               # mm, portrait (w, h)
    "A4": (210, 297),
    "A3": (297, 420),
    "A2": (420, 594),
    "A1": (594, 841),
    "A0": (841, 1189),
}

# ГОСТ 2.304-81: ряд размеров шрифта h (мм) и соответствующий CSS/draw.io font-size (px/pt).
# capHeight/em берётся из выбранного TTF; fallback — GOST Type BU (1002/1460); 1 px = 0.254 мм.
FONT_ROW_MM = (1.8, 2.5, 3.5, 5.0, 7.0, 10.0, 14.0, 20.0, 28.0, 40.0)
DEFAULT_CAP_RATIO = 1002.0 / 1460.0
PT2PX = 1.0 / 0.72


def font_cap_ratio(font):
    """capHeight/em по контуру глифа «Н» (или OS/2 sCapHeight), не по имени шрифта."""
    try:
        cmap = font.getBestCmap() or {}
        upm = font["head"].unitsPerEm
        glyf = font["glyf"]
        for cp in (0x41D, 0x48):
            gn = cmap.get(cp)
            if gn:
                g = glyf[gn]
                y_max = getattr(g, "yMax", 0) or 0
                ratio = y_max / float(upm)
                if 0.4 <= ratio <= 0.9:
                    return ratio
        cap = getattr(font.get("OS/2"), "sCapHeight", 0) or 0
        if cap and 0.4 <= cap / float(upm) <= 0.9:
            return cap / float(upm)
    except Exception:
        pass
    return DEFAULT_CAP_RATIO


def row_px(h_mm, cap_ratio=DEFAULT_CAP_RATIO):
    return h_mm / (cap_ratio * 0.254)


def row_pt(h_mm, cap_ratio=DEFAULT_CAP_RATIO):
    return row_px(h_mm, cap_ratio) * 0.72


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
        self.cap_ratio = DEFAULT_CAP_RATIO
        if TTFont and font_file and Path(font_file).exists():
            try:
                self.font = TTFont(str(font_file))
                self.cmap = self.font.getBestCmap()
                self.hmtx = self.font["hmtx"]
                self.upm = self.font["head"].unitsPerEm
                self.cap_ratio = font_cap_ratio(self.font)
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
        # 1.15 em на строку: одна строка 12 pt (4.2 мм) влезает в графу 5 мм,
        # две строки 3.5 мм уже не влезают в графу 7 мм.
        total_h = len(lines) * size_mm * 1.15
        return maxw <= avail_w_mm and total_h <= avail_h_mm

    def wrap(self, text, pt, max_w_mm):
        out = []
        for para in str(text).split("\n"):
            words = para.split()
            if not words:
                out.append("")
                continue
            line = words[0]
            for w in words[1:]:
                cand = line + " " + w
                if self.width_mm(cand, pt) <= max_w_mm:
                    line = cand
                else:
                    out.append(line)
                    line = w
            out.append(line)
        return out

    def fit_single(self, text, avail_w_mm, avail_h_mm, allowed_h=(7.0, 5.0, 3.5, 2.5)):
        """Однострочный текст: наибольший кегль ряда ГОСТ, влезающий по ширине/высоте."""
        for h in sorted(allowed_h, reverse=True):
            pt = row_pt(h, self.cap_ratio)
            if self.width_mm(text, pt) <= avail_w_mm and self.fits([text], avail_w_mm, avail_h_mm, pt):
                return pt, h, True
        h = min(allowed_h)
        return row_pt(h, self.cap_ratio), h, False

    def fit_row(self, text, avail_w_mm, avail_h_mm, allowed_h=(5.0, 3.5, 2.5),
                max_lines=None):
        """Подобрать наибольший кегль из ряда ГОСТ 2.304-81, влезающий в графу,
        с переносом по словам. Возвращает (строки, pt, h_mm)."""
        allowed = sorted(allowed_h, reverse=True)
        for h in allowed:
            pt = row_pt(h, self.cap_ratio)
            lines = self.wrap(text, pt, avail_w_mm)
            if max_lines is not None and len(lines) > max_lines:
                continue
            if self.fits(lines, avail_w_mm, avail_h_mm, pt):
                return lines, pt, h
        h = allowed[-1]
        pt = row_pt(h, self.cap_ratio)
        lines = self.wrap(text, pt, avail_w_mm)
        if max_lines is not None and len(lines) > max_lines:
            lines = lines[:max_lines]
        return lines, pt, h


class FrameBuilder:
    def __init__(self, width_mm, height_mm, font_family, metrics, fontstyle=0):
        self.W = width_mm
        self.H = height_mm
        self.ff = font_family
        self.metrics = metrics
        self.fontstyle = fontstyle
        self.cells = []
        self.n = 0

    def _id(self, prefix):
        self.n += 1
        return "%s-%d" % (prefix, self.n)

    def rect(self, x, y, w, h, sw_mm=THICK, dashed=False):
        cid = self._id("rect")
        style = ("rounded=0;whiteSpace=wrap;html=0;fillColor=none;strokeColor=#000000;"
                 "strokeWidth=%s;" % round(sw_mm * K, 3))
        if dashed:
            style += "dashed=1;dashPattern=6 4;"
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
             fontstyle=None, rotation=0):
        if value is None or value == "":
            return
        if fontstyle is None:
            fontstyle = self.fontstyle
        cid = self._id("text")
        style = ("text;html=0;align=%s;verticalAlign=%s;fillColor=none;strokeColor=none;"
                 "whiteSpace=wrap;spacing=0;resizable=0;movable=0;fontFamily=%s;fontSize=%s;"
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


def _strip(fb, metrics, x, top_cells, bottom_cells, H, start_top=5.0):
    """Вертикальные дополнительные графы 19-25 по ГОСТ 2.104 (2006/2023)."""
    w = 12.0

    def cell(y1, y2, label):
        fb.rect(x, y1, w, y2 - y1, THIN)
        pt, _, ok = metrics.fit_single(label, (y2 - y1) - 2.0, w - 1.2, (2.5, 1.8))
        if not ok:
            print("WARN: надпись «%s» не помещается в полосу 12×%g мм" % (label, y2 - y1))
        fb.text_center(label, x + w / 2.0, (y1 + y2) / 2.0, (y2 - y1) - 2.0, w - 1.2, pt,
                       rotation=270)

    if top_cells:
        y1 = start_top
        for label, h in top_cells:
            cell(y1, y1 + h, label)
            y1 += h
    if bottom_cells:
        y = H - 5.0
        for label, h in bottom_cells:
            cell(y - h, y, label)
            y -= h


def build_frame(args):
    validate_frame_args(args)
    w_mm, h_mm = FORMATS[args.format]
    if args.orientation == "landscape":
        w_mm, h_mm = h_mm, w_mm
    metrics = FontMetrics(args.font_file)
    fs_label = row_pt(2.5, metrics.cap_ratio)
    fs_value = row_pt(3.5, metrics.cap_ratio)
    fb = FrameBuilder(w_mm, h_mm, args.font_family, metrics,
                      fontstyle=int(getattr(args, "font_style", 0)))
    edition = frame_edition(args.gost)
    fmt = args.format
    frame_style = getattr(args, "frame_style", "full")
    if frame_style not in ("full", "basic"):
        raise ValueError("frame_style допустим только full или basic (получено %r)" % frame_style)

    # ---- внешняя рамка листа (ГОСТ 2.301-68: поля 20/5/5/5) ----
    fb.rect(20, 5, w_mm - 25, h_mm - 10, THICK)

    # ---- дополнительные графы 26-29/34 (форма 1) или 26 (2а) ----
    # Горизонтально слева сверху (А4 и альбомные форматы >А4) либо вертикально
    # справа сверху (портретные форматы >А4): поворот 180° / 90° (табл. 1, гр. 26).
    vertical_band = args.form == "1" and args.format != "A4" and h_mm > w_mm

    if frame_style == "full":
        # ---- левые дополнительные графы 19-23 (и 24-25 для формы 1) ----
        # На А4 поле 185 мм равно ширине внутренней рамки, поэтому полоса 12 мм
        # размещается в левом поле для подшивки (x=8..20), иначе — у линии рамки.
        strip_x = 8.0 if fmt == "A4" else 20.0
        bottom_cells = [("Инв. № подл.", 25), ("Подп. и дата", 35), ("Взам. инв. №", 25),
                        ("Инв. № дубл.", 25), ("Подп. и дата", 35)]  # 19..23 снизу вверх
        # на форматах >А4 полоса 24-25 начинается под верхней полосой 26-29/34 (y=5+14)
        top_start = 5.0
        if args.form == "1" and fmt != "A4" and not vertical_band:
            top_start = 19.0
        if args.form == "1":
            _strip(fb, metrics, strip_x,
                   [("Перв. примен.", 60), ("Справ. №", 60)],  # 25, 24 сверху вниз
                   bottom_cells, h_mm, top_start)
        else:
            _strip(fb, metrics, strip_x, None, bottom_cells, h_mm)

    if frame_style == "basic":
        # упрощённая форма (по методичке/для рисунка): только графа 26
        band_cells = [("26", 0.0, 0.0, 70.0, 7.0 if args.form == "1" else 14.0, False)]
        if args.form != "1":
            vertical_band = args.format != "A4" and h_mm > w_mm
    elif args.form == "1":
        band_cells = [("26", 0.0, 0.0, 70.0, 7.0, False),
                      ("34", 0.0, 7.0, 70.0, 7.0, True),
                      ("27", 70.0, 0.0, 14.0, 14.0, False),
                      ("28", 84.0, 0.0, 53.0, 7.0, True),
                      ("29", 84.0, 7.0, 53.0, 7.0, True)]
    else:
        band_cells = [("26", 0.0, 0.0, 70.0, 14.0, False)]
        vertical_band = args.format != "A4" and h_mm > w_mm

    def band_rect(u, v, cu, cv):
        if not vertical_band:
            return 20.0 + u, 5.0 + v, cu, cv
        # поворот на 90° по часовой стрелке: полоса 14×137 (или 14×70) у правого верхнего угла
        bx = w_mm - 5.0 - 14.0
        return bx + (14.0 - (v + cv)), 5.0 + u, cv, cu

    for name, u, v, cu, cv, dashed in band_cells:
        rx, ry, rw, rh = band_rect(u, v, cu, cv)
        if name == "26":
            fb.rect(rx, ry, rw, rh, THICK)
        else:
            fb.rect(rx, ry, rw, rh, THIN, dashed=dashed)

    # ---- основная надпись ----
    x0 = w_mm - 5.0 - 185.0
    if args.form == "1":
        # Форма 1: строка 31/32 (5 мм) внизу, основная надпись 185×55 над ней,
        # строка 30 (8 мм, пунктир) сверху; высоты 15+25+15 = 55.
        row_bottom_y = h_mm - 10.0
        y0 = row_bottom_y - 55.0
        fb.rect(x0, y0, 185, 55, THICK)
        # строка 30 (индекс заказчика, пунктир) — только в полной форме
        if frame_style == "full":
            fb.rect(x0 + 65, y0 - 8.0, 120.0, 8.0, THIN, dashed=True)
        # строка 31/32 (копировал / формат)
        fb.line(x0, row_bottom_y, x0 + 185, row_bottom_y, THICK)
        fb.line(x0, row_bottom_y, x0, h_mm - 5.0, THICK)
        fb.line(x0 + 185, row_bottom_y, x0 + 185, h_mm - 5.0, THICK)
        fb.cell_text("Копировал", x0, row_bottom_y, x0 + 135, h_mm - 5.0, fs_label)
        fb.cell_text("Формат %s" % fmt, x0 + 135, row_bottom_y, x0 + 185, h_mm - 5.0, fs_label)

        # основной блок: слева 65, середина 70, справа 50
        fb.line(x0 + 65, y0, x0 + 65, y0 + 55, THICK)
        fb.line(x0, y0 + 20, x0 + 65, y0 + 20, THICK)
        fb.line(x0, y0 + 25, x0 + 65, y0 + 25, THICK)
        for dx in (7, 17, 40, 55):
            y2 = y0 + 25 if dx == 7 else y0 + 55
            fb.line(x0 + dx, y0, x0 + dx, y2, THICK)
        for dy in (5, 10, 15, 30, 35, 40, 45, 50):
            fb.line(x0, y0 + dy, x0 + 65, y0 + dy, THIN)
        # правый блок 50 мм (лит./масса/масштаб, лист/листов, организация)
        fb.line(x0 + 135, y0 + 15, x0 + 135, y0 + 55, THICK)
        fb.line(x0 + 150, y0 + 15, x0 + 150, y0 + 35, THICK)
        fb.line(x0 + 167, y0 + 15, x0 + 167, y0 + 35, THICK)
        fb.line(x0 + 135, y0 + 35, x0 + 185, y0 + 35, THICK)
        fb.line(x0 + 155, y0 + 35, x0 + 155, y0 + 40, THICK)
        fb.line(x0 + 65, y0 + 40, x0 + 185, y0 + 40, THICK)
        fb.line(x0 + 135, y0 + 20, x0 + 185, y0 + 20, THIN)
        fb.line(x0 + 140, y0 + 20, x0 + 140, y0 + 35, THIN)
        fb.line(x0 + 145, y0 + 20, x0 + 145, y0 + 35, THIN)
        fb.line(x0 + 65, y0 + 15, x0 + 185, y0 + 15, THICK)
        if edition == "2023":
            # в 2023 обозначение — 110 мм и отдельная графа 35 «Вер.» — 10 мм
            fb.line(x0 + 175, y0, x0 + 175, y0 + 15, THICK)
            fb.line(x0 + 175, y0 + 5, x0 + 185, y0 + 5, THIN)
            fb.cell_text("Вер.", x0 + 175, y0, x0 + 185, y0 + 5, fs_label)
            if getattr(args, "version", ""):
                fb.cell_text(str(args.version), x0 + 175, y0 + 5, x0 + 185, y0 + 15, fs_value)

        fb.cell_text("Изм.", x0, y0 + 20, x0 + 7, y0 + 25, fs_label)
        fb.cell_text("Лист", x0 + 7, y0 + 20, x0 + 17, y0 + 25, fs_label)
        fb.cell_text("№ докум.", x0 + 17, y0 + 20, x0 + 40, y0 + 25, fs_label)
        fb.cell_text("Подп.", x0 + 40, y0 + 20, x0 + 55, y0 + 25, fs_label)
        fb.cell_text("Дата", x0 + 55, y0 + 20, x0 + 65, y0 + 25, fs_label)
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
                pt_r, _, ok_r = metrics.fit_single(role, 16.2, 4.9, (2.5, 1.8))
                if not ok_r:
                    print("WARN: должность «%s» не помещается в графу 17 мм" % role)
                fb.cell_text(role, x0, y0 + dy1, x0 + 17, y0 + dy2, pt_r, align="left", pad_left=0.8)
            if name:
                pt_n, _, ok_n = metrics.fit_single(str(name), 21.4, 4.9, (2.5, 1.8))
                if not ok_n:
                    print("WARN: ФИО «%s» не помещается в графу 23 мм — сократите или используйте инициалы" % name)
                fb.cell_text(str(name), x0 + 17, y0 + dy1, x0 + 40, y0 + dy2, pt_n,
                             align="left", pad_left=0.8)
        des_full = args.designation or ""
        des_w = 110.0 if edition == "2023" else 120.0
        pt, _, ok_d = metrics.fit_single(des_full, des_w - 4.0, 13.0, (7.0, 5.0, 3.5, 2.5))
        if des_full and not ok_d:
            print("WARN: обозначение не помещается в графу %dx15 даже при минимальном кегле 2,5 мм" % des_w)
        fb.cell_text(des_full, x0 + 65, y0, x0 + 65 + des_w, y0 + 15, pt)
        title_text = "\n".join(str(t) for t in (args.title or []))
        title_lines, pt_t, _ = metrics.fit_row(title_text, 70 - 3.2, 25 - 2.0,
                                                allowed_h=(5.0, 3.5, 2.5), max_lines=3)
        if title_text.strip() and not metrics.fits(title_lines, 70 - 3.2, 25 - 2.0, pt_t):
            print("WARN: наименование не помещается в графу 70x25 даже при минимальном кегле 2,5 мм — сократи текст")
        if title_text.strip():
            pitch = pt_t * 25.4 / 72.0
            cy = y0 + 15 + 12.5
            for i, line in enumerate(title_lines):
                c = cy + (i - (len(title_lines) - 1) / 2.0) * pitch
                fb.text_center(line, x0 + 65 + 35, c, 70 - 2.0, 6.0, pt_t)
        fb.cell_text("Лит.", x0 + 135, y0 + 15, x0 + 150, y0 + 20, fs_label)
        fb.cell_text("Масса", x0 + 150, y0 + 15, x0 + 167, y0 + 20, fs_label)
        fb.cell_text("Масштаб", x0 + 167, y0 + 15, x0 + 185, y0 + 20, fs_label)
        if args.litera:
            fb.cell_text(args.litera, x0 + 135, y0 + 20, x0 + 140, y0 + 35, fs_value)
        if args.mass:
            fb.cell_text(args.mass, x0 + 150, y0 + 20, x0 + 167, y0 + 35, fs_value)
        if args.scale:
            fb.cell_text(args.scale, x0 + 167, y0 + 20, x0 + 185, y0 + 35, fs_value)
        fb.cell_text("Лист", x0 + 135, y0 + 35, x0 + 145, y0 + 40, fs_label, align="left", pad_left=0.8)
        if args.sheet:
            fb.cell_text(str(args.sheet), x0 + 145, y0 + 35, x0 + 155, y0 + 40, fs_label)
        fb.cell_text("Листов", x0 + 155, y0 + 35, x0 + 168, y0 + 40, fs_label, align="left", pad_left=0.8)
        if args.total_sheets:
            fb.cell_text(str(args.total_sheets), x0 + 168, y0 + 35, x0 + 185, y0 + 40, fs_label)
        org_text = "\n".join(str(o) for o in (args.org or []))
        if org_text.strip():
            org_lines, pt_org, _ = metrics.fit_row(org_text, 48.0, 13.0,
                                                   allowed_h=(5.0, 3.5, 2.5), max_lines=3)
            if not metrics.fits(org_lines, 48.0, 13.0, pt_org):
                print("WARN: организация не помещается в графу 50x15 даже при минимальном кегле 2,5 мм — сократи текст")
            pitch = pt_org * 25.4 / 72.0
            cy = y0 + 40 + 7.5
            for i, line in enumerate(org_lines):
                c = cy + (i - (len(org_lines) - 1) / 2.0) * pitch
                fb.text_center(line, x0 + 135 + 25, c, 50 - 2.0, 6.5, pt_org)

    elif args.form == "2a":
        # Форма 2а: основная надпись 185×15 и строка 31/32 (5 мм) под ней.
        row_bottom_y = h_mm - 10.0
        y0 = row_bottom_y - 15.0
        fb.rect(x0, y0, 185, 15, THICK)
        fb.line(x0, row_bottom_y, x0 + 185, row_bottom_y, THICK)
        fb.line(x0, row_bottom_y, x0, h_mm - 5.0, THICK)
        fb.line(x0 + 185, row_bottom_y, x0 + 185, h_mm - 5.0, THICK)
        fb.cell_text("Копировал", x0, row_bottom_y, x0 + 135, h_mm - 5.0, fs_label)
        fb.cell_text("Формат %s" % fmt, x0 + 135, row_bottom_y, x0 + 185, h_mm - 5.0, fs_label)
        right_x = 165.0 if edition == "2023" else 175.0
        for dx in (7, 17, 40, 55, 65):
            fb.line(x0 + dx, y0, x0 + dx, y0 + 15, THICK)
        fb.line(x0 + right_x, y0, x0 + right_x, y0 + 15, THICK)
        fb.line(x0 + 175, y0, x0 + 175, y0 + 15, THICK)
        fb.line(x0 + 185, y0, x0 + 185, y0 + 15, THICK)
        fb.line(x0, y0 + 5, x0 + 65, y0 + 5, THIN)
        fb.line(x0, y0 + 10, x0 + 65, y0 + 10, THICK)
        if edition == "2023":
            fb.line(x0 + 165, y0 + 5, x0 + 175, y0 + 5, THICK)
            fb.cell_text("Вер.", x0 + 165, y0, x0 + 175, y0 + 5, fs_label)
            if getattr(args, "version", ""):
                fb.cell_text(str(args.version), x0 + 165, y0 + 5, x0 + 175, y0 + 15, fs_value)
        fb.line(x0 + 175, y0 + 5, x0 + 185, y0 + 5, THICK)
        fb.cell_text("Изм.", x0, y0 + 10, x0 + 7, y0 + 15, fs_label)
        fb.cell_text("Лист", x0 + 7, y0 + 10, x0 + 17, y0 + 15, fs_label)
        fb.cell_text("№ докум.", x0 + 17, y0 + 10, x0 + 40, y0 + 15, fs_label)
        fb.cell_text("Подп.", x0 + 40, y0 + 10, x0 + 55, y0 + 15, fs_label)
        fb.cell_text("Дата", x0 + 55, y0 + 10, x0 + 65, y0 + 15, fs_label)
        des_full = args.designation or ""
        des_w = 100.0 if edition == "2023" else 110.0
        pt, _, ok_d = metrics.fit_single(des_full, des_w - 4.0, 13.0, (7.0, 5.0, 3.5, 2.5))
        if des_full and not ok_d:
            print("WARN: обозначение не помещается в графу %dx15 даже при минимальном кегле 2,5 мм" % des_w)
        fb.cell_text(des_full, x0 + 65, y0, x0 + 65 + des_w, y0 + 15, pt)
        fb.cell_text("Лист", x0 + 175, y0, x0 + 185, y0 + 5, fs_label)
        if args.sheet:
            fb.cell_text(str(args.sheet), x0 + 175, y0 + 5, x0 + 185, y0 + 15, fs_value)

    # ---- графа 26: обозначение, повёрнутое на 180° (или 90° для портрета >А4) ----
    des_full = args.designation or ""
    band_h = 7.0 if args.form == "1" else 14.0
    text26 = des_full
    if args.designation_line2 and des_full:
        if args.form == "1" and band_h < 10.0:
            print("WARN: графа 26 формы 1 имеет высоту 7 мм — вторая строка не используется, "
                  "обозначение размещается одной строкой")
            text26 = des_full + " " + args.designation_line2
        else:
            text26 = des_full + "\n" + args.designation_line2
    elif args.designation_line2 and not des_full:
        print("WARN: --designation-line2 задан при пустом --designation — игнорируется")
    if text26.strip():
        if vertical_band:
            if args.form == "1":
                cx, cy = w_mm - 5.0 - 7.0 / 2.0, 5.0 + 70.0 / 2.0
            else:
                cx, cy = w_mm - 5.0 - 14.0 / 2.0, 5.0 + 35.0
            rot = 90
        else:
            cx, cy = 20.0 + 35.0, 5.0 + band_h / 2.0
            rot = 180
        if args.form == "1":
            allowed, max_lines, avail_h = (3.5, 2.5, 1.8), 1, 6.4
        else:
            allowed, max_lines, avail_h = (5.0, 3.5, 2.5, 1.8), 2, 13.4
        lines, pt, _ = metrics.fit_row(text26, 66.0, avail_h, allowed_h=allowed,
                                       max_lines=max_lines)
        if not metrics.fits(lines, 66.0, avail_h, pt):
            print("WARN: обозначение в графе 26 не помещается в 66×%g мм даже при минимальном кегле — сократите текст" % band_h)
        # одна многострочная ячейка: строки не наезжают друг на друга и не выходят за рамку
        fb.text_center("\n".join(lines), cx, cy, 66.0, band_h, pt, rotation=rot)

    return fb, w_mm, h_mm


def write_drawio(fb, w_mm, h_mm, out_path, diagram_name, gost="", frame_style="full"):
    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "type": "device", "compressed": "false"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": "gost-frame", "name": diagram_name})
    model = ET.SubElement(diagram, "mxGraphModel", {
        "dx": "1200", "dy": "800", "grid": "1", "gridSize": "10", "guides": "1",
        "tooltips": "1", "connect": "1", "arrows": "1", "fold": "1", "page": "1",
        "pageScale": "1", "pageWidth": "%.2f" % mm(w_mm), "pageHeight": "%.2f" % mm(h_mm),
        "background": "#FFFFFF", "math": "0", "shadow": "0",
        "gost": str(gost or "ГОСТ Р 2.104-2023"),
        "frameStyle": str(frame_style),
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


def run_manifest(manifest_path, outdir_override, default_font_file):
    """Пакетная генерация набора листов: Лист 1..N из N, форма 1 на первом, 2а на остальных."""
    mpath = Path(manifest_path)
    data = json.loads(mpath.read_text(encoding="utf-8"))
    defaults = dict(data.get("defaults") or {})
    sheets = data.get("sheets")
    if not isinstance(sheets, list) or not sheets:
        raise ValueError("в манифесте нужен непустой массив sheets")
    outdir = Path(outdir_override or data.get("outdir") or "gost_result")
    outdir.mkdir(parents=True, exist_ok=True)
    total = len(sheets)
    created = []
    for idx, sheet in enumerate(sheets):
        if not isinstance(sheet, dict):
            raise ValueError("sheets[%d] должен быть объектом" % idx)
        cfg = dict(defaults)
        cfg.update(sheet)
        title = cfg.get("title", [])
        if isinstance(title, str):
            title = [title]
        org = cfg.get("org", [])
        if isinstance(org, str):
            org = [org]
        ns = argparse.Namespace(
            format=cfg.get("format", "A3"),
            orientation=cfg.get("orientation", "landscape"),
            gost=cfg.get("gost", "ГОСТ Р 2.104-2023"),
            form=str(cfg.get("form", "1" if idx == 0 else "2a")),
            designation=cfg.get("designation", ""),
            designation_line2=cfg.get("designation_line2", ""),
            title=title,
            razrab=cfg.get("razrab", ""),
            prov=cfg.get("prov", ""),
            tcontrol=cfg.get("tcontrol", ""),
            ncontrol=cfg.get("ncontrol", ""),
            utv=cfg.get("utv", ""),
            litera=cfg.get("litera", ""),
            mass=cfg.get("mass", ""),
            scale=cfg.get("scale", "1:1"),
            version=cfg.get("version", ""),
            sheet=(str(idx + 1) if total > 1 else ""),
            total_sheets=(str(total) if total > 1 else ""),
            org=org,
            font_family=cfg.get("font_family", "GOST Type BU"),
            font_file=cfg.get("font_file") or resolve_font_file(
                cfg.get("font_family", "GOST Type BU"), int(cfg.get("font_style", 0)),
                default_font_file.parent, default_font_file),
            allow_empty_fields=bool(cfg.get("allow_empty_fields", False)),
            frame_style=cfg.get("frame_style", cfg.get("style", "full")),
            font_style=int(cfg.get("font_style", 0)),
        )
        validate_frame_args(ns)
        fb, w_mm, h_mm = build_frame(ns)
        name = "Рамка %s %s форма %s" % (ns.format, "ландшафт" if ns.orientation == "landscape" else "портрет", ns.form)
        out_name = cfg.get("filename") or ("sheet-%02d.drawio" % (idx + 1))
        out_path = outdir / out_name
        write_drawio(fb, w_mm, h_mm, out_path, name, ns.gost, ns.frame_style)
        created.append(str(out_path))
        print("Created: %s (лист %d из %d, форма %s)" % (out_path, idx + 1, total, ns.form))
    return created


FONT_MAP = {
    ("GOST Type BU", 0): "GOST_BU.TTF",
    ("GOST Type BU", 2): "GOST_BU.TTF",
    ("ГОСТ тип А", 0): "ГОСТ тип А.ttf",
    ("ГОСТ тип А", 2): "ГОСТ тип А наклонный.ttf",
    ("ГОСТ тип В", 0): "ГОСТ тип В.ttf",
    ("ГОСТ тип В", 2): "ГОСТ тип В наклонный.ttf",
    ("GOST type A", 0): "GOST.TTF",
    ("GOST type B", 0): "GOST_0.TTF",
    ("GOST type A", 2): "GOST.TTF",
    ("GOST type B", 2): "GOST_0.TTF",
}


def resolve_font_file(family, style, font_dir, default_file):
    fn = FONT_MAP.get((family, int(style))) or FONT_MAP.get((family, 0))
    if fn and (font_dir / fn).exists():
        return str(font_dir / fn)
    return str(default_file)


def main():
    here = Path(__file__).resolve().parent
    default_font_file = here.parent / "assets" / "font" / "GOST_BU.TTF"
    p = argparse.ArgumentParser(description="Generate GOST 2.104-2006 engineering frame as Draw.io file")
    p.add_argument("--format", choices=sorted(FORMATS), default="A4")
    p.add_argument("--orientation", choices=["portrait", "landscape"], default="portrait")
    p.add_argument("--gost", default="ГОСТ Р 2.104-2023")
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
    p.add_argument("--scale", default="1:1", help="масштаб (обязателен для формы 1, по умолчанию 1:1)")
    p.add_argument("--version", default="", help="номер версии документа для графы 35 «Вер.» (2023)")
    p.add_argument("--sheet", default="", help="номер листа; для формы 1 по умолчанию зависит от редакции, для 2а обязателен (≥2)")
    p.add_argument("--total-sheets", default="", help="всего листов; для формы 1 по умолчанию зависит от редакции")
    p.add_argument("--org", action="append", default=[], help="строка организации; можно повторять")
    p.add_argument("--font-family", default="GOST Type BU",
                   help="семейство из assets/font/README.md (по умолчанию GOST Type BU; "
                        "ГОСТ тип А, ГОСТ тип В, GOST type A/B)")
    p.add_argument("--font-style", choices=[0, 2], type=int, default=0,
                   help="fontStyle в draw.io: 0 — прямое; 2 — наклонное (реальный italic-файл "
                        "для ГОСТ тип А/В; для остальных — синтетический, только по согласию)")
    p.add_argument("--font-file", default=str(default_font_file),
                   help="TTF для расчёта метрик текста; для нестандартного семейства укажите TTF из assets/font")
    p.add_argument("--allow-empty-fields", action="store_true",
                   help="осознанно разрешить пустые обозначение/наименование/организацию/Разраб. (только по решению пользователя)")
    p.add_argument("--frame-style", choices=["full", "basic"], default="full",
                   help="full — полная форма по приложению Б (19–25, 26–29/34, 30, 31/32); "
                        "basic — упрощённая (ядро + 31/32 + только графа 26), по методичке")
    p.add_argument("--output", default="", help="куда сохранить один .drawio (обязателен без --manifest)")
    p.add_argument("--manifest", default="", help="JSON-манифест набора листов (пакетный режим)")
    p.add_argument("--outdir", default="", help="папка результатов для --manifest")
    try:
        args = p.parse_args()
        if args.manifest:
            run_manifest(args.manifest, args.outdir, default_font_file)
            return
        if not args.output:
            p.error("нужен --output или --manifest")
        if args.font_file == str(default_font_file):
            args.font_file = resolve_font_file(args.font_family, args.font_style,
                                               default_font_file.parent, default_font_file)
        if "2.104" not in args.gost.replace("ГОСТ", "").replace(" ", ""):
            print("Внимание: скрипт реализует геометрию ГОСТ 2.104-2006 / ГОСТ Р 2.104-2023. "
                  "Для другого ГОСТа сверь размеры по открытому источнику (docs.cntd.ru, rags.ru, "
                  "vsegost.com, opengost.ru).")
        validate_frame_args(args)
        fb, w_mm, h_mm = build_frame(args)
        name = "Рамка %s %s форма %s" % (args.format, "ландшафт" if args.orientation == "landscape" else "портрет", args.form)
        write_drawio(fb, w_mm, h_mm, args.output, name, args.gost, args.frame_style)
        print("Created:", args.output)
        print("Page: %.1f x %.1f mm; layers: Рамка / Содержимое; font: %s" % (w_mm, h_mm, args.font_family))
    except ValueError as exc:
        print("ОШИБКА: %s" % exc, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
