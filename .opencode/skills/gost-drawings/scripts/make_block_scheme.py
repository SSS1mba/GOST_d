#!/usr/bin/env python3
"""Генератор блок-схемы алгоритма по ГОСТ 19.701-90 в формате Draw.io.

Вход — JSON-описание (nodes, edges, опционально frame/format/orientation).
Выход — .drawio со слоями «Рамка» (если задана рамка через engineering-frame)
и «Содержимое». Стиль: монохром, GOST Type BU (или выбранный шрифт), стандартные символы,
ортогональные линии 0,38 мм, один «Конец» (если не разрешено иное).

Пример:
  python -B make_block_scheme.py --spec assets/examples/example_flowchart.json --output out.drawio
"""
import argparse
import importlib.util
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    from fontTools.ttLib import TTFont
except Exception:  # pragma: no cover
    TTFont = None

sys.dont_write_bytecode = True

K = 100.0 / 25.4          # drawio px (1/100 дюйма) в 1 мм
FONT = "GOST Type BU"
FONT_STYLE = 0
FONT_FILE = "GOST_BU.TTF"
FONT_FILES = {
    "GOST Type BU": "GOST_BU.TTF",
    "ГОСТ тип А": "ГОСТ тип А.ttf",
    "ГОСТ тип В": "ГОСТ тип В.ttf",
    "GOST type A": "GOST.TTF",
    "GOST type B": "GOST_0.TTF",
}
FONT_ITALIC = {
    "ГОСТ тип А": "ГОСТ тип А наклонный.ttf",
    "ГОСТ тип В": "ГОСТ тип В наклонный.ttf",
}
DEFAULT_CAP_RATIO = 1002.0 / 1460.0
STROKE = 1.5              # px ≈ 0.38 мм (ГОСТ 2.701-2008: 0.2–1.0 мм, рек. 0.3–0.4)
FILL = "#F2F2F2"
WHITE = "#FFFFFF"
STROKE_COLOR = "#5E5E5E"
EDGE_COLOR = "#303030"
TEXT_COLOR = "#202020"

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
ENGINEERING_FRAME = SKILL_DIR.parent / "engineering-frame" / "scripts" / "make_frame.py"
OWN_FONT = SKILL_DIR / "assets" / "font" / FONT_FILE
ENGINEERING_FONT = SKILL_DIR.parent / "engineering-frame" / "assets" / "font" / FONT_FILE

_FONT_CACHE = None


def _font_filename():
    if FONT_STYLE == 2 and FONT in FONT_ITALIC:
        return FONT_ITALIC[FONT]
    return FONT_FILES.get(FONT, FONT_FILE)


def _font_path():
    fn = _font_filename()
    for base in (SKILL_DIR, SKILL_DIR.parent / "engineering-frame", SKILL_DIR.parent / "gost-check"):
        p = base / "assets" / "font" / fn
        if p.exists():
            return p
    return None


def _cap_ratio(f):
    try:
        cmap = f.getBestCmap() or {}
        upm = f["head"].unitsPerEm
        for cp in (0x41D, 0x48):
            gn = cmap.get(cp)
            if gn:
                y = getattr(f["glyf"][gn], "yMax", 0) or 0
                if 0.4 <= y / float(upm) <= 0.9:
                    return y / float(upm)
    except Exception:
        pass
    return DEFAULT_CAP_RATIO


def _font_metrics():
    global _FONT_CACHE
    if _FONT_CACHE is None:
        _FONT_CACHE = {}
        if TTFont:
            for p in (_font_path(), OWN_FONT, ENGINEERING_FONT):
                if p and p.exists():
                    try:
                        f = TTFont(str(p))
                        _FONT_CACHE = {"cmap": f.getBestCmap(), "hmtx": f["hmtx"],
                                       "upm": f["head"].unitsPerEm, "cap_ratio": _cap_ratio(f)}
                        break
                    except Exception:
                        pass
    return _FONT_CACHE


def row_px(h_mm):
    """Размер шрифта в px для высоты прописных h (мм) по capHeight/em выбранного TTF."""
    m = _font_metrics()
    ratio = m.get("cap_ratio", DEFAULT_CAP_RATIO) if m else DEFAULT_CAP_RATIO
    return h_mm / (ratio * 0.254)


FS_MAIN = 20              # 3,5 мм: пересчитывается под выбранный шрифт в _refresh_font_globals()
FS_SMALL = 14             # 2,5 мм


def _refresh_font_globals():
    global FS_MAIN, FS_SMALL, _FONT_CACHE
    _FONT_CACHE = None
    FS_MAIN = int(round(row_px(3.5)))
    FS_SMALL = int(round(row_px(2.5)))


def text_width(text, fs):
    """Ширина строки в drawio px по метрикам выбранного шрифта (или оценка, если fonttools нет)."""
    m = _font_metrics()
    if m:
        adv = 0.0
        for ch in str(text):
            g = m["cmap"].get(ord(ch))
            adv += m["hmtx"][g][0] if g is not None else m["upm"] * 0.55
        return adv / m["upm"] * fs
    return len(str(text)) * 0.55 * fs


