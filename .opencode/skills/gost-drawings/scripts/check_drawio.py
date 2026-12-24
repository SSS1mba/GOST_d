#!/usr/bin/env python3
"""Валидатор Draw.io схем/блок-схем/чертежей на соответствие базовым требованиям ГОСТ
и анти-«ИИ-слоп» правилам скилла gost-drawings.

Пример:
  python -B check_drawio.py "gost_result/Draw.io/block.drawio" --kind block --standalone
Код возврата 1, если есть ошибки; 0 — если только предупреждения/чисто.
"""
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from drawio_common import load_pages, page_size, parse_style

K = 100.0 / 25.4
FORMATS_MM = {"A5": (148, 210), "A4": (210, 297), "A3": (297, 420),
              "A2": (420, 594), "A1": (594, 841), "A0": (841, 1189)}
DEFAULT_FONT = "GOST Type BU"
DEFAULT_CAP_RATIO = 1002.0 / 1460.0
LIGHT_GRAYS = (255, 242, 237, 252, 230, 245, 250, 255)
# ГОСТ 2.304-81: ряд размеров шрифта h, мм → px по capHeight/em выбранного TTF
FONT_ROW_MM = (1.8, 2.5, 3.5, 5.0, 7.0, 10.0, 14.0, 20.0, 28.0, 40.0)
FONT_FILES = {
    "GOST Type BU": "GOST_BU.TTF",
    "ГОСТ тип А": "ГОСТ тип А.ttf",
    "ГОСТ тип В": "ГОСТ тип В.ttf",
    "GOST type A": "GOST.TTF",
    "GOST type B": "GOST_0.TTF",
}
FONT_ITALIC_FILES = {
    "ГОСТ тип А": "ГОСТ тип А наклонный.ttf",
    "ГОСТ тип В": "ГОСТ тип В наклонный.ttf",
}
_FONT_METRIC_CACHE = {}


def _cap_ratio_from_font(f):
    try:
        cmap = f.getBestCmap() or {}
        upm = f["head"].unitsPerEm
        for cp in (0x41D, 0x48):
            gn = cmap.get(cp)
            if gn:
                y = getattr(f["glyf"][gn], "yMax", 0) or 0
                if 0.4 <= y / float(upm) <= 0.9:
                    return y / float(upm)
        cap = getattr(f.get("OS/2"), "sCapHeight", 0) or 0
        if cap and 0.4 <= cap / float(upm) <= 0.9:
            return cap / float(upm)
    except Exception:
        pass
    return DEFAULT_CAP_RATIO


def _font_filename(family, fstyle="0"):
    if str(fstyle).strip() == "2" and family in FONT_ITALIC_FILES:
        return FONT_ITALIC_FILES[family]
    return FONT_FILES.get(family)


def _font_metrics(family, fstyle="0"):
    """Метрики TTF из assets/font (ширина текста и capHeight/em выбранного шрифта)."""
    key = (family, "2" if (str(fstyle).strip() == "2" and family in FONT_ITALIC_FILES) else "0")
    if key in _FONT_METRIC_CACHE:
        return _FONT_METRIC_CACHE[key]
    fn = _font_filename(family, key[1])
    data = None
    if fn:
        here = Path(__file__).resolve().parent
        cands = [here.parent / "assets" / "font" / fn,
                 here.parent.parent / "engineering-frame" / "assets" / "font" / fn,
                 here.parent.parent / "gost-check" / "assets" / "font" / fn]
        for p in cands:
            if p.exists():
                try:
                    from fontTools.ttLib import TTFont
                    f = TTFont(str(p))
                    data = (f.getBestCmap(), f["hmtx"], f["head"].unitsPerEm,
                            _cap_ratio_from_font(f))
                except Exception:
                    data = None
                break
    _FONT_METRIC_CACHE[key] = data
    return data


def font_cap_ratio(family, fstyle="0"):
    m = _font_metrics(family, fstyle)
    return m[3] if m else DEFAULT_CAP_RATIO


def text_width_px(text, family, fs, fstyle="0"):
    m = _font_metrics(family, fstyle)
    if not m:
        return None
    cmap, hmtx, upm, _cap = m
    adv = 0.0
    for ch in str(text):
        g = cmap.get(ord(ch))
        adv += hmtx[g][0] if g is not None else upm * 0.55
    return adv / upm * fs


def mm(px):
    return float(px) * 0.254


