#!/usr/bin/env python3
"""Валидатор Draw.io схем/блок-схем/чертежей на соответствие базовым требованиям ГОСТ
и анти-«ИИ-слоп» правилам скилла gost-drawings.

Пример:
  python -B check_drawio.py "gost_result/Draw.io/block.drawio" --kind block --standalone
Код возврата 1, если есть ошибки; 0 — если только предупреждения/чисто.
"""
import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

K = 100.0 / 25.4
FORMATS_MM = {"A5": (148, 210), "A4": (210, 297), "A3": (297, 420),
              "A2": (420, 594), "A1": (594, 841), "A0": (841, 1189)}
DEFAULT_FONT = "OpenGOST type B"
LIGHT_GRAYS = (255, 242, 237, 252, 230, 245, 250, 255)


def mm(px):
    return float(px) * 0.254


def parse_style(style):
    out = {}
    for part in (style or "").split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
        else:
            out[part] = True
    return out


NAMED_COLORS = {
    "white": (255, 255, 255), "black": (0, 0, 0), "gray": (128, 128, 128),
    "grey": (128, 128, 128), "lightgray": (211, 211, 211), "lightgrey": (211, 211, 211),
    "darkgray": (169, 169, 169), "darkgrey": (169, 169, 169), "silver": (192, 192, 192),
    "red": (255, 0, 0), "green": (0, 128, 0), "blue": (0, 0, 255), "yellow": (255, 255, 0),
    "orange": (255, 165, 0), "purple": (128, 0, 128), "pink": (255, 192, 203),
    "cyan": (0, 255, 255), "magenta": (255, 0, 255), "brown": (165, 42, 42),
}


def color_rgb(c):
    if c is None:
        return None
    c = str(c).strip()
    low = c.lower()
    if low in ("none", "default", "transparent"):
        return None
    if low in NAMED_COLORS:
        return NAMED_COLORS[low]
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*[\d.]+)?\s*\)$", low)
    if m:
        try:
            return tuple(int(m.group(i)) for i in (1, 2, 3))
        except ValueError:
            return None
    if c.startswith("#"):
        h = c[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) == 6:
            try:
                return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                return None
    return None


def is_gray(rgb):
    return rgb is None or (max(rgb) - min(rgb) <= 6)