def wrap_text_lines(text, fs, max_w):
    out = []
    for para in str(text).split("\n"):
        words = para.split()
        if not words:
            out.append("")
            continue
        line = words[0]
        for w in words[1:]:
            cand = line + " " + w
            if text_width(cand, fs) <= max_w:
                line = cand
            else:
                out.append(line)
                line = w
        out.append(line)
    return out

NODE_TYPES = {
    "terminator": (220, 58, "terminator"),
    "process": (280, 76, "process"),
    "decision": (260, 108, "decision"),
    "data": (260, 64, "data"),
    "predefined": (280, 76, "predefined"),
    "connector": (48, 48, "connector"),
}

FORMATS_SUPPORTED = ("A4", "A3", "A2", "A1", "A0")
ORIENTATIONS = ("portrait", "landscape")
SIDES_OUT = ("right", "bottom")
SIDES_IN = ("left", "top")


class SpecError(Exception):
    pass


def node_style(kind, font_px=None):
    if font_px is None:
        font_px = FS_MAIN
    base = ("html=0;whiteSpace=wrap;fontFamily=%s;fontSize=%d;fontStyle=%d;fontColor=%s;"
            "align=center;verticalAlign=middle;strokeWidth=%s;strokeColor=%s;"
            % (FONT, font_px, FONT_STYLE, TEXT_COLOR, STROKE, STROKE_COLOR))
    if kind == "terminator":
        return "shape=rectangle;rounded=1;arcSize=50;fillColor=%s;" % WHITE + base
    if kind == "process":
        return "shape=rectangle;rounded=0;fillColor=%s;" % FILL + base
    if kind == "decision":
        return "shape=rhombus;fillColor=%s;" % FILL + base
    if kind == "data":
        return ("shape=parallelogram;perimeter=parallelogramPerimeter;fixedSize=1;size=16;"
                "fillColor=%s;" % FILL + base)
    if kind == "predefined":
        return ("shape=process;perimeter=processPerimeter;fillColor=%s;" % FILL + base)
    if kind == "connector":
        return "shape=ellipse;perimeter=ellipsePerimeter;fillColor=%s;" % WHITE + base
    raise SpecError("неизвестный тип блока: %s" % kind)


def port_point(rect, side):
    x, y, w, h = rect
    return {
        "top": (x + w / 2.0, y, 0.5, 0.0),
        "right": (x + w, y + h / 2.0, 1.0, 0.5),
        "bottom": (x + w / 2.0, y + h, 0.5, 1.0),
        "left": (x, y + h / 2.0, 0.0, 0.5),
    }[side]