def font_size_in_row(fs, cap_ratio=DEFAULT_CAP_RATIO):
    for h in FONT_ROW_MM:
        a = h / (cap_ratio * 0.254)
        tol = 0.8 if a < 50 else 2.0
        if abs(fs - a) <= tol:
            return h, a
    return None, None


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
                 allow_multiple_ends=False, gost_edition="auto", fail_on="any",
                 allow_synthetic_italic=False):
        self.path = Path(path)
        self.kind = kind
        self.standalone = standalone
        self.font = font
        self.allow_multiple_ends = allow_multiple_ends
        self.requested_edition = gost_edition
        self.fail_on = fail_on
        self.allow_synthetic_italic = allow_synthetic_italic
        self.gost_edition = ""
        self._edition_warned = False
        self.errors = []
        self.warnings = []
        self.info = []
        self._err_meta = []
        self._warn_meta = []

    def err(self, msg, cat="gost", code=None):
        self.errors.append(msg)
        self._err_meta.append((cat, code))

    def warn(self, msg, cat="style", code=None):
        self.warnings.append(msg)
        self._warn_meta.append((cat, code))

    def _load_model(self, model):
        self.model = model
        self.page_w, self.page_h = page_size(model)
        attr = (model.get("gost") or model.get("gostEdition") or "").strip()
        if self.requested_edition in ("2006", "2023"):
            self.gost_edition = self.requested_edition
        elif attr:
            self.gost_edition = "2023" if "2023" in attr else ("2006" if "2006" in attr else "")
        else:
            self.gost_edition = ""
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
        self._title_segs_key = None
        self.detect_frame_geometry()

    # --- геометрия с учётом вложенности (группы/контейнеры/swimlane) ---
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
        if c.get("vertex") == "1" or c.get("edge") == "1":
            pid = c.get("parent")
            seen = set()
            while pid and pid not in ("0", "1") and pid not in seen:
                seen.add(pid)
                parent = self.by_id.get(pid)
                if parent is None or parent.get("vertex") != "1":
                    break
                pg = parent.find("mxGeometry")
                if pg is not None:
                    try:
                        x += float(pg.get("x", 0) or 0)
                        y += float(pg.get("y", 0) or 0)
                    except ValueError:
                        pass
                pid = parent.get("parent")
        return x, y, w, h

    def in_layer(self, c, ids):
        return self.layer_of.get(c.get("id")) in ids

    def is_frame(self, c):
        cid = c.get("id")
        return (self.layer_of.get(cid) in self.frame_layer_ids
                or cid in getattr(self, "frame_geom_ids", set()))

    def detect_frame_geometry(self):
        """Найти рамку/штамп/доп. графы по геометрии, а не только по имени слоя."""
        self.frame_geom_ids = set()
        self.detected = {"has_frame": False, "has_title": False, "has_extra26": False,
                         "title_h": 0.0, "title_rect": None, "extra_rect": None,
                         "title_bottom_mm": None}
        if self.page_w <= 0 or self.page_h <= 0:
            return
        wmm, hmm = mm(self.page_w), mm(self.page_h)
        title_rect = extra_rect = None
        title_h = 0.0
        ids = set()
        band_parts = []
        for c in self.cells:
            if c.get("vertex") != "1":
                continue
            st = parse_style(c.get("style") or "")
            if st.get("shape") not in (None, "rectangle"):
                continue
            x, y, w, h = self.geometry(c)
            if None in (x, y, w, h):
                continue
            xmm, ymm, wm, hm = mm(x), mm(y), mm(w), mm(h)
            if (abs(xmm - 20) <= 1.5 and abs(ymm - 5) <= 1.5
                    and abs(wm - (wmm - 25)) <= 2.0 and abs(hm - (hmm - 10)) <= 2.0):
                self.detected["has_frame"] = True
                ids.add(c.get("id"))
            if (abs(wm - 185) <= 2.0 and abs(xmm - (wmm - 5 - 185)) <= 2.0
                    and (abs(hm - 55) <= 2 or abs(hm - 15) <= 2)
                    and (abs(hmm - 5 - hm - ymm) <= 2.0 or abs(hmm - 10 - hm - ymm) <= 2.0)):
                self.detected["has_title"] = True
                title_h = hm
                title_rect = (x, y, w, h)
                self.detected["title_bottom_mm"] = ymm + hm
                ids.add(c.get("id"))
            fill = str(st.get("fillColor", "")).lower()
            frame_like = fill in ("none", "transparent", "") and (st.get("shape") in (None, "rectangle"))
            h_part = (frame_like and xmm >= 18.5 and xmm - 20.0 <= 140.0 and xmm + wm <= 159.0
                      and ymm >= 3.5 and ymm + hm <= 21.0 and
                      ((abs(wm - 70) <= 2 and (abs(hm - 7) <= 2 or abs(hm - 14) <= 2)) or
                       (abs(wm - 14) <= 2 and abs(hm - 14) <= 2) or
                       (abs(wm - 53) <= 2 and abs(hm - 7) <= 2)))
            v_part = (frame_like and abs(ymm - 5) <= 1.5 and
                      (abs(xmm - (wmm - 5 - 7)) <= 2 and abs(wm - 7) <= 2 and abs(hm - 70) <= 2) or
                      frame_like and abs(ymm - 5) <= 1.5 and
                      (abs(xmm - (wmm - 5 - 14)) <= 2 and abs(wm - 14) <= 2 and abs(hm - 70) <= 2) or
                      frame_like and ymm >= 3.5 and ymm + hm <= 143.0 and
                      xmm >= wmm - 5 - 14 - 2 and xmm + wm <= wmm - 5 + 2 and
                      ((abs(wm - 14) <= 2 and (abs(hm - 14) <= 2 or abs(hm - 137) <= 2)) or
                       (abs(wm - 7) <= 2 and abs(hm - 53) <= 2)))
            if h_part or v_part:
                band_parts.append((x, y, w, h, c.get("id")))
        if band_parts and title_rect:
            self.detected["has_extra26"] = True
            bx0 = min(p[0] for p in band_parts)
            by0 = min(p[1] for p in band_parts)
            bx1 = max(p[0] + p[2] for p in band_parts)
            by1 = max(p[1] + p[3] for p in band_parts)
            extra_rect = (bx0, by0, bx1 - bx0, by1 - by0)
            for p in band_parts:
                ids.add(p[4])
        self.detected["title_h"] = title_h
        self.detected["title_rect"] = title_rect
        self.detected["extra_rect"] = extra_rect
        # Области рамки для однослойных файлов (без именованного слоя «Рамка»).
        zones = []
        if title_rect:
            zones.append(title_rect)
            x0, y0, tw, th = title_rect
            if abs(self.detected["title_bottom_mm"] - (hmm - 10.0)) <= 2.0:
                zones.append((x0, (hmm - 10.0) * K, 185.0 * K, 5.0 * K))
                if th > 30:
                    zones.append(((x0 / K + 65.0) * K, y0 - 8.0 * K, 120.0 * K, 8.0 * K))
        if extra_rect:
            zones.append(extra_rect)
        bz = [(20.0 * K, 5.0 * K, 12.0 * K, 134.0 * K),
              (20.0 * K, (hmm - 5.0 - 145.0) * K, 12.0 * K, 145.0 * K),
              (8.0 * K, 5.0 * K, 12.0 * K, 120.0 * K),
              (8.0 * K, (hmm - 5.0 - 145.0) * K, 12.0 * K, 145.0 * K)]
        zones.extend(bz)
        boxes = zones

        def in_zone(px, py, tol=1.5):
            return any(zx - tol <= px <= zx + zw + tol and zy - tol <= py <= zy + zh + tol
                       for zx, zy, zw, zh in boxes)

        def bbox_in_zone(x, y, w, h, tol=1.5):
            return any(x >= zx - tol and y >= zy - tol and x + w <= zx + zw + tol
                       and y + h <= zy + zh + tol for zx, zy, zw, zh in boxes)

        for c in self.cells:
            cid = c.get("id")
            if self.layer_of.get(cid) in self.frame_layer_ids:
                ids.add(cid)
                continue
            if c.get("vertex") == "1":
                raw_style = c.get("style") or ""
                st = parse_style(raw_style)
                is_text_cell = raw_style.strip().startswith(("text;", "edgeLabel;"))
                x, y, w, h = self.geometry(c)
                if None in (x, y, w, h):
                    continue
                if is_text_cell:
                    if in_zone(x + w / 2.0, y + h / 2.0):
                        ids.add(cid)
                elif str(st.get("fillColor", "")).lower() in ("none", "transparent"):
                    if bbox_in_zone(x, y, w, h):
                        ids.add(cid)
            elif c.get("edge") == "1":
                pts = []
                for p in c.iter("mxPoint"):
                    if p.get("as") in ("sourcePoint", "targetPoint"):
                        try:
                            pts.append((float(p.get("x")), float(p.get("y"))))
                        except (TypeError, ValueError):
                            pass
                if len(pts) == 2:
                    in_box = all(in_zone(px, py, tol=2) for px, py in pts)
                    x_lo, x_hi = 20.0 * K, self.page_w - 5.0 * K
                    y_lo, y_hi = 5.0 * K, self.page_h - 5.0 * K
                    on_outer = all(
                        x_lo - 2 <= px <= x_hi + 2 and y_lo - 2 <= py <= y_hi + 2 and
                        (abs(px - x_lo) <= 2 or abs(px - x_hi) <= 2 or
                         abs(py - y_lo) <= 2 or abs(py - y_hi) <= 2)
                        for px, py in pts)
                    if in_box or on_outer:
                        ids.add(cid)
        self.frame_geom_ids = ids

    def _title_segments(self):
        """Сплошные горизонтальные/вертикальные отрезки в области штампа (мм от левого нижнего угла)."""
        tr = self.detected.get("title_rect")
        if not tr:
            return []
        if getattr(self, "_title_segs_key", None) == tr:
            return self._title_segs
        x0, y0, wp, hp = tr
        x0m, y0m, wm, hm = mm(x0), mm(y0), mm(wp), mm(hp)
        segs = [("H", 0.0, 0.0, wm), ("H", round(hm, 2), 0.0, wm),
                ("V", 0.0, 0.0, hm), ("V", round(wm, 2), 0.0, hm)]

        def add(orient, coord_px, a_px, b_px, dashed):
            if dashed:
                return
            if orient == "H":
                c = mm(coord_px) - y0m
                a, b = mm(a_px) - x0m, mm(b_px) - x0m
                if -1.5 <= c <= hm + 1.5 and max(a, b) >= -1.5 and min(a, b) <= wm + 1.5:
                    segs.append(("H", round(c, 2), round(min(a, b), 2), round(max(a, b), 2)))
            else:
                c = mm(coord_px) - x0m
                a, b = mm(a_px) - y0m, mm(b_px) - y0m
                if -1.5 <= c <= wm + 1.5 and max(a, b) >= -1.5 and min(a, b) <= hm + 1.5:
                    segs.append(("V", round(c, 2), round(min(a, b), 2), round(max(a, b), 2)))

        for c in self.cells:
            st = parse_style(c.get("style") or "")
            raw = c.get("style") or ""
            if raw.strip().startswith(("text;", "edgeLabel;")):
                continue
            if str(st.get("dashed", "")).lower() in ("1", "true"):
                continue
            if c.get("edge") == "1":
                g = c.find("mxGeometry")
                pts = {}
                if g is not None:
                    for p in g.iter("mxPoint"):
                        a = p.get("as")
                        if a in ("sourcePoint", "targetPoint"):
                            try:
                                pts[a] = (float(p.get("x", 0) or 0), float(p.get("y", 0) or 0))
                            except ValueError:
                                pass
                if len(pts) != 2:
                    continue
                (xa, ya), (xb, yb) = pts["sourcePoint"], pts["targetPoint"]
                if abs(xa - xb) <= 0.5:
                    add("V", xa, ya, yb, False)
                elif abs(ya - yb) <= 0.5:
                    add("H", ya, xa, xb, False)
            elif c.get("vertex") == "1":
                fill = str(st.get("fillColor", "")).lower()
                stroke = str(st.get("strokeColor", "none")).lower()
                if fill not in ("none", "transparent", "") or stroke in ("none", "transparent", ""):
                    continue
                if st.get("shape") not in (None, "rectangle"):
                    continue
                x, y, w, h = self.geometry(c)
                if None in (x, y, w, h):
                    continue
                add("H", y, x, x + w, False)
                add("H", y + h, x, x + w, False)
                add("V", x, y, y + h, False)
                add("V", x + w, y, y + h, False)
        self._title_segs_key = tr
        self._title_segs = segs
        return segs

    def _frame_cell_for(self, cx_px, cy_px):
        """Ближайшая ячейка сетки штампа вокруг точки (px), иначе None."""
        tr = self.detected.get("title_rect")
        if not tr:
            return None
        x0m, y0m, wm, hm = mm(tr[0]), mm(tr[1]), mm(tr[2]), mm(tr[3])
        cx, cy = mm(cx_px) - x0m, mm(cy_px) - y0m
        if not (-1.0 <= cx <= wm + 1.0 and -1.0 <= cy <= hm + 1.0):
            return None
        segs = self._title_segments()
        tol = 0.9
        lefts = [s[1] for s in segs if s[0] == "V" and s[1] <= cx - 0.3
                 and min(s[2], s[3]) - tol <= cy <= max(s[2], s[3]) + tol]
        rights = [s[1] for s in segs if s[0] == "V" and s[1] >= cx + 0.3
                  and min(s[2], s[3]) - tol <= cy <= max(s[2], s[3]) + tol]
        tops = [s[1] for s in segs if s[0] == "H" and s[1] <= cy - 0.3
                and min(s[2], s[3]) - tol <= cx <= max(s[2], s[3]) + tol]
        bots = [s[1] for s in segs if s[0] == "H" and s[1] >= cy + 0.3
                and min(s[2], s[3]) - tol <= cx <= max(s[2], s[3]) + tol]
        if not (lefts and rights and tops and bots):
            return None
        cw = (min(rights) - max(lefts)) * K
        ch = (min(bots) - max(tops)) * K
        if cw <= 0 or ch <= 0:
            return None
        return cw, ch

    def check_stamp_grid(self):
        """Ключевые линии сетки основной надписи (ГОСТ 2.104 форма 1/2а, редакция 2006/2023)."""
        tr = self.detected.get("title_rect")
        if not tr:
            return
        th = self.detected.get("title_h") or 0.0
        if abs(th - 55.0) <= 2.0:
            form = "1"
            req = [("H", y, 0, 65) for y in (5, 10, 15, 20, 25, 30, 35, 40, 45, 50)]
            req += [("H", 15, 65, 185), ("H", 20, 135, 185), ("H", 35, 135, 185),
                    ("H", 40, 65, 185)]
            req += [("V", 7, 0, 25), ("V", 17, 0, 55), ("V", 40, 0, 55), ("V", 55, 0, 55),
                    ("V", 65, 0, 55), ("V", 135, 15, 55), ("V", 140, 20, 35),
                    ("V", 145, 20, 35), ("V", 150, 15, 35), ("V", 155, 35, 40),
                    ("V", 167, 15, 35)]
            if self.gost_edition == "2023":
                req += [("H", 5, 175, 185), ("V", 175, 0, 15)]
        elif abs(th - 15.0) <= 2.0:
            form = "2а"
            req = [("H", 5, 0, 65), ("H", 10, 0, 65),
                   ("V", 7, 0, 15), ("V", 17, 0, 15), ("V", 40, 0, 15), ("V", 55, 0, 15),
                   ("V", 65, 0, 15)]
            if self.gost_edition == "2023":
                req += [("H", 5, 165, 175), ("H", 5, 175, 185),
                        ("V", 165, 0, 15), ("V", 175, 0, 15)]
            else:
                req += [("H", 5, 175, 185), ("V", 175, 0, 15)]
        else:
            return
        segs = self._title_segments()
        for orient, coord, a, b in req:
            ok = any(s[0] == orient and abs(s[1] - coord) <= 0.7
                     and s[2] <= a + 0.8 and s[3] >= b - 0.8 for s in segs)
            if not ok:
                self.err("штамп: отсутствует/не сплошная линия сетки (форма %s): %s %.0f мм, "
                         "%.0f…%.0f мм от левого нижнего угла штампа (ГОСТ 2.104)"
                         % (form, "горизонтальная" if orient == "H" else "вертикальная",
                            coord, a, b), code="stamp-grid")

    def runs(self):
        try:
            self.pages = load_pages(self.path)
        except Exception as exc:
            self.err("не удалось разобрать XML/диаграмму %s: %s" % (self.path, exc))
            return
        multi = len(self.pages) > 1
        if multi:
            self.warn("многолистовой файл: %d листов — проверяются все страницы" % len(self.pages),
                      cat="style", code="multipage")
        for idx, page in enumerate(self.pages, start=1):
            self._load_model(page["model"])
            need_edition = (self.standalone or bool(self.frame_layer_ids)
                            or bool(self.detected.get("has_title")))
            if need_edition:
                if self.requested_edition == "auto" and not self.gost_edition:
                    self.gost_edition = "2006"
                    if not self._edition_warned:
                        self.warn("редакция 2.104 не указана в метаданных файла (gost=…) — проверяю по "
                                  "ГОСТ 2.104-2006; для ГОСТ Р 2.104-2023 укажите --gost-edition 2023",
                                  cat="method", code="edition-default")
                        self._edition_warned = True
                elif not self._edition_warned and self.gost_edition:
                    self.info.append("редакция основной надписи: %s" % (
                        "ГОСТ Р 2.104-2023" if self.gost_edition == "2023" else "ГОСТ 2.104-2006"))
                    self._edition_warned = True
            e0, w0, i0 = len(self.errors), len(self.warnings), len(self.info)
            self.check_page()
            self.check_fonts()
            self.check_styles()
            self.check_frame()
            if self.kind == "block":
                self.check_block_structure()
            elif self.kind == "er":
                self.check_er_structure()
            elif self.kind == "demo":
                self.check_demo_structure()
            elif self.kind == "drawing":
                self.check_drawing_dimensions()
            if multi:
                label = "[лист %d: %s] " % (idx, page["name"])
                for lst, start in ((self.errors, e0), (self.warnings, w0), (self.info, i0)):
                    for k in range(start, len(lst)):
                        lst[k] = label + lst[k]

    def check_page(self):
        if self.page_w <= 0 or self.page_h <= 0:
            self.err("не заданы pageWidth/pageHeight")
            return
        wmm, hmm = mm(self.page_w), mm(self.page_h)
        if self.standalone or self.frame_layer_ids or self.detected.get("has_frame"):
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
            is_frame = self.is_frame(c)
            ff = st.get("fontFamily")
            if ff != self.font:
                self.err("элемент %s: шрифт %r, должен быть %r (ГОСТ 2.304-81)"
                         % (c.get("id"), ff, self.font), code="font-family")
            fstyle = str(st.get("fontStyle", "0")).strip() or "0"
            has_italic = self.font in FONT_ITALIC_FILES
            if fstyle != "0":
                if fstyle == "2" and has_italic:
                    pass  # реальный наклонный TTF-файл семейства
                elif fstyle == "2" and self.allow_synthetic_italic:
                    self.warn("элемент %s: fontStyle=2 — синтетический курсив для прямого %r, "
                              "разрешён по явному согласию пользователя (--allow-synthetic-italic); "
                              "лучше установить реальный наклонный TTF" % (c.get("id"), self.font),
                              cat="style", code="font-style")
                elif has_italic:
                    self.err("элемент %s: fontStyle=%s — для %r допустимы 0 (прямое) и 2 "
                             "(наклонный файл %s); жирный/синтетика запрещены"
                             % (c.get("id"), fstyle, self.font,
                                FONT_ITALIC_FILES.get(self.font, "?")),
                             cat="style", code="font-style")
                else:
                    self.err("элемент %s: fontStyle=%s — %r прямой (наклонного TTF в комплекте нет); "
                             "допустим fontStyle=0; синтетический курсив fontStyle=2 — только по "
                             "согласию (--allow-synthetic-italic), жирный запрещён"
                             % (c.get("id"), fstyle, self.font), cat="style", code="font-style")
            cap_ratio = font_cap_ratio(self.font, fstyle)
            try:
                fs = float(st.get("fontSize", 12))
            except ValueError:
                fs = 12.0
            if is_frame:
                h_mm, _row_px = font_size_in_row(fs, cap_ratio)
                if h_mm is None:
                    self.err("элемент рамки %s: кегль %s px не из ряда ГОСТ 2.304-81 "
                             "(1,8; 2,5; 3,5; 5; 7; 10; 14; 20; 28; 40 мм)"
                             % (c.get("id"), st.get("fontSize")), code="font-size")
                elif h_mm == 1.8:
                    self.warn("элемент рамки %s: кегль 1,8 мм (≈12 px) — минимальный по ГОСТ 2.304-81 "
                              "(только тип Б), проверьте читаемость" % c.get("id"),
                              cat="style", code="font-size")
                # ширина текста в графе штампа по метрикам выбранного шрифта
                x, y, w, h = self.geometry(c)
                if w and h:
                    clean = self.strip_html(value)
                    lines = [ln for ln in clean.splitlines()] or [clean]
                    tw = text_width_px(max(lines, key=len), self.font, fs, fstyle)
                    if tw is not None and tw > w + 1.0:
                        self.err("элемент рамки %s: текст «%s» шире графы (%.1f мм при ширине %.1f мм "
                                 "по метрикам %s)" % (c.get("id"), clean[:40], mm(tw), mm(w), self.font),
                                 code="text-overflow")
                    cell = self._frame_cell_for(x + w / 2.0, y + h / 2.0)
                    if cell:
                        # одна строка — видимая высота глифов (≈0,85 em), несколько — набор 1,15 em
                        text_h = fs * 0.85 if len(lines) == 1 else len(lines) * fs * 1.15
                        if text_h > cell[1] + 1.5:
                            self.err("элемент рамки %s: %d строк текста не помещаются по высоте в графу "
                                     "%.1f мм" % (c.get("id"), len(lines), mm(cell[1])),
                                     code="text-overflow")
                    elif len(lines) > 1 and len(lines) * fs * 1.15 > h + 1.5:
                        self.err("элемент рамки %s: %d строк текста не помещаются по высоте в графу "
                                 "%.1f мм" % (c.get("id"), len(lines), mm(h)), code="text-overflow")
            else:
                h_mm, px_row = font_size_in_row(fs, cap_ratio)
                row_text = "/".join("%.0f" % (h / (cap_ratio * 0.254)) for h in FONT_ROW_MM)
                row_18 = 1.8 / (cap_ratio * 0.254)
                row_25 = 2.5 / (cap_ratio * 0.254)
                if h_mm is None:
                    if fs < row_18:
                        self.err("элемент %s: кегль fontSize=%s px слишком мелок/не из стандартного "
                                 "ряда ГОСТ 2.304-81 — допустимы 1,8 мм (≈%.0f px, тип Б), 2,5 мм "
                                 "(≈%.0f px), 3,5; 5; 7; 10; 14; 20; 28; 40 мм для шрифта %r"
                                 % (c.get("id"), fs, row_18, row_25, self.font), code="font-size")
                    else:
                        self.err("элемент %s: кегль %s px не из стандартного ряда ГОСТ 2.304-81 — "
                                 "допустимые размеры h: 1,8 (тип Б); 2,5; 3,5; 5; 7; 10; 14; 20; 28; 40 мм "
                                 "(для шрифта %r ≈%s px)"
                                 % (c.get("id"), fs, self.font, row_text), code="font-size")
                elif h_mm == 1.8:
                    self.warn("элемент %s: кегль 1,8 мм (≈%.0f px) допустим по ГОСТ 2.304-81 только для "
                              "шрифта типа Б; стиль скилла рекомендует 2,5–3,5 мм"
                              % (c.get("id"), row_18), cat="style", code="font-size-style")
                elif self.kind == "block":
                    r_small = 2.5 / (cap_ratio * 0.254)
                    r_main = 3.5 / (cap_ratio * 0.254)
                    if abs(fs - r_small) > 0.6 and abs(fs - r_main) > 0.6:
                        self.warn("элемент %s: кегль %s px допустим по ГОСТ 2.304-81, но стиль "
                                  "скилла для блок-схем рекомендует 2,5 мм (%.1f px) или 3,5 мм (%.1f px) "
                                  "для шрифта %r" % (c.get("id"), fs, r_small, r_main, self.font),
                                  cat="style", code="font-size-style")
            # эмодзи/пиктограммы
            for ch in str(value):
                o = ord(ch)
                if o >= 0x1F000 or 0x2600 <= o <= 0x27BF:
                    self.err("элемент %s: символ %r похож на эмодзи/иконку — запрещено"
                             % (c.get("id"), ch), cat="style", code="emoji")
                    break

    def check_styles(self):
        content_widths = set()
        for c in self.test_cells():
            st = parse_style(c.get("style"))
            cid = c.get("id")
            is_frame = self.is_frame(c)
            # запрещённые «слоп»-свойства
            for bad in ("shadow", "glass", "sketch", "comic"):
                if str(st.get(bad, "")).lower() in ("1", "true"):
                    self.err("элемент %s: декоративный стиль %s=%s запрещён (стиль скилла ГОСТ-графики)"
                             % (cid, bad, st.get(bad)), cat="style", code="decor")
            grad = st.get("gradientColor")
            if grad and str(grad).lower() not in ("none", ""):
                self.err("элемент %s: градиент gradientColor=%s запрещён" % (cid, grad),
                         cat="style", code="gradient")
            shape_val = str(st.get("shape", ""))
            is_image = (shape_val == "image" or "image=" in (c.get("style") or "")
                        or shape_val.startswith("mxgraph.") or shape_val.startswith("stencil("))
            if is_image and self.kind != "demo":
                self.err("элемент %s: растровая картинка/стенсил-иконка (%s) запрещена в ГОСТ-графике "
                         "(для листа «Примеры интерфейсов» используйте --kind demo)"
                         % (cid, shape_val or "image"), cat="style", code="stencil")
            # цвета
            for key, label in (("fillColor", "заливка"), ("strokeColor", "линия"), ("fontColor", "текст")):
                col = st.get(key)
                if col is None:
                    continue
                rgb = color_rgb(col)
                if rgb is None:
                    if str(col).lower() not in ("none", "default", "transparent"):
                        self.err("элемент %s: нераспознанный цвет %s=%s (используйте #RRGGBB или none)"
                                 % (cid, key, col), cat="style", code="color")
                    continue
                if not is_gray(rgb):
                    self.err("элемент %s: %s %s цветная — допустим только монохром (серый/чёрный/белый)"
                             % (cid, label, col), cat="style", code="color")
                if key == "fillColor" and rgb is not None:
                    if min(rgb) < 200:  # тёмная заливка
                        self.err("элемент %s: тёмная заливка %s — текст станет нечитаемым"
                                 % (cid, col), cat="style", code="color")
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
                            self.warn("элемент %s: толщина %.2f мм вне рекомендуемых 0,3–0,4 мм" % (cid, sw_mm),
                                      cat="style", code="stroke-style")
                        if self.kind != "drawing" and not is_frame and st.get("shape") != "text":
                            content_widths.add(round(sw_mm, 3))
        if self.kind != "drawing" and len(content_widths) > 1:
            self.warn("разная толщина линий у элементов схемы (%s мм) — по ГОСТ 2.701-2008 п. 5.4.2–5.4.3 "
                      "толщины однотипных УГО и линий должны быть одинаковыми"
                      % ", ".join(str(x) for x in sorted(content_widths)), cat="gost", code="stroke-width")

    def check_frame(self):
        det = self.detected
        has_frame = det["has_frame"]
        has_title = det["has_title"]
        has_extra26 = det["has_extra26"]
        title_h = det["title_h"]
        wmm, hmm = mm(self.page_w), mm(self.page_h)
        need_check = self.standalone or bool(self.frame_layer_ids) or has_frame
        if need_check:
            if not has_frame:
                self.err("не найдена рамка листа по ГОСТ 2.301/2.104: поля 20/5/5/5 мм "
                         "(координаты 20, 5, %.1f×%.1f мм)" % (wmm - 25, hmm - 10))
            if not has_title:
                self.err("не найдена основная надпись 185×55 или 185×15 мм в правом нижнем углу "
                         "(ГОСТ 2.104-2006 / ГОСТ Р 2.104-2023)")
            if has_title and abs(wmm - 297) <= 2 and abs(hmm - 210) <= 2:
                self.warn("лист А4 альбомной ориентации: по ГОСТ 2.104 (2006/Р 2.104-2023) основную "
                          "надпись располагают вдоль короткой стороны листа")
        # контент (в т.ч. вложенный в группы/контейнеры) не должен пересекать доп. графы 26-29/34
        if has_extra26 and det.get("extra_rect"):
            named_content = set()
            for l in self.layers:
                lid = l.get("id")
                val = (l.get("value") or "").strip().lower()
                if "содержим" in val or "content" in (lid or "").lower():
                    named_content.add(lid)
            ex, ey, ew, eh = det["extra_rect"]
            x0m, y0m = mm(ex), mm(ey)
            x1m, y1m = x0m + mm(ew), y0m + mm(eh)
            for c in self.cells:
                if c.get("vertex") != "1":
                    continue
                cid = c.get("id")
                layer = self.layer_of.get(cid)
                if layer in self.frame_layer_ids:
                    continue
                if cid in self.frame_geom_ids and layer not in named_content:
                    continue
                x, y, w, h = self.geometry(c)
                if None in (x, y, w, h):
                    continue
                xmm, ymm, wm, hm = mm(x), mm(y), mm(w), mm(h)
                if xmm < x1m and xmm + wm > x0m and ymm < y1m and ymm + hm > y0m:
                    self.err("элемент %s перекрывает графу 26 (дополнительные графы 26-29/34, "
                             "%.0f×%.0f мм в верхнем углу листа)" % (cid, x1m - x0m, y1m - y0m))
        if self.standalone:
            if not self.frame_layer_ids:
                self.warn("нет слоя «Рамка» — рамка определена по геометрии; рекомендуется слой «Рамка» "
                          "(engineering-frame)", cat="style", code="no-frame-layer")
            if has_title:
                self.check_title_fields(wmm, hmm, title_h)
                self.check_stamp_grid()
                # в расширенной форме 1/2а строка 31/32 лежит под основной надписью
                if abs((det.get("title_bottom_mm") or 0) - (hmm - 10.0)) <= 2.0:
                    row = []
                    tr = det.get("title_rect")
                    if tr:
                        tx, ty, tw, th = tr
                        for c in self.cells:
                            if c.get("vertex") != "1":
                                continue
                            val = self.strip_html(c.get("value")).strip().lower()
                            if not val:
                                continue
                            x, y, w, h = self.geometry(c)
                            if None in (x, y, w, h):
                                continue
                            cx, cy = mm(x + w / 2.0), mm(y + h / 2.0)
                            if tx * 0.254 <= cx <= (tx + tw) * 0.254 and \
                                    hmm - 10.0 <= cy <= hmm - 5.0 + 0.5:
                                row.append(val)
                    if not any("копировал" in v for v in row) or not any("формат" in v for v in row):
                        self.err("под основной надписью нет строки 31/32 («Копировал» / «Формат»)")
            if has_extra26 and det.get("extra_rect"):
                bx, by, bw, bh = det["extra_rect"]
                rotated = False
                for c in self.cells:
                    if c.get("vertex") != "1":
                        continue
                    val = self.strip_html(c.get("value")).strip()
                    if not val:
                        continue
                    x, y, w, h = self.geometry(c)
                    if None in (x, y, w, h):
                        continue
                    cx, cy = x + w / 2.0, y + h / 2.0
                    if bx - 1 <= cx <= bx + bw + 1 and by - 1 <= cy <= by + bh + 1:
                        if "rotation=" in (c.get("style") or ""):
                            rotated = True
                            break
                if not rotated:
                    self.err("графа 26 не заполнена обозначением (текст, повёрнутый на 180°/90°)")

    def check_title_fields(self, wmm, hmm, title_h):
        """Заполненность штампа. Поля ищутся по геометрии (в любом слое), не по имени слоя."""
        cells = []
        for c in self.cells:
            if c.get("vertex") != "1":
                continue
            val = self.strip_html(c.get("value")).strip()
            if not val:
                continue
            x, y, w, h = self.geometry(c)
            if None in (x, y, w, h):
                continue
            cells.append((val, mm(x + w / 2.0), mm(y + h / 2.0)))

        def in_box(rx0, ry0, rx1, ry1):
            return " ".join(v for v, cx, cy in cells
                            if rx0 - 0.5 <= cx <= rx1 + 0.5 and ry0 - 0.5 <= cy <= ry1 + 0.5).strip()

        tr = self.detected.get("title_rect")
        x0 = mm(tr[0]) if tr else wmm - 5.0 - 185.0
        y0 = mm(tr[1]) if tr else (hmm - 10.0 - title_h)
        if abs(title_h - 55.0) <= 2.0:
            des_w = 110.0 if self.gost_edition == "2023" else 120.0
            des = in_box(x0 + 65, y0, x0 + 65 + des_w, y0 + 15)
            title = in_box(x0 + 65, y0 + 15, x0 + 135, y0 + 40)
            scale = in_box(x0 + 167, y0 + 20, x0 + 185, y0 + 35)
            sheet_s = in_box(x0 + 145, y0 + 35, x0 + 155, y0 + 40)
            total_s = in_box(x0 + 168, y0 + 35, x0 + 185, y0 + 40)
            org = in_box(x0 + 135, y0 + 40, x0 + 185, y0 + 55)
            if not des:
                self.err("штамп: не заполнено обозначение документа (графа 2, %d×15 мм)" % des_w)
            if not title:
                self.err("штамп: не заполнено наименование (графа 1, 70×25 мм)")
            if not scale:
                self.err("штамп: не заполнено поле «Масштаб» (укажите, например, 1:1)")
            elif not re.match(r"^\d+(?:[.,]\d+)?\s*:\s*\d+(?:[.,]\d+)?$", scale):
                self.err("штамп: масштаб %r не по формату (пример: 1:1, 2:1, 1:2)" % scale)
            if not org:
                self.err("штамп: не заполнена организация (графа 9)")
            if self.gost_edition == "2023":
                # ГОСТ Р 2.104-2023, табл. 1, гр. 7/8: «Лист» можно не заполнять для
                # однолистового; «Листов» обязательно для странично-ориентированных КД.
                if not total_s:
                    self.err("штамп: по ГОСТ Р 2.104-2023 графа 8 «Листов» обязательна для "
                             "странично-ориентированного документа")
                elif not total_s.isdigit():
                    self.err("штамп: поле «Листов» должно быть целым числом (сейчас %r)" % total_s)
                else:
                    tot = int(total_s)
                    if tot < 1:
                        self.err("штамп: «Листов» должно быть >= 1")
                    elif sheet_s:
                        if not sheet_s.isdigit():
                            self.err("штамп: поле «Лист» должно быть целым числом (сейчас %r)" % sheet_s)
                        else:
                            sh = int(sheet_s)
                            if sh < 1 or sh > tot:
                                self.err("штамп: номер листа %d не может быть больше общего числа листов %d"
                                         % (sh, tot))
                            elif sh != 1:
                                self.err("штамп: на первом листе (форма 1) номер листа должен быть 1 "
                                         "(сейчас %d)" % sh)
                    elif tot > 1:
                        self.err("штамп: по ГОСТ Р 2.104-2023 для многолистового документа (Листов %d) "
                                 "заполните поле «Лист» (1)" % tot)
                    else:
                        self.info.append("штамп: «Лист» не заполнен — допустимо для однолистового документа "
                                         "по ГОСТ Р 2.104-2023")
            else:
                # ГОСТ 2.104-2006 п. 6.1: графа 7 «Лист» на однолистовом документе не заполняется;
                # графа 8 «Листов» — реквизит «о» (табл. 1), указывается только на первом листе.
                if not sheet_s and not total_s:
                    self.info.append("штамп: «Лист»/«Листов» не заполнены — допустимо для однолистового "
                                     "документа (ГОСТ 2.104-2006 п. 6.1, графа 8 необязательна)")
                elif not sheet_s and total_s:
                    if total_s.isdigit() and int(total_s) == 1:
                        self.info.append("штамп: «Лист» пуст, «Листов 1» — допустимо для однолистового "
                                         "документа (ГОСТ 2.104-2006 п. 6.1)")
                    else:
                        self.err("штамп: по ГОСТ 2.104-2006 «Лист» пуст только у однолистового документа "
                                 "(«Листов» должно быть 1); сейчас %r" % total_s)
                elif sheet_s and not total_s:
                    self.err("штамп: по ГОСТ 2.104-2006 поле «Лист» заполнено без «Листов» — "
                             "на однолистовом «Лист» не заполняют, для многолистового укажите «Листов»")
                elif not sheet_s.isdigit() or not total_s.isdigit():
                    self.err("штамп: поля «Лист» и «Листов» должны быть целыми числами (сейчас %r и %r)"
                             % (sheet_s, total_s))
                else:
                    sh, tot = int(sheet_s), int(total_s)
                    if sh < 1 or tot < 1 or sh > tot:
                        self.err("штамп: номер листа %d не может быть больше общего числа листов %d" % (sh, tot))
                    elif sh == 1 and tot == 1:
                        self.warn("штамп: «Лист 1 / Листов 1» на однолистовом документе — по ГОСТ 2.104-2006 "
                                  "п. 6.1 поле «Лист» не заполняют; допустимо только как отклонение по методичке",
                                  cat="method", code="single-sheet-numbers")
                    elif sh != 1:
                        self.err("штамп: на первом листе (форма 1) номер листа должен быть 1 (сейчас %d)" % sh)
        elif abs(title_h - 15.0) <= 2.0:
            des_w = 100.0 if self.gost_edition == "2023" else 110.0
            des = in_box(x0 + 65, y0, x0 + 65 + des_w, y0 + 15)
            sheet_s = in_box(x0 + 175, y0 + 5, x0 + 185, y0 + 15)
            if not des:
                self.err("штамп (форма 2а): не заполнено обозначение документа")
            if not sheet_s or not sheet_s.isdigit():
                self.err("штамп (форма 2а): не заполнено/не число поле «Лист» (сейчас %r)" % sheet_s)
            elif int(sheet_s) < 2:
                self.err("штамп (форма 2а): номер последующего листа должен быть >= 2 (сейчас %s)" % sheet_s)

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

    # --- общие проверки связей (используются в block и er) ---
    def _edge_chain(self, e, rects):
        st = parse_style(e.get("style") or "")
        s, t = e.get("source"), e.get("target")
        if s not in rects or t not in rects:
            return None, st
        try:
            ex = float(st.get("exitX", 0.5))
            ey = float(st.get("exitY", 0.5))
            nx = float(st.get("entryX", 0.5))
            ny = float(st.get("entryY", 0.5))
        except ValueError:
            return None, st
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
        return [sp] + wps + [tp], st

    def _check_label_offset(self, e, label, prefix=""):
        if not label:
            return
        off = None
        g = e.find("mxGeometry")
        if g is not None:
            for pt in g.findall("mxPoint"):
                if pt.get("as") == "offset":
                    off = pt
                    break
        try:
            ox = float(off.get("x", 0) or 0) if off is not None else 0.0
            oy = float(off.get("y", 0) or 0) if off is not None else 0.0
        except ValueError:
            ox = oy = 0.0
        if abs(ox) < 1.0 and abs(oy) < 1.0:
            self.err("%sлиния %s: подпись «%s» лежит на линии без смещения (offset) — "
                     "сдвиньте подпись рядом с линией, чтобы не перекрывать линию/стрелку"
                     % (prefix, e.get("id"), str(label).strip()),
                     cat="style", code="label-offset")

    def _check_edge_gap(self, e, s, t, rects, prefix=""):
        if s not in rects or t not in rects:
            return
        MIN_LINK_GAP, REC_LINK_GAP = 28.0, 40.0
        sx0, sy0, sw0, sh0 = rects[s]
        tx0, ty0, tw0, th0 = rects[t]
        dx = max(tx0 - (sx0 + sw0), sx0 - (tx0 + tw0), 0.0)
        dy = max(ty0 - (sy0 + sh0), sy0 - (ty0 + th0), 0.0)
        gap = (dx * dx + dy * dy) ** 0.5
        if gap < MIN_LINK_GAP:
            self.err("%sлиния %s (%s→%s): блоки слишком близко, зазор %.0f px ≈ %.1f мм — "
                     "стрелка закрывает линию; раздвиньте блоки (минимум %d px ≈ %.0f мм, "
                     "рекомендуется %d–50 px)" % (prefix, e.get("id"), s, t, gap, mm(gap),
                                                   int(MIN_LINK_GAP), mm(MIN_LINK_GAP),
                                                   int(REC_LINK_GAP)),
                     cat="style", code="short-gap")
        elif gap < REC_LINK_GAP:
            self.warn("%sлиния %s (%s→%s): короткая связь, зазор %.0f px ≈ %.1f мм — линия "
                      "за стрелкой почти не видна; рекомендуется %d–50 px"
                      % (prefix, e.get("id"), s, t, gap, mm(gap), int(REC_LINK_GAP)),
                      cat="style", code="short-gap")

    @staticmethod
    def _seg_intersects_rect(p, q, rect, eps=0.5):
        x1, y1 = p
        x2, y2 = q
        rx, ry, rw, rh = rect
        if abs(x1 - x2) <= 0.5:  # вертикальный отрезок
            x = x1
            lo, hi = sorted((y1, y2))
            return (rx + eps < x < rx + rw - eps and
                    min(hi, ry + rh) - max(lo, ry) > eps)
        if abs(y1 - y2) <= 0.5:  # горизонтальный
            y = y1
            lo, hi = sorted((x1, x2))
            return (ry + eps < y < ry + rh - eps and
                    min(hi, rx + rw) - max(lo, rx) > eps)
        return False

    @staticmethod
    def _seg_cross(p1, p2, q1, q2, eps=0.5):
        """Пересечение или наложение двух ортогональных отрезков (без общих концов)."""
        if (abs(p1[0] - p2[0]) <= 0.5) and (abs(q1[1] - q2[1]) <= 0.5):
            vx = p1[0]
            vlo, vhi = sorted((p1[1], p2[1]))
            hy = q1[1]
            hlo, hhi = sorted((q1[0], q2[0]))
            return hlo + eps < vx < hhi - eps and vlo + eps < hy < vhi - eps
        if (abs(p1[1] - p2[1]) <= 0.5) and (abs(q1[0] - q2[0]) <= 0.5):
            return Validator._seg_cross(q1, q2, p1, p2, eps)
        # коллинеарные вертикальные
        if (abs(p1[0] - p2[0]) <= 0.5) and (abs(q1[0] - q2[0]) <= 0.5) and abs(p1[0] - q1[0]) <= 0.5:
            a, b = sorted((p1[1], p2[1]))
            c, d = sorted((q1[1], q2[1]))
            return min(b, d) - max(a, c) > eps
        # коллинеарные горизонтальные
        if (abs(p1[1] - p2[1]) <= 0.5) and (abs(q1[1] - q2[1]) <= 0.5) and abs(p1[1] - q1[1]) <= 0.5:
            a, b = sorted((p1[0], p2[0]))
            c, d = sorted((q1[0], q2[0]))
            return min(b, d) - max(a, c) > eps
        return False

    def check_block_structure(self):
        content_vertices = [c for c in self.cells if c.get("vertex") == "1"
                            and self.in_layer(c, self.content_layer_ids) and not self.is_frame(c)]
        content_edges = [c for c in self.cells if c.get("edge") == "1"
                         and self.in_layer(c, self.content_layer_ids) and not self.is_frame(c)]
        shapes = {}
        rects = {}
        sizes_by_kind = {}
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
                if not str(c.get("id")).startswith("legend"):
                    sizes_by_kind.setdefault(kind, set()).add((round(w, 1), round(h, 1)))
        for kind in ("decision", "terminator", "connector"):
            sizes = sizes_by_kind.get(kind) or set()
            if len(sizes) > 1:
                self.err("символы типа «%s» разного размера (%s) — однотипные символы должны быть одного размера"
                         % (kind, ", ".join("%.0f×%.0f" % s for s in sorted(sizes))),
                         cat="style", code="equal-size")

        starts, ends, connector_counts = [], [], {}
        connector_nodes = {}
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
                    connector_nodes.setdefault(text, []).append(cid)
        if len(starts) != 1:
            self.err("должен быть ровно один блок «Начало» (найдено %d)" % len(starts))
        if len(ends) == 0:
            self.err("нет блока «Конец»")
        elif len(ends) > 1 and not self.allow_multiple_ends:
            self.err("несколько блоков «Конец» (%d): оставьте один «Конец» и сведите ветви стрелками "
                     "(соединитель — только если стрелку провести нельзя; или --allow-multiple-ends, "
                     "если так требует методичка)" % len(ends))
        for lab, cnt in connector_counts.items():
            if cnt != 2:
                self.err("соединитель «%s» не имеет пары (должен встречаться ровно два раза), сейчас %d"
                         % (lab, cnt))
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
                self._check_label_offset(e, e.get("value"))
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
        checked_pairs = set()
        for e in content_edges:
            s, t = e.get("source"), e.get("target")
            if s not in rects or t not in rects:
                continue
            pair = tuple(sorted((s, t)))
            if pair in checked_pairs:
                continue
            checked_pairs.add(pair)
            self._check_edge_gap(e, s, t, rects)
        # Пара соединителей: один вход (обрыв) и одно продолжение (выход); пара связывается в графе.
        connector_links = []
        for lab, nodes in connector_nodes.items():
            if len(nodes) != 2:
                continue
            a, b = nodes
            if inc[a] + inc[b] == 0:
                self.err("пара соединителей «%s» не имеет входа (входящей связи)" % lab, code="connector-pair")
            outgoing_nodes = [cid for cid in (a, b) if out[cid]]
            if not outgoing_nodes:
                self.err("пара соединителей «%s» не имеет продолжения (исходящей связи)" % lab, code="connector-pair")
            elif len(outgoing_nodes) > 1:
                self.err("пара соединителей «%s» имеет несколько продолжений (исходящих связей) — "
                         "оставьте одну" % lab, code="connector-pair")
            for cid in (a, b):
                if inc[cid] + len(out[cid]) == 0:
                    self.err("соединитель «%s» (%s) не подключён ни к одной линии" % (lab, cid),
                             code="connector-pair")
            connector_links.append((a, b))
        # Связность: все блоки (кроме легенды) достижимы от «Начало»; процессы не тупиковые.
        graph = {cid: set() for cid in shapes if not cid.startswith("legend")}
        for e in content_edges:
            s, t = e.get("source"), e.get("target")
            if s in graph and t in graph:
                graph[s].add(t)
                graph[t].add(s)
        for a, b in connector_links:
            if a in graph and b in graph:
                graph[a].add(b)
                graph[b].add(a)
        if starts:
            seen = set()
            stack = [starts[0]]
            while stack:
                cur = stack.pop()
                if cur in seen:
                    continue
                seen.add(cur)
                stack.extend(graph.get(cur, ()))
            for cid in graph:
                if cid not in seen:
                    self.err("блок %s (%s) не связан со схемой — недостижим от «Начало»"
                             % (cid, shapes.get(cid)), code="disconnected")
        for cid, outs in out.items():
            if cid.startswith("legend") or cid in ends or shapes.get(cid) in ("connector", "terminator"):
                continue
            if cid in graph and not outs:
                self.err("блок %s (%s) не имеет исходящей связи (тупик)" % (cid, shapes.get(cid)),
                         code="dead-end")
        # Пересечения линий с чужими блоками и между собой (по фактическим координатам).
        chains = []
        for e in content_edges:
            chain, _st = self._edge_chain(e, rects)
            if chain and len(chain) >= 2:
                chains.append((e, chain))
        for e, chain in chains:
            s, t = e.get("source"), e.get("target")
            for p, q in zip(chain, chain[1:]):
                for cid, rect in rects.items():
                    if cid in (s, t) or cid.startswith("legend"):
                        continue
                    if cid in (starts or []) or cid in (ends or []):
                        pass
                    if self._seg_intersects_rect(p, q, rect):
                        self.err("линия %s (%s→%s) пересекает блок %s" % (e.get("id"), s, t, cid),
                                 cat="style", code="line-cross-block")
                        break
        for i in range(len(chains)):
            e1, ch1 = chains[i]
            for j in range(i + 1, len(chains)):
                e2, ch2 = chains[j]
                if {e1.get("source"), e1.get("target")} & {e2.get("source"), e2.get("target")}:
                    continue
                crossed = False
                for p, q in zip(ch1, ch1[1:]):
                    for r, u in zip(ch2, ch2[1:]):
                        if self._seg_cross(p, q, r, u):
                            crossed = True
                            break
                    if crossed:
                        break
                if crossed:
                    self.err("линии %s и %s пересекаются — разведите трассировку"
                             % (e1.get("id"), e2.get("id")),
                             cat="style", code="line-cross")

    def check_drawing_dimensions(self):
        """Базовые проверки размерных линий по ГОСТ 2.307-68 (пп. 2.1, 2.5, 2.9, 2.10, 2.23)."""
        DIM_RE = re.compile(r"^\s*[∅⌀ØRrM]?\s*\d+(?:[.,]\d+)?(?:\s*[±+\-]\s*\d+(?:[.,]\d+)?)?"
                            r"(?:\s*[x×*]\s*\d+(?:[.,]\d+)?)?\s*°?\s*(?:мм)?\s*$")

        def edge_points(e):
            g = e.find("mxGeometry")
            if g is None:
                return None
            sp = tp = None
            for p in g.findall("mxPoint"):
                a = p.get("as")
                try:
                    xy = (float(p.get("x", 0) or 0), float(p.get("y", 0) or 0))
                except ValueError:
                    continue
                if a == "sourcePoint":
                    sp = xy
                elif a == "targetPoint":
                    tp = xy
            if sp is None or tp is None:
                return None
            wps = []
            arr = g.find("Array")
            if arr is not None:
                for p in arr.findall("mxPoint"):
                    try:
                        wps.append((float(p.get("x", 0) or 0), float(p.get("y", 0) or 0)))
                    except ValueError:
                        pass
            return [sp] + wps + [tp]

        content_edges = [c for c in self.cells if c.get("edge") == "1"
                         and self.in_layer(c, self.content_layer_ids) and not self.is_frame(c)]
        dims = []
        dim_ids = set()
        other_lines = []
        for e in content_edges:
            eid = e.get("id")
            val = self.strip_html(e.get("value") or "").strip()
            st = parse_style(e.get("style") or "")
            sa = str(st.get("startArrow", "")).strip()
            ea = str(st.get("endArrow", "")).strip()
            has_both = sa not in ("", "none") and ea not in ("", "none")
            label_dim = bool(DIM_RE.match(val))
            if not (label_dim or (has_both and re.search(r"\d", val))):
                if sa in ("", "none") and ea in ("", "none") and not val:
                    pts = edge_points(e)
                    if pts and len(pts) == 2:
                        other_lines.append((eid, pts[0], pts[1]))
                continue
            pts = edge_points(e)
            if not pts or len(pts) < 2:
                continue
            dim_ids.add(eid)
            if not has_both:
                self.err("чертёж: размерная линия %s («%s») должна быть ограничена стрелками с обоих "
                         "концов (ГОСТ 2.307-68 п. 2.5)" % (eid, val or "?"), code="dimension-arrow")
            if not re.search(r"\d", val):
                self.err("чертёж: у размерной линии %s нет размерного числа (ГОСТ 2.307-68 п. 2.1)" % eid,
                         code="dimension-label")
            elif val:
                self._check_label_offset(e, val, prefix="чертёж: ")
            p0, p1 = pts[0], pts[-1]
            straight = True
            for a, b in zip(pts, pts[1:]):
                cross = (b[0] - a[0]) * (p1[1] - p0[1]) - (b[1] - a[1]) * (p1[0] - p0[0])
                if abs(cross) > 1.0 and abs(p1[0] - p0[0]) + abs(p1[1] - p0[1]) > 0.5:
                    straight = False
                    break
            dims.append({"e": e, "id": eid, "p0": p0, "p1": p1, "val": val,
                         "straight": straight, "st": st})
        # 2.9: выносные линии выходят за концы стрелок размерной линии на 1…5 мм
        for d in dims:
            if not d["straight"]:
                continue
            (x1, y1), (x2, y2) = d["p0"], d["p1"]
            horizontal = abs(y1 - y2) <= 0.5
            vertical = abs(x1 - x2) <= 0.5
            if not (horizontal or vertical):
                continue
            if horizontal:
                y = (y1 + y2) / 2.0
                ends = (min(x1, x2), max(x1, x2))
                ext = []
                for _eid, a, b in other_lines:
                    if abs(a[0] - b[0]) <= 0.5:
                        ext.append((a[0], min(a[1], b[1]), max(a[1], b[1])))
                for x_end in ends:
                    close = [(lo, hi) for x, lo, hi in ext if abs(x - x_end) <= 2.0]
                    touching = [(lo, hi) for lo, hi in close if lo <= y + 2.0 and hi >= y - 2.0]
                    if not touching:
                        continue
                    lo = min(lo for lo, _ in touching)
                    hi = max(hi for _, hi in touching)
                    protr = min(abs(y - lo), abs(y - hi)) * 0.254
                    if not (1.0 - 0.35 <= protr <= 5.0 + 0.35):
                        self.err("чертёж: выносная линия у конца размерной линии %s выходит за стрелку на "
                                 "%.1f мм — по ГОСТ 2.307-68 п. 2.9 должно быть 1…5 мм"
                                 % (d["id"], protr), code="dimension-extension")
            else:
                x = (x1 + x2) / 2.0
                ends = (min(y1, y2), max(y1, y2))
                ext = []
                for _eid, a, b in other_lines:
                    if abs(a[1] - b[1]) <= 0.5:
                        ext.append((a[1], min(a[0], b[0]), max(a[0], b[0])))
                for y_end in ends:
                    close = [(lo, hi) for y, lo, hi in ext if abs(y - y_end) <= 2.0]
                    touching = [(lo, hi) for lo, hi in close if lo <= x + 2.0 and hi >= x - 2.0]
                    if not touching:
                        continue
                    lo = min(lo for lo, _ in touching)
                    hi = max(hi for _, hi in touching)
                    protr = min(abs(x - lo), abs(x - hi)) * 0.254
                    if not (1.0 - 0.35 <= protr <= 5.0 + 0.35):
                        self.err("чертёж: выносная линия у конца размерной линии %s выходит за стрелку на "
                                 "%.1f мм — по ГОСТ 2.307-68 п. 2.9 должно быть 1…5 мм"
                                 % (d["id"], protr), code="dimension-extension")
        # 2.10: расстояние между параллельными размерными линиями ≥ 7 мм
        groups = {"H": [], "V": []}
        for d in dims:
            if not d["straight"]:
                continue
            (x1, y1), (x2, y2) = d["p0"], d["p1"]
            if abs(y1 - y2) <= 0.5:
                groups["H"].append((d["id"], (y1 + y2) / 2.0, min(x1, x2), max(x1, x2)))
            elif abs(x1 - x2) <= 0.5:
                groups["V"].append((d["id"], (x1 + x2) / 2.0, min(y1, y2), max(y1, y2)))
        for orient, items in groups.items():
            for i in range(len(items)):
                id1, c1, a1, b1 = items[i]
                for j in range(i + 1, len(items)):
                    id2, c2, a2, b2 = items[j]
                    if min(b1, b2) - max(a1, a2) <= 1.0:
                        continue
                    dist = abs(c1 - c2) * 0.254
                    if dist < 7.0 - 0.3:
                        self.err("чертёж: параллельные размерные линии %s и %s на расстоянии %.1f мм — "
                                 "по ГОСТ 2.307-68 п. 2.10 минимально 7 мм" % (id1, id2, dist),
                                 code="dimension-spacing")

    def check_demo_structure(self):
        """Лист «Примеры интерфейсов»: растровые изображения допустимы, но у каждого должна быть
        подпись «Рисунок N – …» под изображением (ГОСТ 7.32-2017 п. 6.5 для отчёта)."""
        content = [c for c in self.cells if c.get("vertex") == "1"
                   and self.in_layer(c, self.content_layer_ids) and not self.is_frame(c)]
        images, texts = [], []
        for c in content:
            st = parse_style(c.get("style") or "")
            x, y, w, h = self.geometry(c)
            if None in (x, y, w, h):
                continue
            if str(st.get("shape", "")) == "image" or "image=" in (c.get("style") or ""):
                images.append((c, x, y, w, h))
            elif (c.get("value") or "").strip():
                texts.append((self.strip_html(c.get("value")).strip(), x, y, w, h))
        for c, x, y, w, h in images:
            below = [(t, tx, ty, tw, th) for t, tx, ty, tw, th in texts
                     if tx + tw > x and tx < x + w and y + h - 2 <= ty <= y + h + 120]
            if not any(t.casefold().startswith("рисунок") for t, tx, ty, tw, th in below):
                self.warn("изображение %s без подписи «Рисунок N – Название» под ним "
                          "(ГОСТ 7.32-2017 п. 6.5)" % c.get("id"), cat="style", code="image-caption")

    def check_er_structure(self):
        """ER-схема: одна нотация на схему, связи привязаны, таблицы не пересекаются."""
        ER_ARROWS = {"ERone", "ERmandOne", "ERmany", "ERoneToMany", "ERzeroToOne", "ERzeroToMany"}
        CARD_RE = re.compile(r"^(1|0\.\.1|1\.\.N|0\.\.N)\s*:\s*(1|0\.\.1|1\.\.N|0\.\.N)$")
        content_vertices = [c for c in self.cells
                            if c.get("vertex") == "1" and self.in_layer(c, self.content_layer_ids)
                            and not self.is_frame(c)]
        content_edges = [c for c in self.cells
                         if c.get("edge") == "1" and self.in_layer(c, self.content_layer_ids)
                         and not self.is_frame(c)]
        rects = {}
        kinds = {}
        layer_ids = {l.get("id") for l in self.layers}
        for c in content_vertices:
            cid = c.get("id")
            raw_style = c.get("style") or ""
            if "text;" in raw_style or "edgeLabel;" in raw_style:
                kinds[cid] = "text"
            else:
                st = parse_style(raw_style)
                if st.get("group") is True or raw_style.strip().rstrip(";") == "group":
                    kinds[cid] = "container"
                else:
                    # заголовок/подложка внутри таблицы-контейнера — не отдельная таблица
                    pid = c.get("parent")
                    nested_decoration = False
                    seen_p = set()
                    while pid and pid not in layer_ids and pid not in ("0", "1") and pid not in seen_p:
                        seen_p.add(pid)
                        pc = self.by_id.get(pid)
                        if pc is None or pc.get("vertex") != "1":
                            break
                        pst = parse_style(pc.get("style") or "")
                        praw = pc.get("style") or ""
                        if pst.get("group") is True or praw.strip().rstrip(";") == "group":
                            pid = pc.get("parent")
                            continue
                        nested_decoration = True
                        break
                    kinds[cid] = "decoration" if nested_decoration else (st.get("shape") or "rectangle")
            x, y, w, h = self.geometry(c)
            if None not in (x, y, w, h):
                rects[cid] = (x, y, w, h)
        # пересечения таблиц/блоков
        ids = [cid for cid, k in kinds.items() if k not in ("text", "container", "decoration")]
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                a, b = rects.get(ids[i]), rects.get(ids[j])
                if not a or not b:
                    continue
                ax, ay, aw, ah = a
                bx, by, bw, bh = b
                ix = min(ax + aw, bx + bw) - max(ax, bx)
                iy = min(ay + ah, by + bh) - max(ay, by)
                if ix > 1.0 and iy > 1.0:
                    self.err("ER: таблицы/блоки %s и %s пересекаются — раздвиньте их" % (ids[i], ids[j]))
        # смешение с нотацией Чена
        for c in content_vertices:
            st = parse_style(c.get("style") or "")
            if st.get("shape") == "rhombus":
                self.err("ER: ромб %s — смешение с нотацией Чена; в Crow's Foot/IDEF1X связи рисуются линиями"
                         % c.get("id"))
        # определить нотацию по связям
        er_edges = 0
        label_edges = 0
        for e in content_edges:
            st = parse_style(e.get("style") or "")
            sa, ea = st.get("startArrow", ""), st.get("endArrow", "")
            val = (e.get("value") or "").strip()
            if sa in ER_ARROWS or ea in ER_ARROWS:
                er_edges += 1
            elif CARD_RE.match(val):
                label_edges += 1
        if er_edges and label_edges:
            notation = "mixed"
        elif er_edges:
            notation = "crowfoot"
        elif label_edges:
            notation = "labels"
        else:
            notation = None
            self.err("ER: не распознана нотация связей — нужны ER-маркеры Crow's Foot или подписи "
                     "кардинальности вида «1:0..N», «0..1:1», «1:1..N»")
        if notation == "mixed":
            self.err("ER: смешение нотаций — часть связей с ER-маркерами Crow's Foot, часть с текстовыми подписями; "
                     "выберите одну нотацию на схему")
        checked_gap_pairs = set()
        for e in content_edges:
            eid = e.get("id")
            s, t = e.get("source"), e.get("target")
            if not s or not t or s not in rects or t not in rects:
                self.err("ER-связь %s не привязана к двум таблицам (нужны source и target)" % eid)
                continue
            st = parse_style(e.get("style") or "")
            sa, ea = st.get("startArrow", ""), st.get("endArrow", "")
            val = (e.get("value") or "").strip()
            uses_er = sa in ER_ARROWS or ea in ER_ARROWS
            label_ok = bool(CARD_RE.match(val))
            if notation in ("crowfoot", "mixed"):
                if not uses_er:
                    self.err("ER: связь %s без ER-маркеров Crow's Foot (смешение нотаций)" % eid)
                elif sa not in ER_ARROWS or ea not in ER_ARROWS:
                    self.err("ER: связь %s (%s→%s): кардинальность должна быть указана с обеих сторон "
                             "ER-маркерами Crow's Foot" % (eid, s, t))
                if val and label_ok:
                    self.err("ER: связь %s содержит текстовую кардинальность «%s» при нотации Crow's Foot — "
                             "смешение нотаций" % (eid, val))
            if notation in ("labels", "mixed"):
                if uses_er:
                    self.err("ER: связь %s использует ER-стрелки при текстовой нотации — смешение нотаций" % eid)
                elif not label_ok:
                    self.err("ER: связь %s (%s→%s): нужна подпись кардинальности вида 1:0..N, 0..1:1, 1:1..N "
                             "(сейчас %r)" % (eid, s, t, val))
            # общие проверки, как для блок-схем: подпись с offset, ортогональность, зазоры
            if val:
                self._check_label_offset(e, val, prefix="ER: ")
            raw_style = e.get("style") or ""
            if "curved=1" in raw_style or "edgeStyle=entityRelationEdgeStyle" in raw_style:
                self.err("ER: связь %s — криволинейная/неортогональная трассировка запрещена" % eid,
                         code="edge-orthogonal")
            if st.get("orthogonal") not in ("1", "true") and "orthogonalEdgeStyle" not in raw_style:
                self.err("ER: связь %s — не задана ортогональная трассировка (orthogonal=1)" % eid,
                         code="edge-orthogonal")
            g0 = e.find("mxGeometry")
            has_waypoints = bool(g0 is not None and g0.find("Array") is not None
                                 and g0.find("Array").findall("mxPoint"))
            if has_waypoints:
                chain, _ = self._edge_chain(e, rects)
                if chain:
                    for a, b in zip(chain, chain[1:]):
                        if abs(b[0] - a[0]) > 0.5 and abs(b[1] - a[1]) > 0.5:
                            self.err("ER: связь %s — диагональный участок (%.1f,%.1f)→(%.1f,%.1f); "
                                     "нужны только ортогональные отрезки" % (eid, a[0], a[1], b[0], b[1]),
                                     code="edge-orthogonal")
                            break
            pair = tuple(sorted((s, t)))
            if pair not in checked_gap_pairs:
                checked_gap_pairs.add(pair)
                self._check_edge_gap(e, s, t, rects, prefix="ER: ")

    CAT_LABEL = {"gost": "ГОСТ", "method": "методичка", "style": "стиль"}

    def _meta(self, meta_list, idx):
        if idx < len(meta_list):
            return meta_list[idx]
        return ("gost", None)

    def _grouped(self, msgs, metas):
        """Сгруппировать однотипные сообщения по (category, code) для --brief."""
        groups = []
        index = {}
        for i, msg in enumerate(msgs):
            cat, code = self._meta(metas, i)
            key = (cat, code) if code else None
            if key is not None and key in index:
                groups[index[key]]["extra"] += 1
            else:
                entry = {"cat": cat, "code": code, "msg": msg, "extra": 0}
                if key is not None:
                    index[key] = len(groups)
                groups.append(entry)
        return groups

    def _exit_code(self, gost_ok):
        if self.fail_on == "gost":
            return 1 if not gost_ok else 0
        return 1 if self.errors else 0

    def report(self, as_json=False, brief=False):
        cat_counts = {"gost": 0, "method": 0, "style": 0}
        for cat, _ in self._err_meta:
            cat_counts[cat] = cat_counts.get(cat, 0) + 1
        gost_ok = (cat_counts.get("gost", 0) + cat_counts.get("method", 0)) == 0
        if as_json:
            errors = [{"category": self._meta(self._err_meta, i)[0],
                       "code": self._meta(self._err_meta, i)[1],
                       "message": m} for i, m in enumerate(self.errors)]
            warnings = [{"category": self._meta(self._warn_meta, i)[0],
                         "code": self._meta(self._warn_meta, i)[1],
                         "message": m} for i, m in enumerate(self.warnings)]
            print(json.dumps({
                "file": str(self.path), "kind": self.kind, "standalone": self.standalone,
                "gost_edition": self.gost_edition, "fail_on": self.fail_on,
                "ok": not self.errors, "gost_ok": gost_ok,
                "counts": {"errors": len(errors), "warnings": len(warnings),
                           "by_category": cat_counts},
                "errors": errors, "warnings": warnings, "info": self.info,
            }, ensure_ascii=False, indent=2))
            return self._exit_code(gost_ok)
        if brief:
            print("Проверка: %s (%s)%s — ошибок %d, предупреждений %d" % (
                self.path, self.kind, " [standalone]" if self.standalone else "",
                len(self.errors), len(self.warnings)))
            for g in self._grouped(self.errors, self._err_meta):
                extra = (" (+ ещё %d однотипных)" % g["extra"]) if g["extra"] else ""
                print("  ❌ [%s] %s%s" % (self.CAT_LABEL.get(g["cat"], g["cat"]), g["msg"], extra))
            for g in self._grouped(self.warnings, self._warn_meta):
                extra = (" (+ ещё %d однотипных)" % g["extra"]) if g["extra"] else ""
                print("  ⚠️ [%s] %s%s" % (self.CAT_LABEL.get(g["cat"], g["cat"]), g["msg"], extra))
            print("Соответствие ГОСТ/методичке: %s; ошибок %d (ГОСТ %d, методичка %d, стиль %d), "
                  "предупреждений %d; fail-on=%s." % (
                      "PASS" if gost_ok else "FAIL", len(self.errors),
                      cat_counts.get("gost", 0), cat_counts.get("method", 0),
                      cat_counts.get("style", 0), len(self.warnings), self.fail_on))
            return self._exit_code(gost_ok)
        print("Проверка:", self.path, "(вид:", self.kind + (", самостоятельный документ" if self.standalone else ""), ")")
        for i in self.info:
            print("  •", i)
        if self.errors:
            print("ОШИБКИ (%d):" % len(self.errors))
            for i, e in enumerate(self.errors):
                cat = self._meta(self._err_meta, i)[0]
                print("  ❌ [%s] %s" % (self.CAT_LABEL.get(cat, cat), e))
        if self.warnings:
            print("ПРЕДУПРЕЖДЕНИЯ (%d):" % len(self.warnings))
            for i, w in enumerate(self.warnings):
                cat = self._meta(self._warn_meta, i)[0]
                print("  ⚠️ [%s] %s" % (self.CAT_LABEL.get(cat, cat), w))
        if not self.errors:
            print("Итог: ошибок нет%s." % (" (есть предупреждения)" if self.warnings else ""))
        else:
            print("Итог: ошибок %d, предупреждений %d; соответствие ГОСТ/методичке: %s." % (
                len(self.errors), len(self.warnings), "PASS" if gost_ok else "FAIL"))
        return self._exit_code(gost_ok)