class Validator:
    def __init__(self, path, kind="block", standalone=False, font=DEFAULT_FONT,
                 allow_multiple_ends=False):
        self.path = Path(path)
        self.kind = kind
        self.standalone = standalone
        self.font = font
        self.allow_multiple_ends = allow_multiple_ends
        self.errors = []
        self.warnings = []
        self.info = []

    def err(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warnings.append(msg)

    def load(self):
        try:
            tree = ET.parse(self.path)
        except Exception as exc:
            self.err("не удалось разобрать XML %s: %s" % (self.path, exc))
            return False
        self.root = tree.getroot()
        model = self.root.find(".//mxGraphModel")
        if model is None:
            self.err("в файле нет mxGraphModel (не Draw.io?)")
            return False
        self.model = model
        self.page_w = float(model.get("pageWidth", 0) or 0)
        self.page_h = float(model.get("pageHeight", 0) or 0)
        self.cells = list(model.iter("mxCell"))
        self.by_id = {c.get("id"): c for c in self.cells if c.get("id")}
        self.layers = [c for c in self.cells if c.get("parent") == "0"]
        self.layer_of = {}
        for c in self.cells:
            cid = c.get("id")
            cur = c
            seen = set()
            layer = None
            while cur is not None and cur.get("parent") not in (None, "0"):
                pid = cur.get("parent")
                if pid in seen:
                    break
                seen.add(pid)
                cur = self.by_id.get(pid)
            if cur is not None and cur.get("parent") == "0":
                layer = cur.get("id")
            self.layer_of[cid] = layer
        self.frame_layer_ids = set()
        self.content_layer_ids = set()
        for l in self.layers:
            lid = l.get("id")
            val = (l.get("value") or "").strip().lower()
            if "рамк" in val or "frame" in (lid or "").lower():
                self.frame_layer_ids.add(lid)
            elif "содержим" in val or "content" in (lid or "").lower():
                self.content_layer_ids.add(lid)
        for l in self.layers:
            if l.get("id") not in self.frame_layer_ids and l.get("id") not in self.content_layer_ids:
                self.content_layer_ids.add(l.get("id"))
        if not self.content_layer_ids:
            self.content_layer_ids = {l.get("id") for l in self.layers}
        return True

    def in_layer(self, c, ids):
        return self.layer_of.get(c.get("id")) in ids

    def geometry(self, c):
        g = c.find("mxGeometry")
        if g is None:
            return None, None, None, None
        try:
            x = float(g.get("x", 0) or 0)
            y = float(g.get("y", 0) or 0)
            w = float(g.get("width", 0) or 0)
            h = float(g.get("height", 0) or 0)
        except ValueError:
            return None, None, None, None
        return x, y, w, h

    def runs(self):
        if not self.load():
            return
        self.check_page()
        self.check_fonts()
        self.check_styles()
        self.check_frame()
        if self.kind == "block":
            self.check_block_structure()

    def check_page(self):
        if self.page_w <= 0 or self.page_h <= 0:
            self.err("не заданы pageWidth/pageHeight")
            return
        wmm, hmm = mm(self.page_w), mm(self.page_h)
        if self.standalone or self.frame_layer_ids:
            std = None
            for name, (a, b) in FORMATS_MM.items():
                if (abs(wmm - a) <= 2.0 and abs(hmm - b) <= 2.0) or (abs(wmm - b) <= 2.0 and abs(hmm - a) <= 2.0):
                    std = name
                    break
            if std is None:
                self.err("формат листа %.1f×%.1f мм не стандартный по ГОСТ 2.301-68 "
                         "(А4 210×297, А3 297×420, А2 420×594, А1 594×841, А0 841×1189)" % (wmm, hmm))
            else:
                self.info.append("формат: %s (%.1f×%.1f мм)" % (std, wmm, hmm))
        else:
            self.info.append("лист без рамки: %.1f×%.1f мм" % (wmm, hmm))

    def test_cells(self):
        return [c for c in self.cells if c.get("vertex") == "1" or c.get("edge") == "1"]

    def check_fonts(self):
        for c in self.test_cells():
            value = c.get("value") or ""
            is_text = bool(str(value).strip())
            if not is_text:
                continue
            st = parse_style(c.get("style"))
            is_frame = self.layer_of.get(c.get("id")) in self.frame_layer_ids
            ff = st.get("fontFamily")
            if ff != self.font:
                self.err("элемент %s: шрифт %r, должен быть %r (ГОСТ 2.304-81)"
                         % (c.get("id"), ff, self.font))
            try:
                fs = float(st.get("fontSize", 12))
            except ValueError:
                fs = 12.0
            if is_frame:
                if fs < 6.0:
                    self.err("элемент рамки %s: кегль %s px нечитаем" % (c.get("id"), st.get("fontSize")))
                elif fs < 14.0:
                    self.warn("элемент рамки %s: текст ужат до %s px (проверьте читаемость)" % (c.get("id"), fs))
            elif fs < 16.0:
                self.err("элемент %s: кегль fontSize=%s px слишком мелок — для OpenGOST type B "
                         "h≈2,5 мм соответствует ≈17 px (ГОСТ 2.304-81), меньше 16 px нельзя"
                         % (c.get("id"), st.get("fontSize")))
            elif fs < 16.5:
                self.warn("элемент %s: кегль %s px чуть меньше 17 px (h≈2,5 мм)" % (c.get("id"), fs))
            # эмодзи/пиктограммы
            for ch in str(value):
                o = ord(ch)
                if o >= 0x1F000 or 0x2600 <= o <= 0x27BF:
                    self.err("элемент %s: символ %r похож на эмодзи/иконку — запрещено" % (c.get("id"), ch))
                    break

    def check_styles(self):
        content_widths = set()
        for c in self.test_cells():
            st = parse_style(c.get("style"))
            cid = c.get("id")
            layer = self.layer_of.get(cid)
            is_frame = layer in self.frame_layer_ids
            # запрещённые «слоп»-свойства
            for bad in ("shadow", "glass", "sketch", "comic"):
                if str(st.get(bad, "")).lower() in ("1", "true"):
                    self.err("элемент %s: декоративный стиль %s=%s запрещён (ГОСТ-графика)"
                             % (cid, bad, st.get(bad)))
            grad = st.get("gradientColor")
            if grad and str(grad).lower() not in ("none", ""):
                self.err("элемент %s: градиент gradientColor=%s запрещён" % (cid, grad))
            shape_val = str(st.get("shape", ""))
            if (shape_val == "image" or "image=" in (c.get("style") or "")
                    or shape_val.startswith("mxgraph.") or shape_val.startswith("stencil(")):
                self.err("элемент %s: растровая картинка/стенсил-иконка (%s) запрещена в ГОСТ-графике"
                         % (cid, shape_val or "image"))
            # цвета
            for key, label in (("fillColor", "заливка"), ("strokeColor", "линия"), ("fontColor", "текст")):
                col = st.get(key)
                if col is None:
                    continue
                rgb = color_rgb(col)
                if rgb is None:
                    if str(col).lower() not in ("none", "default", "transparent"):
                        self.err("элемент %s: нераспознанный цвет %s=%s (используйте #RRGGBB или none)"
                                 % (cid, key, col))
                    continue
                if not is_gray(rgb):
                    self.err("элемент %s: %s %s цветная — допустим только монохром (серый/чёрный/белый)"
                             % (cid, label, col))
                if key == "fillColor" and rgb is not None:
                    if min(rgb) < 200:  # тёмная заливка
                        self.err("элемент %s: тёмная заливка %s — текст станет нечитаемым"
                                 % (cid, col))
            # толщина линий
            if c.get("edge") == "1" or (st.get("shape") not in (None, "text") and not is_frame):
                sw = st.get("strokeWidth")
                if sw is not None:
                    try:
                        sw_mm = mm(float(sw))
                    except ValueError:
                        sw_mm = None
                    if sw_mm is not None:
                        if self.kind == "drawing":
                            # ГОСТ 2.303-68: основная s=0,5..1,4 мм, тонкая s/2..s/3
                            if sw_mm < 0.15 or sw_mm > 1.4:
                                self.err("элемент %s: толщина линии %.2f мм вне диапазона линий чертежа "
                                         "(основная 0,5–1,4 мм, тонкая ≥s/3; ГОСТ 2.303-68)" % (cid, sw_mm))
                        elif sw_mm < 0.2 - 0.01 or sw_mm > 1.0 + 0.01:
                            self.err("элемент %s: толщина линии %.2f мм вне 0,2–1,0 мм (ГОСТ 2.701-2008 п. 5.5.1)"
                                     % (cid, sw_mm))
                        elif not is_frame and (sw_mm < 0.28 or sw_mm > 0.45):
                            self.warn("элемент %s: толщина %.2f мм вне рекомендуемых 0,3–0,4 мм" % (cid, sw_mm))
                        if self.kind != "drawing" and not is_frame and st.get("shape") != "text":
                            content_widths.add(round(sw_mm, 3))
        if self.kind != "drawing" and len(content_widths) > 1:
            self.warn("разная толщина линий у элементов схемы (%s мм) — по ГОСТ 2.701-2008 п. 5.4.2–5.4.3 "
                      "толщины однотипных УГО и линий должны быть одинаковыми"
                      % ", ".join(str(x) for x in sorted(content_widths)))

    def check_frame(self):
        if not self.frame_layer_ids and not self.standalone:
            return
        wmm, hmm = mm(self.page_w), mm(self.page_h)
        frame_cells = [c for c in self.cells if self.in_layer(c, self.frame_layer_ids)] if self.frame_layer_ids else self.cells
        has_frame = False
        has_title = False
        has_extra26 = False
        for c in frame_cells:
            if c.get("vertex") != "1":
                continue
            st = parse_style(c.get("style"))
            if st.get("shape") not in (None, "rectangle"):
                continue
            x, y, w, h = self.geometry(c)
            if None in (x, y, w, h):
                continue
            xmm, ymm, wm, hm = mm(x), mm(y), mm(w), mm(h)
            if (abs(xmm - 20) <= 1.5 and abs(ymm - 5) <= 1.5 and
                    abs(wm - (wmm - 25)) <= 2.0 and abs(hm - (hmm - 10)) <= 2.0):
                has_frame = True
            if abs(wm - 185) <= 2.0 and abs(hmm - 5 - hm - ymm) <= 2.0 and abs(xmm - (wmm - 5 - 185)) <= 2.0:
                if abs(hm - 55) <= 2 or abs(hm - 15) <= 2:
                    has_title = True
            if abs(xmm - 20) <= 1.5 and abs(ymm - 5) <= 1.5 and abs(wm - 70) <= 2.0 and abs(hm - 14) <= 2.0:
                has_extra26 = True
        if self.standalone or self.frame_layer_ids:
            if not has_frame:
                self.err("не найдена рамка листа по ГОСТ 2.301/2.104: поля 20/5/5/5 мм "
                         "(координаты 20, 5, %.1f×%.1f мм)" % (wmm - 25, hmm - 10))
            if not has_title:
                self.err("не найдена основная надпись 185×55 или 185×15 мм в правом нижнем углу (ГОСТ 2.104-2006)")
            if has_title and abs(wmm - 297) <= 2 and abs(hmm - 210) <= 2:
                self.warn("лист А4 альбомной ориентации: по ГОСТ 2.104-2006 п. 5.3 основную надпись "
                          "располагают вдоль короткой стороны листа")
        # контент не должен пересекать графу 26 (70×14 мм в левом верхнем углу)
        if has_extra26:
            x0m, y0m = 20.0, 5.0
            x1m, y1m = 90.0, 19.0
            for c in self.cells:
                if c.get("vertex") != "1" or c.get("parent") not in self.content_layer_ids:
                    continue
                x, y, w, h = self.geometry(c)
                if None in (x, y, w, h):
                    continue
                xmm, ymm, wm, hm = mm(x), mm(y), mm(w), mm(h)
                if xmm < x1m and xmm + wm > x0m and ymm < y1m and ymm + hm > y0m:
                    self.err("элемент %s перекрывает графу 26 (70×14 мм в левом верхнем углу листа)" % c.get("id"))
                    break
        if self.standalone:
            if not self.frame_layer_ids:
                self.warn("нет слоя «Рамка» — рекомендуется слои «Рамка» и «Содержимое» (engineering-frame)")
            if not self.content_layer_ids:
                self.warn("нет слоя «Содержимое»")

    def classify_shape(self, c):
        st = parse_style(c.get("style"))
        if "text;" in (c.get("style") or "") or "edgeLabel;" in (c.get("style") or ""):
            return "text"
        shape = st.get("shape", "rectangle")
        rounded = str(st.get("rounded", "0")) in ("1", "true")
        try:
            arc = float(st.get("arcSize", 0) or 0)
        except ValueError:
            arc = 0.0
        if shape == "terminator":
            return "terminator"
        if shape == "rhombus":
            return "decision"
        if shape == "parallelogram":
            return "data"
        if shape == "process":
            return "predefined"
        if shape == "ellipse":
            return "connector"
        if shape == "document":
            return "document"
        if shape in ("rectangle", "rect", ""):
            if rounded and arc >= 40:
                return "terminator"
            if rounded:
                return "rounded_rect"
            return "process"
        return "other:" + shape

    def strip_html(self, s):
        return re.sub(r"<[^>]+>", " ", str(s or "")).strip()

    def check_block_structure(self):
        content_vertices = [c for c in self.cells if c.get("vertex") == "1" and self.in_layer(c, self.content_layer_ids)]
        content_edges = [c for c in self.cells if c.get("edge") == "1" and self.in_layer(c, self.content_layer_ids)]
        shapes = {}
        rects = {}
        for c in content_vertices:
            kind = self.classify_shape(c)
            if kind == "text":
                continue
            if kind == "rounded_rect":
                self.err("элемент %s: скруглённые углы допустимы только у терминатора «Начало/Конец» (стадион), "
                         "не у обычного процесса" % c.get("id"))
                kind = "process"
            elif kind.startswith("other:"):
                self.err("элемент %s: нестандартный символ %s — в блок-схеме по ГОСТ 19.701-90 "
                         "допустимы только терминатор, процесс, решение, данные, предопределённый процесс, "
                         "соединитель (и документ)" % (c.get("id"), kind.split(":", 1)[1]))
            if kind == "connector":
                _, _, w, h = self.geometry(c)
                if w and h and abs(w - h) > 1.0:
                    self.err("элемент %s: соединитель должен быть кругом, а не эллипсом (%.0f×%.0f)"
                             % (c.get("id"), w, h))
            shapes[c.get("id")] = kind
            x, y, w, h = self.geometry(c)
            if None not in (x, y, w, h):
                rects[c.get("id")] = (x, y, w, h)
        starts, ends, connector_counts = [], [], {}
        for c in content_vertices:
            cid = c.get("id")
            kind = shapes.get(cid)
            if kind == "text":
                continue
            text = self.strip_html(c.get("value"))
            low = text.casefold()
            if not text:
                self.warn("элемент %s: пустая надпись у блока" % cid)
            if kind == "terminator":
                if "начало" in low or low == "start":
                    starts.append(cid)
                if "конец" in low or low == "end":
                    ends.append(cid)
            if kind == "connector":
                if not text:
                    self.err("соединитель %s без метки" % cid)
                else:
                    connector_counts[text] = connector_counts.get(text, 0) + 1
        if len(starts) != 1:
            self.err("должен быть ровно один блок «Начало» (найдено %d)" % len(starts))
        if len(ends) == 0:
            self.err("нет блока «Конец»")
        elif len(ends) > 1 and not self.allow_multiple_ends:
            self.err("несколько блоков «Конец» (%d): оставьте один «Конец» и сведите ветви стрелками "
                     "(соединитель — только если стрелку провести нельзя; или --allow-multiple-ends, "
                     "если так требует методичка)" % len(ends))
        for lab, cnt in connector_counts.items():
            if cnt < 2 or cnt % 2 != 0:
                self.err("соединитель «%s» не имеет пары (встречается %d раз)" % (lab, cnt))
        inc = {cid: 0 for cid in shapes}
        out = {cid: [] for cid in shapes}
        for e in content_edges:
            eid = e.get("id")
            s, t = e.get("source"), e.get("target")
            if not s or not t:
                self.err("линия %s не привязана к блокам (нужны source и target)" % eid)
                continue
            if s not in shapes or t not in shapes:
                self.warn("линия %s ссылается на блок вне слоя «Содержимое» или на текст" % eid)
                continue
            inc[t] += 1
            out[s].append(e)
            st = parse_style(e.get("style"))
            if "curved=1" in (e.get("style") or "") or "edgeStyle=entityRelationEdgeStyle" in (e.get("style") or ""):
                self.err("линия %s: криволинейная трассировка запрещена, нужны ортогональные отрезки" % eid)
            if st.get("orthogonal") not in ("1", "true") and "orthogonalEdgeStyle" not in (e.get("style") or ""):
                self.err("линия %s: не задана ортогональная трассировка (orthogonal=1)" % eid)
            arrow = st.get("endArrow", "")
            if not arrow or arrow == "none":
                self.err("линия %s: нет стрелки (endArrow) — направление потока должно быть указано" % eid)
            if not (e.get("value") or "").strip() and shapes.get(s) == "decision":
                self.err("выход из ромба %s (линия %s → %s) без подписи условия («Да»/«Нет»; ГОСТ 19.701-90 п. 4.3.1.2)"
                         % (s, eid, t))
            if (e.get("value") or "").strip():
                # Подпись, лежащая по центру линии (без offset), перекрывает линию и стрелку.
                off = None
                g0 = e.find("mxGeometry")
                if g0 is not None:
                    for pt in g0.findall("mxPoint"):
                        if pt.get("as") == "offset":
                            off = pt
                            break
                try:
                    ox = float(off.get("x", 0) or 0) if off is not None else 0.0
                    oy = float(off.get("y", 0) or 0) if off is not None else 0.0
                except ValueError:
                    ox = oy = 0.0
                if abs(ox) < 1.0 and abs(oy) < 1.0:
                    self.err("линия %s: подпись «%s» лежит на линии без смещения (offset) — "
                             "сдвиньте подпись рядом с линией, чтобы не перекрывать линию/стрелку"
                             % (eid, str(e.get("value")).strip()))
            # ГОСТ 19.701-90 п. 4.2.4: выход справа/снизу, вход слева/сверху
            has_exit = "exitX" in st or "exitY" in st
            has_entry = "entryX" in st or "entryY" in st
            if not has_exit or not has_entry:
                self.warn("линия %s: не заданы точки выхода/входа (exitX/exitY/entryX/entryY) — "
                          "стороны по ГОСТ 19.701-90 п. 4.2.4 и ортогональность не проверены" % eid)
            if has_exit:
                try:
                    ex = float(st.get("exitX", 0.5))
                    ey = float(st.get("exitY", 0.5))
                    if not (abs(ex - 1.0) < 0.01 or abs(ey - 1.0) < 0.01):
                        self.err("линия %s выходит из блока %s сверху/слева — по ГОСТ 19.701-90 п. 4.2.4 "
                                 "выход должен быть справа или снизу" % (eid, s))
                except ValueError:
                    pass
            if has_entry:
                try:
                    nx = float(st.get("entryX", 0.5))
                    ny = float(st.get("entryY", 0.5))
                    if not (abs(nx - 0.0) < 0.01 or abs(ny - 0.0) < 0.01):
                        self.err("линия %s входит в блок %s справа/снизу — по ГОСТ 19.701-90 п. 4.2.4 "
                                 "вход должен быть слева или сверху" % (eid, t))
                except ValueError:
                    pass
            # ортогональность сегментов по фактическим координатам
            if has_exit and has_entry and s in rects and t in rects:
                try:
                    ex, ey = float(st.get("exitX", 0.5)), float(st.get("exitY", 0.5))
                    nx, ny = float(st.get("entryX", 0.5)), float(st.get("entryY", 0.5))
                    sx0, sy0, sw0, sh0 = rects[s]
                    tx0, ty0, tw0, th0 = rects[t]
                    sp = (sx0 + sw0 * ex, sy0 + sh0 * ey)
                    tp = (tx0 + tw0 * nx, ty0 + th0 * ny)
                    wps = []
                    g = e.find("mxGeometry")
                    if g is not None:
                        arr = g.find("Array")
                        if arr is not None:
                            for pt in arr.findall("mxPoint"):
                                try:
                                    wps.append((float(pt.get("x")), float(pt.get("y"))))
                                except (TypeError, ValueError):
                                    pass
                    chain = [sp] + wps + [tp]
                    for a, b in zip(chain, chain[1:]):
                        if abs(b[0] - a[0]) > 0.5 and abs(b[1] - a[1]) > 0.5:
                            self.err("линия %s: диагональный участок (%.1f,%.1f)→(%.1f,%.1f) — "
                                     "нужны только горизонтальные/вертикальные отрезки (ГОСТ 2.701-2008 п. 5.5.2)"
                                     % (eid, a[0], a[1], b[0], b[1]))
                            break
                except ValueError:
                    pass
        for cid, kind in shapes.items():
            if kind == "decision":
                if inc[cid] != 1:
                    self.err("ромб «Решение» %s: вход должен быть один (п. 3.2.2.4), сейчас %d" % (cid, inc[cid]))
                if len(out[cid]) < 2:
                    self.err("ромб «Решение» %s: должно быть минимум два выхода" % cid)
                for e in out[cid]:
                    if not (e.get("value") or "").strip():
                        pass  # уже сообщено выше
        # Читаемость: слишком близкие блоки — стрелка закрывает линию/упирается в блок.
        MIN_LINK_GAP = 28.0   # px (~7 мм)
        REC_LINK_GAP = 40.0   # px (~10 мм)
        checked_pairs = set()
        for e in content_edges:
            s, t = e.get("source"), e.get("target")
            if s not in rects or t not in rects:
                continue
            pair = tuple(sorted((s, t)))
            if pair in checked_pairs:
                continue
            checked_pairs.add(pair)
            sx0, sy0, sw0, sh0 = rects[s]
            tx0, ty0, tw0, th0 = rects[t]
            dx = max(tx0 - (sx0 + sw0), sx0 - (tx0 + tw0), 0.0)
            dy = max(ty0 - (sy0 + sh0), sy0 - (ty0 + th0), 0.0)
            gap = (dx * dx + dy * dy) ** 0.5
            if gap < MIN_LINK_GAP:
                self.err("линия %s (%s→%s): блоки слишком близко, зазор %.0f px ≈ %.1f мм — "
                         "стрелка закрывает линию; раздвиньте блоки (минимум %d px ≈ %.0f мм, "
                         "рекомендуется %d–50 px)" % (e.get("id"), s, t, gap, mm(gap),
                                                         int(MIN_LINK_GAP), mm(MIN_LINK_GAP),
                                                         int(REC_LINK_GAP)))
            elif gap < REC_LINK_GAP:
                self.warn("линия %s (%s→%s): короткая связь, зазор %.0f px ≈ %.1f мм — линия "
                          "за стрелкой почти не видна; рекомендуется %d–50 px"
                          % (e.get("id"), s, t, gap, mm(gap), int(REC_LINK_GAP)))

    def report(self):
        print("Проверка:", self.path, "(вид:", self.kind + (", самостоятельный документ" if self.standalone else ""), ")")
        for i in self.info:
            print("  •", i)
        if self.errors:
            print("ОШИБКИ (%d):" % len(self.errors))
            for e in self.errors:
                print("  ❌", e)
        if self.warnings:
            print("ПРЕДУПРЕЖДЕНИЯ (%d):" % len(self.warnings))
            for w in self.warnings:
                print("  ⚠️", w)
        if not self.errors:
            print("Итог: ошибок нет%s." % (" (есть предупреждения)" if self.warnings else ""))
        else:
            print("Итог: ошибок %d, предупреждений %d." % (len(self.errors), len(self.warnings)))
        return 1 if self.errors else 0


def main():
    p = argparse.ArgumentParser(description="Валидатор Draw.io по ГОСТ / анти-слоп")
    p.add_argument("file", help=".drawio файл")
    p.add_argument("--kind", choices=["block", "scheme", "drawing"], default="block")
    p.add_argument("--standalone", action="store_true", help="самостоятельный документ ЕСКД (рамка обязательна)")
    p.add_argument("--font", default=DEFAULT_FONT, help="допустимое семейство шрифта")
    p.add_argument("--allow-multiple-ends", action="store_true", help="разрешить несколько «Конец»")
    args = p.parse_args()
    v = Validator(args.file, args.kind, args.standalone, args.font, args.allow_multiple_ends)
    v.runs()
    sys.exit(v.report())


if __name__ == "__main__":
    main()