def auto_route(sr, tr):
    """Вернуть (from_side, to_side, waypoints) по ГОСТ 19.701-90 п. 4.2.4:
    выход справа/снизу, вход слева/сверху; только ортогональные отрезки."""
    sx, sy, sw, sh = sr
    tx, ty, tw, th = tr
    scx, scy = sx + sw / 2.0, sy + sh / 2.0
    tcx, tcy = tx + tw / 2.0, ty + th / 2.0
    if abs(scx - tcx) < 1.0 and tcy > scy:
        return "bottom", "top", []
    if abs(scy - tcy) < 1.0 and tcx > scx:
        return "right", "left", []
    if abs(scy - tcy) < 1.0 and tcx < scx:
        sp = port_point(sr, "bottom")
        tp = port_point(tr, "left")
        yb = max(sy + sh, ty + th) + 24
        xl = min(sx, tx) - 30
        return "bottom", "left", [(sp[0], yb), (xl, yb), (xl, tp[1])]
    if tcy > scy:  # цель ниже
        if tcx > scx + 1.0:
            sp = port_point(sr, "right")
            tp = port_point(tr, "left")
            if tp[0] > sp[0]:
                mx = (sp[0] + tp[0]) / 2.0
                return "right", "left", [(mx, sp[1]), (mx, tp[1])]
            # горизонтальное перекрытие — обходим справа
            xr = max(sx + sw, tx + tw) + 28
            yt = ty - 24
            return "right", "top", [(xr, sp[1]), (xr, yt), (tp[0], yt)]
        if tcx < scx - 1.0:
            sp = port_point(sr, "bottom")
            tp = port_point(tr, "left")
            yb = max(sy + sh, ty + th) + 24
            xl = min(sx, tx) - 30
            return "bottom", "left", [(sp[0], yb), (xl, yb), (xl, tp[1])]
        return "bottom", "top", []
    # цель выше (цикл/возврат)
    sp = port_point(sr, "right")
    if tcx > scx + 1.0 and tx > sx + sw:
        tp = port_point(tr, "left")
        mx = (sp[0] + tp[0]) / 2.0
        return "right", "left", [(mx, sp[1]), (mx, tp[1])]
    tp = port_point(tr, "top")
    xr = max(sx + sw, tx + tw) + 28
    yt = min(sy, ty) - 24
    return "right", "top", [(xr, sp[1]), (xr, yt), (tp[0], yt)]


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:
        raise SpecError("не удалось прочитать JSON %s: %s" % (path, exc))


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise SpecError("JSON должен быть объектом")
    nodes_in = spec.get("nodes")
    if not isinstance(nodes_in, list) or not nodes_in:
        raise SpecError("нужен непустой массив nodes")
    nodes = {}
    order = []
    for n in nodes_in:
        if not isinstance(n, dict):
            raise SpecError("node должен быть объектом")
        nid = n.get("id")
        if not nid:
            raise SpecError("у блока нет id")
        if nid in nodes:
            raise SpecError("повторяющийся id блока: %s" % nid)
        typ = n.get("type", "process")
        if typ not in NODE_TYPES:
            raise SpecError("блок %s: неизвестный type=%r (доступно: %s)"
                            % (nid, typ, ", ".join(NODE_TYPES)))
        text = n.get("text", "")
        if not str(text).strip():
            raise SpecError("блок %s: пустой text" % nid)
        dw, dh, _ = NODE_TYPES[typ]
        if "w" in n or "h" in n:
            try:
                w = float(n.get("w", dw))
                h = float(n.get("h", dh))
            except (TypeError, ValueError):
                raise SpecError("блок %s: w/h должны быть числами" % nid)
        else:
            w, h = float(dw), float(dh)
            if typ != "connector":
                # авто-размер по тексту (метрики выбранного шрифта), если w/h не заданы вручную
                max_word = max((text_width(word, FS_MAIN) for word in str(text).split()), default=0.0)
                if max_word > w - 24:
                    w = min(440.0, math.ceil(max_word + 28))
                lines = wrap_text_lines(text, FS_MAIN, w - 24)
                need_h = len(lines) * FS_MAIN * 1.28 + 18
                h = max(h, math.ceil(need_h))
        if w <= 0 or h <= 0:
            raise SpecError("блок %s: w/h должны быть > 0" % nid)
        if typ == "connector" and abs(w - h) > 0.01:
            d = max(w, h)
            w = h = d
        try:
            col = int(n.get("col", 0))
            row = int(n.get("row", len(order)))
        except (TypeError, ValueError):
            raise SpecError("блок %s: col/row должны быть целыми" % nid)
        nodes[nid] = {
            "id": nid, "type": typ, "text": str(text),
            "w": w, "h": h, "col": col, "row": row,
        }
        order.append(nid)
    # раскладываем по колонкам/строкам (потом центрируем/сдвигаем)
    layout = spec.get("layout", {})
    if not isinstance(layout, dict):
        raise SpecError("layout должен быть объектом")
    explicit_col = "col_pitch" in layout
    explicit_row = "row_pitch" in layout
    try:
        col_pitch = float(layout["col_pitch"]) if explicit_col else 0.0
        row_pitch = float(layout["row_pitch"]) if explicit_row else 0.0
    except (TypeError, ValueError):
        raise SpecError("layout.col_pitch/row_pitch должны быть числами")
    rows_h = {}
    cols_w = {}
    for n in nodes.values():
        rows_h[n["row"]] = max(rows_h.get(n["row"], 0.0), n["h"])
        cols_w[n["col"]] = max(cols_w.get(n["col"], 0.0), n["w"])
    if not explicit_row:
        for r in range(min(rows_h), max(rows_h)):
            row_pitch = max(row_pitch, rows_h.get(r, 0.0) / 2.0 + rows_h.get(r + 1, 0.0) / 2.0 + 50.0)
        row_pitch = max(row_pitch, 80.0)
    if not explicit_col:
        for c in range(min(cols_w), max(cols_w)):
            col_pitch = max(col_pitch, cols_w.get(c, 0.0) / 2.0 + cols_w.get(c + 1, 0.0) / 2.0 + 70.0)
        col_pitch = max(col_pitch, 120.0)
    if col_pitch <= 0 or row_pitch <= 0:
        raise SpecError("layout.col_pitch/row_pitch должны быть > 0")
    for nid in order:
        n = nodes[nid]
        cx = n["col"] * col_pitch
        cy = n["row"] * row_pitch
        n["x"] = cx - n["w"] / 2.0
        n["y"] = cy - n["h"] / 2.0
        n["cx"], n["cy"] = cx, cy
    edges = []
    for i, e in enumerate(spec.get("edges", [])):
        if not isinstance(e, dict):
            raise SpecError("edge должен быть объектом")
        a, b = e.get("from"), e.get("to")
        if a not in nodes:
            raise SpecError("edge %d: нет блока from=%r" % (i + 1, a))
        if b not in nodes:
            raise SpecError("edge %d: нет блока to=%r" % (i + 1, b))
        if a == b and not e.get("points"):
            raise SpecError("edge %d: петля %s→%s без waypoints" % (i + 1, a, b))
        fs, ts = e.get("from_side"), e.get("to_side")
        if fs is not None and fs not in SIDES_OUT:
            raise SpecError("edge %d: from_side=%r недопустим — по ГОСТ 19.701-90 п. 4.2.4 "
                            "выход только справа (right) или снизу (bottom)" % (i + 1, fs))
        if ts is not None and ts not in SIDES_IN:
            raise SpecError("edge %d: to_side=%r недопустим — по ГОСТ 19.701-90 п. 4.2.4 "
                            "вход только слева (left) или сверху (top)" % (i + 1, ts))
        try:
            pts = [(float(p[0]), float(p[1])) for p in e.get("points", [])]
        except (TypeError, ValueError, IndexError):
            raise SpecError("edge %d: points должны быть списком пар чисел [x, y]" % (i + 1))
        edges.append({
            "from": a, "to": b,
            "label": str(e.get("label", "") or ""),
            "from_side": fs,
            "to_side": ts,
            "points": pts,
            "waypoints": [],
        })
    # структурные проверки ГОСТ 19.701-90
    incoming = {nid: 0 for nid in nodes}
    outgoing = {nid: [] for nid in nodes}
    for i, e in enumerate(edges):
        incoming[e["to"]] += 1
        outgoing[e["from"]].append((i, e))
    starts, ends = [], []
    connector_labels = []
    for nid, n in nodes.items():
        low = n["text"].casefold()
        if n["type"] == "terminator":
            if "начало" in low or low.strip() == "start":
                starts.append(nid)
            if "конец" in low or low.strip() == "end":
                ends.append(nid)
        if n["type"] == "connector":
            connector_labels.append(n["text"].strip())
    if len(starts) != 1:
        raise SpecError("должен быть ровно один блок «Начало» (сейчас %d)" % len(starts))
    allow_multi = bool(spec.get("allow_multiple_ends", False))
    if len(ends) == 0:
        raise SpecError("нет блока «Конец»")
    if len(ends) > 1 and not allow_multi:
        raise SpecError("несколько блоков «Конец» (%d): оставьте один «Конец» и сведите ветви "
                        "к нему стрелками (вход слева/сверху); соединитель с одинаковой меткой — "
                        "только если стрелку провести нельзя; либо укажите allow_multiple_ends=true, "
                        "если так требует методичка" % len(ends))
    # соединители — парами с одинаковой меткой
    seen = {}
    for lab in connector_labels:
        if not lab:
            raise SpecError("соединитель без метки (нужна пара с одинаковым номером/буквой)")
        seen[lab] = seen.get(lab, 0) + 1
    for lab, cnt in seen.items():
        if cnt < 2 or cnt % 2 != 0:
            raise SpecError("соединитель «%s» не имеет пары (встречается %d раз)" % (lab, cnt))
    for nid, n in nodes.items():
        if n["type"] == "decision":
            if incoming[nid] != 1:
                raise SpecError("ромб «Решение» %s: вход должен быть один (п. 3.2.2.4), сейчас %d"
                                % (nid, incoming[nid]))
            if len(outgoing[nid]) < 2:
                raise SpecError("ромб «Решение» %s: нужно минимум 2 выхода" % nid)
            for i, e in outgoing[nid]:
                if not e["label"].strip():
                    raise SpecError("у выхода из ромба %s (edge %d → %s) нет подписи условия "
                                    "(«Да»/«Нет»; п. 4.3.1.2)" % (nid, i + 1, e["to"]))
    return nodes, edges, order