def main():
    p = argparse.ArgumentParser(description="Валидатор Draw.io по ГОСТ / анти-слоп")
    p.add_argument("file", help=".drawio файл")
    p.add_argument("--kind", choices=["block", "scheme", "drawing", "er", "demo"], default="block")
    p.add_argument("--standalone", action="store_true", help="самостоятельный документ ЕСКД (рамка обязательна)")
    p.add_argument("--font", default=DEFAULT_FONT, help="допустимое семейство шрифта")
    p.add_argument("--allow-multiple-ends", action="store_true", help="разрешить несколько «Конец»")
    p.add_argument("--allow-synthetic-italic", action="store_true",
                   help="разрешить синтетический fontStyle=2 для шрифтов без наклонного TTF "
                        "(GOST Type BU, GOST type A/B; предупреждение вместо ошибки) — только по "
                        "явному согласию пользователя")
    p.add_argument("--json", action="store_true", help="вывод в JSON (компактно для агента)")
    p.add_argument("--brief", action="store_true", help="краткий вывод: только ошибки/предупреждения и итог")
    p.add_argument("--gost-edition", choices=["auto", "2006", "2023"], default="auto",
                   help="редакция 2.104: auto (из метаданных файла, иначе 2006), 2006 или 2023")
    p.add_argument("--fail-on", choices=["any", "gost"], default="any",
                   help="any — ошибка при любых ошибках (включая стиль); gost — код 1 только при "
                        "нарушениях ГОСТ/методички (стиль не блокирует приёмку)")
    args = p.parse_args()
    v = Validator(args.file, args.kind, args.standalone, args.font, args.allow_multiple_ends,
                  args.gost_edition, args.fail_on, args.allow_synthetic_italic)
    v.runs()
    sys.exit(v.report(args.json, args.brief))


if __name__ == "__main__":
    main()
