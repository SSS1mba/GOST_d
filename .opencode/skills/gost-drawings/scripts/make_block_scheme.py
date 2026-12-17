#!/usr/bin/env python3
"""Генератор блок-схемы алгоритма по ГОСТ 19.701-90 в формате Draw.io.

Вход — JSON-описание (nodes, edges, опционально frame/format/orientation).
Выход — .drawio со слоями «Рамка» (если задана рамка через engineering-frame)
и «Содержимое». Стиль: монохром, OpenGOST type B, стандартные символы,
ортогональные линии 0,38 мм, один «Конец» (если не разрешено иное).

Пример:
  python -B make_block_scheme.py --spec assets/examples/example_flowchart.json --output out.drawio
"""
import argparse
import importlib.util
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.dont_write_bytecode = True

K = 100.0 / 25.4          # drawio px (1/100 дюйма) в 1 мм
FONT = "OpenGOST type B"
FONT_FILE = "OpenGOSTtypeB-Regular.ttf"
FS_MAIN = 23              # OpenGOST type B: capHeight/em=0.588; 23 px → h≈3.4 мм (~3,5 мм)
FS_SMALL = 17             # 17 px → h≈2,54 мм (~2,5 мм)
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


def node_style(kind, font_px=FS_MAIN):
    base = ("html=0;whiteSpace=wrap;fontFamily=%s;fontSize=%d;fontStyle=2;fontColor=%s;"
            "align=center;verticalAlign=middle;strokeWidth=%s;strokeColor=%s;"
            % (FONT, font_px, TEXT_COLOR, STROKE, STROKE_COLOR))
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
    try:
        col_pitch = float(layout.get("col_pitch", 340))
        row_pitch = float(layout.get("row_pitch", 140))
    except (TypeError, ValueError):
        raise SpecError("layout.col_pitch/row_pitch должны быть числами")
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
    font_file = frame_spec.get("font_file") or (
        str(OWN_FONT) if OWN_FONT.exists() else
        (str(ENGINEERING_FONT) if ENGINEERING_FONT.exists() else ""))
    args = argparse.Namespace(
        format=fmt, orientation=orientation, gost="ГОСТ 2.104-2006", form=form,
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
        sheet=str(frame_spec.get("sheet", "1" if form == "1" else "")),
        total_sheets=str(frame_spec.get("total_sheets", "")),
        org=[str(o) for o in org],
        font_family=FONT,
        font_file=font_file,
    )
    fb, w_mm, h_mm = mf.build_frame(args)
    return fb.cells, w_mm, h_mm, (55.0 if form == "1" else 15.0)


def build_drawio(spec, out_path):
    nodes, edges, order = validate_spec(spec)
    fmt = spec.get("format", "A4")
    orientation = spec.get("orientation", "portrait")
    frame_spec = spec.get("frame")
    if isinstance(frame_spec, dict) and "format" in frame_spec:
        fmt = frame_spec.get("format", fmt)
    if isinstance(frame_spec, dict) and "orientation" in frame_spec:
        orientation = frame_spec.get("orientation", orientation)
    compute_edges(nodes, edges)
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
                print("ВНИМАНИЕ: в рамке не заполнено поле «%s» — заполните его в draw.io" % key)
        if fmt == "A4" and orientation == "landscape":
            print("ВНИМАНИЕ: ГОСТ 2.104-2006 п. 5.3 — на А4 основную надпись располагают вдоль короткой стороны листа")
        frame_cells, w_mm, h_mm, title_h = build_frame_layer(frame_spec, fmt, orientation)
        x0, y0, x1, y1 = get_bbox(nodes, edges)
        bw, bh = x1 - x0, y1 - y0
        safe_x0 = (20.0 + 6.0) * K
        safe_y0 = (5.0 + 6.0) * K
        safe_x1 = (w_mm - 5.0 - 6.0) * K
        safe_y1 = (h_mm - 5.0 - title_h - 6.0) * K
        if bw > safe_x1 - safe_x0 or bh > safe_y1 - safe_y0:
            raise SpecError(
                "схема (%.1f×%.1f px) не помещается в свободную область листа %s %s (%.1f×%.1f px); "
                "увеличьте формат или уменьшите шаг сетки/число колонок"
                % (bw, bh, fmt, orientation, safe_x1 - safe_x0, safe_y1 - safe_y0))
        dx = safe_x0 + (safe_x1 - safe_x0 - bw) / 2.0 - x0
        dy = safe_y0 + (safe_y1 - safe_y0 - bh) / 2.0 - y0
        shift_geometry(nodes, edges, dx, dy)
        # графа 26 (70×14 мм в левом верхнем углу, x=20..90, y=5..19 мм) не должна пересекаться схемой
        gx0, gy0, gx1, gy1 = 20.0 * K, 5.0 * K, 90.0 * K, 19.0 * K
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
                raise SpecError("схема пересекает графу 26 (70×14 мм в левом верхнем углу) и не помещается "
                                "в оставшейся области листа — увеличьте формат или уменьшите схему")
        page_w, page_h = w_mm * K, h_mm * K
    else:
        x0, y0, x1, y1 = get_bbox(nodes, edges)
        margin = 24.0
        shift_geometry(nodes, edges, margin - x0, margin - y0)
        page_w = (x1 - x0) + 2 * margin
        page_h = (y1 - y0) + 2 * margin
        frame_cells = []

    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "type": "device", "compressed": "false"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": "gost-block-scheme",
                                                "name": str(spec.get("name", "Блок-схема"))})
    model = ET.SubElement(diagram, "mxGraphModel", {
        "dx": "1000", "dy": "800", "grid": "1", "gridSize": "10", "guides": "1",
        "tooltips": "1", "connect": "1", "arrows": "1", "fold": "1", "page": "1",
        "pageScale": "1", "pageWidth": "%.2f" % page_w, "pageHeight": "%.2f" % page_h,
        "background": "#FFFFFF", "math": "0", "shadow": "0",
    })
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
                 "fontFamily=%s;fontSize=%d;fontStyle=2;fontColor=%s;labelBackgroundColor=#FFFFFF;"
                 % (EDGE_COLOR, STROKE, sp[2], sp[3], tp[2], tp[3], FONT, FS_SMALL, TEXT_COLOR))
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
    ET.indent(mxfile, space="  ")
    tree = ET.ElementTree(mxfile)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out, encoding="utf-8", xml_declaration=True)
    return out, len(nodes), len(edges), page_w, page_h, bool(frame_cells)


def main():
    p = argparse.ArgumentParser(description="Генератор блок-схем по ГОСТ 19.701-90 в Draw.io")
    p.add_argument("--spec", required=True, help="JSON-описание блок-схемы")
    p.add_argument("--output", required=True, help="куда сохранить .drawio")
    args = p.parse_args()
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


if __name__ == "__main__":
    main()