def shift_geometry(nodes, edges, dx, dy):
    for n in nodes.values():
        n["x"] += dx
        n["y"] += dy
        n["cx"] += dx
        n["cy"] += dy
    for e in edges:
        e["points"] = [(x + dx, y + dy) for x, y in e["points"]]
        e["waypoints"] = [(x + dx, y + dy) for x, y in e["waypoints"]]


def compute_edges(nodes, edges):
    for e in edges:
        sr = (nodes[e["from"]]["x"], nodes[e["from"]]["y"],
              nodes[e["from"]]["w"], nodes[e["from"]]["h"])
        tr = (nodes[e["to"]]["x"], nodes[e["to"]]["y"],
              nodes[e["to"]]["w"], nodes[e["to"]]["h"])
        if e["from_side"] or e["to_side"]:
            fs = e["from_side"] or "bottom"
            ts = e["to_side"] or "top"
            if fs not in SIDES_OUT or ts not in SIDES_IN:
                raise SpecError("недопустимая сторона выхода/входа: выход только right|bottom, "
                                "вход только left|top (ГОСТ 19.701-90 п. 4.2.4)")
            sp = port_point(sr, fs)
            tp = port_point(tr, ts)
            pts = []
            if e["points"]:
                pts = list(e["points"])
            else:
                if fs in ("left", "right") and ts in ("left", "right"):
                    mx = (sp[0] + tp[0]) / 2.0
                    pts = [(mx, sp[1]), (mx, tp[1])]
                elif fs in ("top", "bottom") and ts in ("top", "bottom"):
                    my = (sp[1] + tp[1]) / 2.0
                    pts = [(sp[0], my), (tp[0], my)]
                else:
                    pts = [(tp[0], sp[1])]
        else:
            fs, ts, pts = auto_route(sr, tr)
            if e["points"]:
                pts = list(e["points"])
        sp = port_point(sr, fs)
        tp = port_point(tr, ts)
        chain = [(sp[0], sp[1])] + list(pts) + [(tp[0], tp[1])]
        for j, (a, b) in enumerate(zip(chain, chain[1:])):
            if abs(b[0] - a[0]) > 0.01 and abs(b[1] - a[1]) > 0.01:
                raise SpecError("линия %s→%s: отрезок %d (%.1f,%.1f)→(%.1f,%.1f) не ортогонален — "
                                "по ГОСТ 2.701-2008 п. 5.5.2 только горизонтальные/вертикальные отрезки"
                                % (e["from"], e["to"], j + 1, a[0], a[1], b[0], b[1]))
        e["from_side"], e["to_side"] = fs, ts
        e["waypoints"] = pts


def get_bbox(nodes, edges=None):
    xs = [n["x"] for n in nodes.values()] + [n["x"] + n["w"] for n in nodes.values()]
    ys = [n["y"] for n in nodes.values()] + [n["y"] + n["h"] for n in nodes.values()]
    for e in edges or []:
        for x, y in e.get("waypoints", []):
            xs.append(x)
            ys.append(y)
    return min(xs), min(ys), max(xs), max(ys)


def check_min_gaps(nodes, edges):
    for e in edges:
        a, b = nodes[e["from"]], nodes[e["to"]]
        dx = max(b["x"] - (a["x"] + a["w"]), a["x"] - (b["x"] + b["w"]), 0.0)
        dy = max(b["y"] - (a["y"] + a["h"]), a["y"] - (b["y"] + b["h"]), 0.0)
        gap = math.hypot(dx, dy)
        if gap < 28.0:
            raise SpecError(
                "блоки %s→%s слишком близко (зазор %.0f px ≈ %.1f мм) — стрелка закрывает линию; "
                "увеличьте layout.row_pitch/col_pitch (рекомендуется ≥ 40–50 px)"
                % (e["from"], e["to"], gap, gap * 25.4 / 100.0))


def load_engineering_frame():
    if not ENGINEERING_FRAME.exists():
        raise SpecError("для рамки нужен скилл engineering-frame: не найден %s" % ENGINEERING_FRAME)
    spec = importlib.util.spec_from_file_location("engineering_frame_make_frame", str(ENGINEERING_FRAME))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_frame_layer(frame_spec, fmt, orientation):
    mf = load_engineering_frame()
    form = str(frame_spec.get("form", "1"))
    if form not in ("1", "2a"):
        raise SpecError("форма рамки %r не поддерживается (доступно 1, 2a)" % form)
    title = frame_spec.get("title", "")
    if isinstance(title, str):
        title = [title] if title else []
    org = frame_spec.get("org", [])
    if isinstance(org, str):
        org = [org]
    font_file = frame_spec.get("font_file") or str(_font_path() or "")
    args = argparse.Namespace(
        format=fmt, orientation=orientation, gost=str(frame_spec.get("gost", "ГОСТ Р 2.104-2023")), form=form,
        designation=str(frame_spec.get("designation", "")),
        designation_line2=str(frame_spec.get("designation_line2", "")),
        title=[str(t) for t in title],
        razrab=str(frame_spec.get("razrab", "")),
        prov=str(frame_spec.get("prov", "")),
        tcontrol=str(frame_spec.get("tcontrol", "")),
        ncontrol=str(frame_spec.get("ncontrol", "")),
        utv=str(frame_spec.get("utv", "")),
        litera=str(frame_spec.get("litera", "")),
        mass=str(frame_spec.get("mass", "")),
        scale=str(frame_spec.get("scale", "1:1")),
        version=str(frame_spec.get("version", "")),
        sheet=str(frame_spec.get("sheet", "")),
        total_sheets=str(frame_spec.get("total_sheets", "")),
        org=[str(o) for o in org],
        font_family=FONT,
        font_file=font_file,
        allow_empty_fields=bool(frame_spec.get("allow_empty_fields", False)),
        frame_style=str(frame_spec.get("frame_style", frame_spec.get("style", "full"))),
        font_style=int(frame_spec.get("font_style", FONT_STYLE)),
    )
    fb, w_mm, h_mm = mf.build_frame(args)
    return fb.cells, w_mm, h_mm, (55.0 if form == "1" else 15.0)


def make_legend(spec, fs=None):
    if fs is None:
        fs = FS_SMALL
    legend = spec.get("legend")
    if not legend:
        return None
    if isinstance(legend, dict):
        title = legend.get("title", "Условные обозначения")
        items = legend.get("items") or []
        texts = ([str(title)] if title else []) + [str(x) for x in items]
    elif isinstance(legend, list):
        texts = [str(x) for x in legend]
    else:
        raise SpecError("legend должен быть объектом {title, items} или массивом строк")
    if not texts:
        raise SpecError("legend пуст")
    max_w = max(text_width(t, fs) for t in texts)
    return {
        "text": "\n".join(texts),
        "w": max(220.0, math.ceil(max_w + 30)),
        "h": math.ceil(len(texts) * fs * 1.35 + 24),
    }


def build_drawio(spec, out_path):
    nodes, edges, order = validate_spec(spec)
    fmt = spec.get("format", "A4")
    orientation = spec.get("orientation", "portrait")
    frame_spec = spec.get("frame")
    if isinstance(frame_spec, dict) and "format" in frame_spec:
        fmt = frame_spec.get("format", fmt)
    if isinstance(frame_spec, dict) and "orientation" in frame_spec:
        orientation = frame_spec.get("orientation", orientation)
    frame_gost = str((frame_spec or {}).get("gost", "ГОСТ Р 2.104-2023")) if isinstance(frame_spec, dict) else ""
    compute_edges(nodes, edges)
    check_min_gaps(nodes, edges)
    legend = make_legend(spec)
    legend_rect = None
    frame_cells = []
    if isinstance(frame_spec, dict) and frame_spec.get("enabled", True):
        if fmt not in FORMATS_SUPPORTED:
            raise SpecError("формат %r не поддерживается для рамки (доступно: %s)"
                            % (fmt, ", ".join(FORMATS_SUPPORTED)))
        if orientation not in ORIENTATIONS:
            raise SpecError("orientation=%r недопустима (portrait|landscape)" % orientation)
        for key in ("designation", "title", "org"):
            val = frame_spec.get(key)
            if not val or (isinstance(val, list) and not any(str(x).strip() for x in val)):
                raise SpecError("в рамке не заполнено поле «%s» — укажите designation, title, org" % key)
        if fmt == "A4" and orientation == "landscape":
            print("ВНИМАНИЕ: ГОСТ 2.104 (2006/Р 2.104-2023) — на А4 основную надпись располагают вдоль короткой стороны листа")
        try:
            frame_cells, w_mm, h_mm, title_h = build_frame_layer(frame_spec, fmt, orientation)
        except ValueError as exc:
            raise SpecError(str(exc))
        x0, y0, x1, y1 = get_bbox(nodes, edges)
        bw, bh = x1 - x0, y1 - y0
        form = str(frame_spec.get("form", "1"))
        frame_style = str(frame_spec.get("frame_style", frame_spec.get("style", "full")))
        full_frame = frame_style == "full"
        portrait_band = fmt != "A4" and h_mm > w_mm
        band_h = 7.0 if form == "1" else 14.0
        left_edge = (20.0 if fmt == "A4" else 32.0) if full_frame else 20.0
        right_reserve = (14.0 if full_frame else band_h) if portrait_band else 0.0
        right_edge = w_mm - 5.0 - right_reserve
        safe_x0 = (left_edge + 4.0) * K
        safe_y0 = (5.0 + (14.0 if full_frame else band_h) + 4.0) * K
        safe_x1 = (right_edge - 4.0) * K
        bottom_reserve = (5.0 + title_h + (8.0 if form == "1" and full_frame else 0.0))
        safe_y1 = (h_mm - 5.0 - bottom_reserve - 4.0) * K
        if bw > safe_x1 - safe_x0 or bh > safe_y1 - safe_y0:
            raise SpecError(
                "схема (%.1f×%.1f px) не помещается в свободную область листа %s %s (%.1f×%.1f px); "
                "увеличьте формат или уменьшите шаг сетки/число колонок"
                % (bw, bh, fmt, orientation, safe_x1 - safe_x0, safe_y1 - safe_y0))
        dx = safe_x0 + (safe_x1 - safe_x0 - bw) / 2.0 - x0
        dy = safe_y0 + (safe_y1 - safe_y0 - bh) / 2.0 - y0
        shift_geometry(nodes, edges, dx, dy)
        # дополнительные графы 26-29/34 (или только 26 в упрощённой форме)
        if portrait_band:
            if form == "1":
                band_w = 14.0 if full_frame else 7.0
                band_len = 137.0 if full_frame else 70.0
            else:
                band_w, band_len = 14.0, 70.0
            gx0, gy0 = (w_mm - 5.0 - band_w) * K, 5.0 * K
            gx1, gy1 = (w_mm - 5.0) * K, (5.0 + band_len) * K
        else:
            band_w = 137.0 if (full_frame and form == "1") else 70.0
            band_visual_h = 14.0 if (form == "2a" or (full_frame and form == "1")) else 7.0
            gx0, gy0 = 20.0 * K, 5.0 * K
            gx1, gy1 = (20.0 + band_w) * K, (5.0 + band_visual_h) * K
        pad = 2.0 * K
        bx0, by0, bx1, by1 = get_bbox(nodes, edges)
        if bx0 < gx1 + pad and bx1 > gx0 - pad and by0 < gy1 + pad and by1 > gy0 - pad:
            need_dy = gy1 + pad - by0
            need_dx = gx1 + pad - bx0
            if by1 + need_dy <= safe_y1:
                shift_geometry(nodes, edges, 0, need_dy)
            elif bx1 + need_dx <= safe_x1:
                shift_geometry(nodes, edges, need_dx, 0)
            else:
                raise SpecError("схема пересекает дополнительные графы 26-29/34 и не помещается "
                                "в оставшейся области листа — увеличьте формат или уменьшите схему")
        if legend:
            bx0, by0, bx1, by1 = get_bbox(nodes, edges)
            lx = max(safe_x0, bx0)
            ly = by1 + 24.0
            lw = min(legend["w"], safe_x1 - lx)
            if lx + lw > safe_x1 + 0.1 or ly + legend["h"] > safe_y1 + 0.1:
                raise SpecError("схема + условные обозначения не помещаются в лист — увеличьте формат "
                                "или сократите легенду")
            legend_rect = (lx, ly, lw, legend["h"])
        page_w, page_h = w_mm * K, h_mm * K
    else:
        x0, y0, x1, y1 = get_bbox(nodes, edges)
        margin = 24.0
        shift_geometry(nodes, edges, margin - x0, margin - y0)
        page_w = (x1 - x0) + 2 * margin
        page_h = (y1 - y0) + 2 * margin
        if legend:
            bx0, by0, bx1, by1 = get_bbox(nodes, edges)
            lx = margin
            ly = by1 + 36.0
            lw = legend["w"]
            legend_rect = (lx, ly, lw, legend["h"])
            page_w = max(page_w, lx + lw + margin)
            page_h = max(page_h, ly + legend["h"] + margin)
        frame_cells = []

    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "type": "device", "compressed": "false"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": "gost-block-scheme",
                                                "name": str(spec.get("name", "Блок-схема"))})
    model_attrs = {
        "dx": "1000", "dy": "800", "grid": "1", "gridSize": "10", "guides": "1",
        "tooltips": "1", "connect": "1", "arrows": "1", "fold": "1", "page": "1",
        "pageScale": "1", "pageWidth": "%.2f" % page_w, "pageHeight": "%.2f" % page_h,
        "background": "#FFFFFF", "math": "0", "shadow": "0",
    }
    if frame_cells:
        if frame_gost:
            model_attrs["gost"] = frame_gost
        model_attrs["frameStyle"] = str(
            frame_spec.get("frame_style", frame_spec.get("style", "full")))
    model = ET.SubElement(diagram, "mxGraphModel", model_attrs)
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    if frame_cells:
        ET.SubElement(root, "mxCell", {"id": "frame-layer", "value": "Рамка", "parent": "0"})
    ET.SubElement(root, "mxCell", {"id": "content-layer", "value": "Содержимое", "parent": "0"})
    for c in frame_cells:
        root.append(c)
    for nid in order:
        n = nodes[nid]
        fs = FS_MAIN
        c = ET.Element("mxCell", {"id": "node-" + str(nid), "parent": "content-layer", "vertex": "1",
                                  "value": n["text"], "style": node_style(n["type"], fs)})
        ET.SubElement(c, "mxGeometry", {"x": "%.2f" % n["x"], "y": "%.2f" % n["y"],
                                        "width": "%.2f" % n["w"], "height": "%.2f" % n["h"],
                                        "as": "geometry"})
        root.append(c)
    for i, e in enumerate(edges):
        eid = "edge-%d" % (i + 1)
        sp = port_point((nodes[e["from"]]["x"], nodes[e["from"]]["y"],
                         nodes[e["from"]]["w"], nodes[e["from"]]["h"]), e["from_side"])
        tp = port_point((nodes[e["to"]]["x"], nodes[e["to"]]["y"],
                         nodes[e["to"]]["w"], nodes[e["to"]]["h"]), e["to_side"])
        style = ("noEdgeStyle=1;rounded=0;orthogonal=1;strokeColor=%s;strokeWidth=%s;"
                 "startArrow=none;endArrow=block;startSize=11;endSize=11;startFill=0;endFill=1;"
                 "dashed=0;exitPerimeter=0;entryPerimeter=0;exitX=%s;exitY=%s;entryX=%s;entryY=%s;"
                 "fontFamily=%s;fontSize=%d;fontStyle=%d;fontColor=%s;labelBackgroundColor=#FFFFFF;"
                 % (EDGE_COLOR, STROKE, sp[2], sp[3], tp[2], tp[3], FONT, FS_SMALL, FONT_STYLE, TEXT_COLOR))
        attrs = {"id": eid, "parent": "content-layer", "edge": "1",
                 "source": "node-" + str(e["from"]), "target": "node-" + str(e["to"]),
                 "style": style}
        if e["label"].strip():
            attrs["value"] = e["label"].strip()
        c = ET.Element("mxCell", attrs)
        g = ET.SubElement(c, "mxGeometry", {"relative": "1", "as": "geometry"})
        if e["waypoints"]:
            arr = ET.SubElement(g, "Array", {"as": "points"})
            for x, y in e["waypoints"]:
                ET.SubElement(arr, "mxPoint", {"x": "%.2f" % x, "y": "%.2f" % y})
        if e["label"].strip():
            # Подпись не должна лежать на линии/закрывать её: сдвигаем в сторону.
            # Вертикальная связь — вправо от линии, горизонтальная — вверх.
            if e["from_side"] in ("top", "bottom"):
                ox = max(18.0, len(e["label"]) * FS_SMALL * 0.5 / 2.0 + 10.0)
                oy = 0.0
            else:
                ox = 0.0
                oy = -(FS_SMALL / 2.0 + 8.0)
            ET.SubElement(g, "mxPoint", {"x": "%.1f" % ox, "y": "%.1f" % oy, "as": "offset"})
        root.append(c)
    if legend_rect:
        lx, ly, lw, lh = legend_rect
        lstyle = ("shape=rectangle;rounded=0;whiteSpace=wrap;html=0;align=left;verticalAlign=top;"
                  "fillColor=%s;strokeColor=%s;strokeWidth=%s;spacingLeft=8;spacingTop=6;"
                  "fontFamily=%s;fontSize=%d;fontStyle=%d;fontColor=%s;"
                  % (WHITE, STROKE_COLOR, STROKE, FONT, FS_SMALL, FONT_STYLE, TEXT_COLOR))
        c = ET.Element("mxCell", {"id": "legend", "parent": "content-layer", "vertex": "1",
                                  "value": legend["text"], "style": lstyle})
        ET.SubElement(c, "mxGeometry", {"x": "%.2f" % lx, "y": "%.2f" % ly,
                                        "width": "%.2f" % lw, "height": "%.2f" % lh,
                                        "as": "geometry"})
        root.append(c)
    ET.indent(mxfile, space="  ")
    tree = ET.ElementTree(mxfile)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out, encoding="utf-8", xml_declaration=True)
    return out, len(nodes), len(edges), page_w, page_h, bool(frame_cells)


def auto_validate(path, kind, standalone=False):
    """Автопроверка результата валидатором (агент не должен забывать про check_drawio)."""
    try:
        import check_drawio as _cd
    except Exception as exc:
        print("ВНИМАНИЕ: check_drawio.py не найден рядом (%s) — проверьте валидатором вручную" % exc)
        return True
    v = _cd.Validator(path, kind, standalone, FONT, False, "auto", "any")
    v.runs()
    print("Валидатор: ошибок %d, предупреждений %d." % (len(v.errors), len(v.warnings)))
    for e in v.errors[:12]:
        print("  ❌", e)
    for w in v.warnings[:12]:
        print("  ⚠️", w)
    if len(v.errors) > 12:
        print("  … ещё ошибок: %d" % (len(v.errors) - 12))
    return not v.errors


def main():
    global FONT, FONT_STYLE, _FONT_CACHE
    p = argparse.ArgumentParser(description="Генератор блок-схем по ГОСТ 19.701-90 в Draw.io")
    p.add_argument("--spec", required=True, help="JSON-описание блок-схемы")
    p.add_argument("--output", required=True, help="куда сохранить .drawio")
    p.add_argument("--font-family", default="",
                   help="семейство шрифта из assets/font/README.md (по умолчанию GOST Type BU)")
    p.add_argument("--font-style", choices=[0, 2], type=int, default=0,
                   help="fontStyle: 0 — прямое; 2 — наклонное (реальный italic для ГОСТ тип А/В)")
    args = p.parse_args()
    if args.font_family:
        if args.font_family not in FONT_FILES:
            print("ВНИМАНИЕ: неизвестное семейство %r — метрики берутся по GOST Type BU; "
                  "список семейств см. assets/font/README.md" % args.font_family)
        FONT = args.font_family
        FONT_STYLE = args.font_style
    elif args.font_style:
        FONT_STYLE = args.font_style
    _refresh_font_globals()
    try:
        spec = load_json(args.spec)
        out, nn, ne, pw, ph, framed = build_drawio(spec, args.output)
    except SpecError as exc:
        print("ОШИБКА: %s" % exc, file=sys.stderr)
        sys.exit(1)
    print("Создано: %s" % out)
    print("Блоков: %d, связей: %d; лист %.1f×%.1f px (%.1f×%.1f мм), рамка: %s; слои: %s"
          % (nn, ne, pw, ph, pw / K, ph / K, "да" if framed else "нет",
             "Рамка/Содержимое" if framed else "Содержимое"))
    if not auto_validate(out, "block", standalone=framed):
        print("ОШИБКА: результат не прошёл валидатор check_drawio.py — исправьте спеку; "
              "визуальная проверка обязательна после чистого валидатора.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
