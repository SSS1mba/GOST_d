#!/usr/bin/env python3
"""Генератор ER-схем БД в Draw.io (одна нотация на схему, без смешения).

Нотации:
  crowfoot (по умолчанию) — Crow's Foot / IE: штатные ER-окончания draw.io;
  idef1x                  — связи с текстовыми подписями кардинальности «1:0..N».

JSON-спецификация:
{
  "name": "Логическая схема БД",
  "notation": "crowfoot",              // или "idef1x"
  "layout": {"columns": 2},            // опционально: columns, col_pitch, row_pitch
  "entities": [
    {"name": "users", "fields": [
      {"name": "id", "type": "bigint", "pk": true, "nullable": false},
      {"name": "email", "type": "varchar(255)", "nullable": false, "unique": true}
    ]},
    {"name": "orders", "fields": [
      {"name": "id", "type": "bigint", "pk": true},
      {"name": "user_id", "type": "bigint", "nullable": false,
       "references": {"entity": "users", "field": "id"}}
    ]}
  ],
  "relations": [
    {"from": "users", "to": "orders", "from_card": "1", "to_card": "0..N"}
  ],
  "legend": {"title": "Условные обозначения", "items": ["PK — первичный ключ", "..."]}
}

Кардинальности (from_card/to_card): "1", "0..1", "1..N", "0..N".
Запуск:
  python -B make_er_scheme.py --spec schema.json --output "gost_result/Draw.io/db.drawio"
"""
import argparse
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    from fontTools.ttLib import TTFont
except Exception:  # pragma: no cover
    TTFont = None

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
FONT = "OpenGOST type B"
FONT_STYLE = 0
FONT_FILE = "OpenGOSTtypeB-Regular.ttf"
FONT_FILES = {
    "OpenGOST type B": "OpenGOSTtypeB-Regular.ttf",
}
FONT_ITALIC = {}
DEFAULT_CAP_RATIO = 0.588

FS_HEAD = 23
FS_FIELD = 17
STROKE = 1.5
STROKE_COLOR = "#303030"
TEXT_COLOR = "#202020"
HEADER_FILL = "#F2F2F2"
BODY_FILL = "#FFFFFF"
ROW_H = 24.0
HEAD_H = 34.0
MIN_TABLE_W = 170.0

CARD = ("1", "0..1", "1..N", "0..N")
ER_ARROW = {"1": "ERmandOne", "0..1": "ERzeroToOne", "1..N": "ERoneToMany", "0..N": "ERzeroToMany"}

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
            for p in (_font_path(),):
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
    m = _font_metrics()
    ratio = m.get("cap_ratio", DEFAULT_CAP_RATIO) if m else DEFAULT_CAP_RATIO
    return h_mm / (ratio * 0.254)


def _refresh_font_globals():
    global FS_HEAD, FS_FIELD, _FONT_CACHE
    _FONT_CACHE = None
    FS_HEAD = int(round(row_px(3.5)))
    FS_FIELD = int(round(row_px(2.5)))


def text_width(text, fs):
    m = _font_metrics()
    if m:
        adv = 0.0
        for ch in str(text):
            g = m["cmap"].get(ord(ch))
            adv += m["hmtx"][g][0] if g is not None else m["upm"] * 0.55
        return adv / m["upm"] * fs
    return len(str(text)) * 0.55 * fs


class SpecError(Exception):
    pass


def field_line(f):
    marks = []
    if f["pk"]:
        marks.append("PK")
    if f["fk"]:
        marks.append("FK")
    mk = ",".join(marks)
    s = (mk + " " if mk else "  ") + f["name"]
    if f["type"]:
        s += " : " + f["type"]
    if not f["nullable"]:
        s += " NOT NULL"
    if f.get("unique"):
        s += " UNIQUE"
    return s


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise SpecError("JSON должен быть объектом")
    raw_notation = str(spec.get("notation", "crowfoot")).strip().lower()
    if raw_notation in ("crowfoot", "crow's foot", "ie", "crowsfoot"):
        notation = "crowfoot"
    elif raw_notation in ("idef1x", "labels", "label"):
        notation = "labels"
    else:
        raise SpecError("notation: допустимо 'crowfoot' или 'idef1x' (получено %r)" % spec.get("notation"))

    ents_in = spec.get("entities")
    if not isinstance(ents_in, list) or not ents_in:
        raise SpecError("нужен непустой массив entities")
    entities = {}
    order = []
    for idx, e in enumerate(ents_in):
        if not isinstance(e, dict):
            raise SpecError("entities[%d] должен быть объектом" % idx)
        name = str(e.get("name", "")).strip()
        if not name:
            raise SpecError("у сущности entities[%d] нет name" % idx)
        if name in entities:
            raise SpecError("повторяющаяся сущность %r" % name)
        fields_in = e.get("fields")
        if not isinstance(fields_in, list) or not fields_in:
            raise SpecError("сущность %s: нужен непустой массив fields" % name)
        fields = []
        seen_fields = set()
        for fi, f in enumerate(fields_in):
            if not isinstance(f, dict):
                raise SpecError("%s.fields[%d] должен быть объектом" % (name, fi))
            fname = str(f.get("name", "")).strip()
            if not fname:
                raise SpecError("%s.fields[%d]: нет name" % (name, fi))
            if fname in seen_fields:
                raise SpecError("%s: повторяющееся поле %r" % (name, fname))
            seen_fields.add(fname)
            pk = bool(f.get("pk", False))
            if pk and f.get("nullable") is True:
                raise SpecError("%s.%s: PK-поле не может быть nullable" % (name, fname))
            nullable = False if pk else bool(f.get("nullable", True))
            fields.append({
                "name": fname, "type": str(f.get("type", "") or ""),
                "pk": pk, "fk": bool(f.get("fk", False)),
                "nullable": nullable,
                "unique": bool(f.get("unique", False)),
                "references": f.get("references"),
            })
        entities[name] = {"name": name, "fields": fields, "col": e.get("col"), "row": e.get("row")}
        order.append(name)

    # проверка внешних ключей
    for name in order:
        for f in entities[name]["fields"]:
            ref = f["references"]
            if ref is None:
                continue
            if not isinstance(ref, dict) or not ref.get("entity") or not ref.get("field"):
                raise SpecError("%s.%s: references должен быть {entity, field}" % (name, f["name"]))
            f["fk"] = True
            tgt_ent, tgt_field = str(ref["entity"]), str(ref["field"])
            if tgt_ent not in entities:
                raise SpecError("%s.%s: references на неизвестную сущность %r" % (name, f["name"], tgt_ent))
            target = next((ff for ff in entities[tgt_ent]["fields"] if ff["name"] == tgt_field), None)
            if target is None:
                raise SpecError("%s.%s: references на неизвестное поле %s.%s"
                                % (name, f["name"], tgt_ent, tgt_field))
            if not (target["pk"] or target["unique"]):
                raise SpecError("%s.%s: references должен вести на PK или UNIQUE поле (%s.%s — ни то, ни другое)"
                                % (name, f["name"], tgt_ent, tgt_field))

    rels_in = spec.get("relations", [])
    if not isinstance(rels_in, list):
        raise SpecError("relations должен быть массивом")
    relations = []
    for ri, r in enumerate(rels_in):
        if not isinstance(r, dict):
            raise SpecError("relations[%d] должен быть объектом" % ri)
        a, b = r.get("from"), r.get("to")
        if a not in entities:
            raise SpecError("relations[%d]: нет сущности from=%r" % (ri, a))
        if b not in entities:
            raise SpecError("relations[%d]: нет сущности to=%r" % (ri, b))
        if a == b:
            raise SpecError("relations[%d]: связь сущности с самой собой не поддерживается" % ri)
        fc = str(r.get("from_card", "1"))
        tc = str(r.get("to_card", "0..N"))
        if fc not in CARD:
            raise SpecError("relations[%d]: from_card=%r (доступно: %s)" % (ri, fc, ", ".join(CARD)))
        if tc not in CARD:
            raise SpecError("relations[%d]: to_card=%r (доступно: %s)" % (ri, tc, ", ".join(CARD)))
        if fc in ("1..N", "0..N") and tc in ("1..N", "0..N"):
            raise SpecError("relations[%d]: M:N (%s <-> %s) — в логической/физической схеме "
                            "допускается только через связующую таблицу" % (ri, a, b))
        # кардинальность должна согласовываться с FK, который ссылается на родителя
        fks = [f for f in entities[b]["fields"]
               if isinstance(f.get("references"), dict) and f["references"].get("entity") == a]
        for fk in fks:
            if tc in ("0..N", "0..1") and not fk["nullable"]:
                raise SpecError("relations[%d]: to_card=%s (минимум 0), но FK %s.%s — NOT NULL; "
                                "сделайте поле nullable или укажите минимум 1" % (ri, tc, b, fk["name"]))
            if tc in ("1..N", "1") and fk["nullable"]:
                raise SpecError("relations[%d]: to_card=%s (минимум 1), но FK %s.%s допускает NULL; "
                                "укажите nullable=false или минимум 0" % (ri, tc, b, fk["name"]))
            if tc in ("0..1", "1") and not (fk["unique"] or fk["pk"]):
                raise SpecError("relations[%d]: кардинальность %s со стороны %s требует UNIQUE на FK %s.%s "
                                "(связь 1:1)" % (ri, tc, b, b, fk["name"]))
        relations.append({"from": a, "to": b, "from_card": fc, "to_card": tc})

    layout = spec.get("layout", {}) or {}
    if not isinstance(layout, dict):
        raise SpecError("layout должен быть объектом")
    try:
        columns = int(layout.get("columns", 2))
    except (TypeError, ValueError):
        raise SpecError("layout.columns должен быть целым числом")
    if columns < 1:
        raise SpecError("layout.columns должен быть >= 1")
    return notation, entities, order, relations, layout, columns


def layout_entities(entities, order, layout, columns):
    for i, name in enumerate(order):
        e = entities[name]
        e["lines"] = [field_line(f) for f in e["fields"]]
        head_w = text_width(e["name"], FS_HEAD) + 28
        field_w = max(text_width(line, FS_FIELD) for line in e["lines"]) + 28
        e["w"] = float(max(MIN_TABLE_W, math.ceil(max(head_w, field_w))))
        e["h"] = float(HEAD_H + len(e["lines"]) * ROW_H + 8)
        if e["col"] is None or e["row"] is None:
            e["col"] = i % columns
            e["row"] = i // columns
        else:
            try:
                e["col"] = int(e["col"])
                e["row"] = int(e["row"])
            except (TypeError, ValueError):
                raise SpecError("сущность %s: col/row должны быть целыми" % name)
    cols_w, rows_h = {}, {}
    for e in entities.values():
        cols_w[e["col"]] = max(cols_w.get(e["col"], 0.0), e["w"])
        rows_h[e["row"]] = max(rows_h.get(e["row"], 0.0), e["h"])
    explicit_col, explicit_row = "col_pitch" in layout, "row_pitch" in layout
    try:
        col_pitch = float(layout["col_pitch"]) if explicit_col else 0.0
        row_pitch = float(layout["row_pitch"]) if explicit_row else 0.0
    except (TypeError, ValueError):
        raise SpecError("layout.col_pitch/row_pitch должны быть числами")
    if not explicit_col:
        for c in range(min(cols_w), max(cols_w)):
            col_pitch = max(col_pitch, cols_w.get(c, 0.0) / 2.0 + cols_w.get(c + 1, 0.0) / 2.0 + 100.0)
        col_pitch = max(col_pitch, 120.0)
    if not explicit_row:
        for r in range(min(rows_h), max(rows_h)):
            row_pitch = max(row_pitch, rows_h.get(r, 0.0) / 2.0 + rows_h.get(r + 1, 0.0) / 2.0 + 90.0)
        row_pitch = max(row_pitch, 100.0)
    if col_pitch <= 0 or row_pitch <= 0:
        raise SpecError("layout.col_pitch/row_pitch должны быть > 0")
    for e in entities.values():
        e["x"] = e["col"] * col_pitch - e["w"] / 2.0
        e["y"] = e["row"] * row_pitch - e["h"] / 2.0
    # сдвиг к полю 24 px
    minx = min(e["x"] for e in entities.values())
    miny = min(e["y"] for e in entities.values())
    for e in entities.values():
        e["x"] += 24.0 - minx
        e["y"] += 24.0 - miny
    # проверка пересечений
    items = list(entities.values())
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            ix = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            iy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
            if ix > 1.0 and iy > 1.0:
                raise SpecError("таблицы %s и %s пересекаются — увеличьте col_pitch/row_pitch"
                                % (a["name"], b["name"]))


def build_drawio(spec, out_path):
    notation, entities, order, relations, layout, columns = validate_spec(spec)
    layout_entities(entities, order, layout, columns)

    minx = min(e["x"] for e in entities.values())
    miny = min(e["y"] for e in entities.values())
    maxx = max(e["x"] + e["w"] for e in entities.values())
    maxy = max(e["y"] + e["h"] for e in entities.values())

    legend = spec.get("legend")
    legend_data = None
    if legend:
        if isinstance(legend, dict):
            title = legend.get("title", "Условные обозначения")
            items = legend.get("items") or []
            texts = ([str(title)] if title else []) + [str(x) for x in items]
        elif isinstance(legend, list):
            texts = [str(x) for x in legend]
        else:
            raise SpecError("legend должен быть объектом {title, items} или массивом строк")
        if texts:
            max_lw = max(text_width(t, FS_FIELD) for t in texts)
            legend_data = {
                "text": "\n".join(texts),
                "w": max(220.0, math.ceil(max_lw + 30)),
                "h": math.ceil(len(texts) * FS_FIELD * 1.35 + 24),
                "x": minx,
                "y": maxy + 36.0,
            }

    frame_spec = spec.get("frame")
    frame_cells = []
    framed = isinstance(frame_spec, dict) and frame_spec.get("enabled", True)
    meta_gost = ""
    meta_style = ""
    if framed:
        try:
            import make_block_scheme as mbs
        except Exception as exc:
            raise SpecError("для рамки нужен make_block_scheme.py рядом: %s" % exc)
        fmt = spec.get("format", "A4")
        orientation = spec.get("orientation", "landscape")
        if "format" in frame_spec:
            fmt = frame_spec["format"]
        if "orientation" in frame_spec:
            orientation = frame_spec["orientation"]
        if fmt not in ("A4", "A3", "A2", "A1", "A0"):
            raise SpecError("формат %r не поддерживается (A4…A0)" % fmt)
        if orientation not in ("portrait", "landscape"):
            raise SpecError("orientation=%r недопустима (portrait|landscape)" % orientation)
        mbs.FONT = FONT
        mbs.FONT_STYLE = FONT_STYLE
        mbs._refresh_font_globals()
        try:
            frame_cells, w_mm, h_mm, title_h = mbs.build_frame_layer(
                frame_spec, fmt, orientation)
        except Exception as exc:
            raise SpecError(str(exc))
        form = str(frame_spec.get("form", "1"))
        frame_style = str(frame_spec.get("frame_style", frame_spec.get("style", "full")))
        full = frame_style == "full"
        K = mbs.K
        portrait_band = fmt != "A4" and h_mm > w_mm
        band_h = 7.0 if form == "1" else 14.0
        left_edge = (20.0 if fmt == "A4" else 32.0) if full else 20.0
        right_edge = w_mm - 5.0 - ((14.0 if full else band_h) if portrait_band else 0.0)
        sx0, sy0 = (left_edge + 4.0) * K, (5.0 + (14.0 if full else band_h) + 4.0) * K
        sx1 = (right_edge - 4.0) * K
        reserve = 5.0 + title_h + (8.0 if (form == "1" and full) else 0.0)
        sy1 = (h_mm - 5.0 - reserve - 4.0) * K
        bx0, by0, bx1, by1 = minx, miny, maxx, maxy
        if legend_data:
            bx0 = min(bx0, legend_data["x"])
            by0 = min(by0, legend_data["y"])
            bx1 = max(bx1, legend_data["x"] + legend_data["w"])
            by1 = max(by1, legend_data["y"] + legend_data["h"])
        bw, bh = bx1 - bx0, by1 - by0
        if bw > sx1 - sx0 or bh > sy1 - sy0:
            raise SpecError(
                "ER-схема (%.1f×%.1f px) не помещается в свободную область листа %s %s "
                "(%.1f×%.1f px); увеличьте формат, уменьшите columns или шрифт/тексты полей"
                % (bw, bh, fmt, orientation, sx1 - sx0, sy1 - sy0))
        dx = sx0 + (sx1 - sx0 - bw) / 2.0 - bx0
        dy = sy0 + (sy1 - sy0 - bh) / 2.0 - by0
        for e in entities.values():
            e["x"] += dx
            e["y"] += dy
        if legend_data:
            legend_data["x"] += dx
            legend_data["y"] += dy
        page_w, page_h = w_mm * K, h_mm * K
        meta_gost = str(frame_spec.get("gost", "ГОСТ Р 2.104-2023"))
        meta_style = frame_style
    else:
        page_w = maxx + 24.0
        page_h = maxy + 24.0
        if legend_data:
            page_w = max(page_w, legend_data["x"] + legend_data["w"] + 24.0)
            page_h = max(page_h, legend_data["y"] + legend_data["h"] + 24.0)

    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "type": "device", "compressed": "false"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": "gost-er-scheme",
                                                "name": str(spec.get("name", "ER-схема"))})
    model_attrs = {
        "dx": "1000", "dy": "800", "grid": "1", "gridSize": "10", "guides": "1",
        "tooltips": "1", "connect": "1", "arrows": "1", "fold": "1", "page": "1",
        "pageScale": "1", "pageWidth": "%.2f" % page_w, "pageHeight": "%.2f" % page_h,
        "background": "#FFFFFF", "math": "0", "shadow": "0",
    }
    if framed:
        model_attrs["gost"] = meta_gost
        model_attrs["frameStyle"] = meta_style
    model = ET.SubElement(diagram, "mxGraphModel", model_attrs)
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    if frame_cells:
        ET.SubElement(root, "mxCell", {"id": "frame-layer", "value": "Рамка", "parent": "0"})
    ET.SubElement(root, "mxCell", {"id": "content-layer", "value": "Содержимое", "parent": "0"})
    for c in frame_cells:
        root.append(c)

    base_style = ("fontFamily=%s;fontSize=%d;fontStyle=%d;fontColor=%s;"
                  % (FONT, FS_HEAD, FONT_STYLE, TEXT_COLOR))
    for i, name in enumerate(order):
        e = entities[name]
        eid = "ent-%d" % i
        e["id"] = eid
        style = ("shape=swimlane;horizontal=1;startSize=%d;container=1;collapsible=0;"
                 "recursiveResize=0;whiteSpace=wrap;html=0;align=center;verticalAlign=middle;"
                 "fillColor=%s;swimlaneFillColor=%s;strokeColor=%s;strokeWidth=%s;%s"
                 % (int(HEAD_H), HEADER_FILL, BODY_FILL, STROKE_COLOR, STROKE, base_style))
        c = ET.Element("mxCell", {"id": eid, "parent": "content-layer", "vertex": "1",
                                  "value": e["name"], "style": style})
        ET.SubElement(c, "mxGeometry", {"x": "%.2f" % e["x"], "y": "%.2f" % e["y"],
                                        "width": "%.2f" % e["w"], "height": "%.2f" % e["h"],
                                        "as": "geometry"})
        root.append(c)
        for fi, line in enumerate(e["lines"]):
            fstyle = ("text;html=0;align=left;verticalAlign=middle;spacingLeft=8;"
                      "resizable=0;movable=0;strokeColor=none;fillColor=none;"
                      "fontFamily=%s;fontSize=%d;fontStyle=%d;fontColor=%s;"
                      % (FONT, FS_FIELD, FONT_STYLE, TEXT_COLOR))
            fc = ET.Element("mxCell", {"id": "%s-f%d" % (eid, fi), "parent": eid, "vertex": "1",
                                       "value": line, "style": fstyle})
            ET.SubElement(fc, "mxGeometry", {"x": "0", "y": "%.2f" % (HEAD_H + fi * ROW_H),
                                             "width": "%.2f" % e["w"],
                                             "height": "%.2f" % ROW_H, "as": "geometry"})
            root.append(fc)

    for ri, r in enumerate(relations):
        a, b = entities[r["from"]], entities[r["to"]]
        acx, acy = a["x"] + a["w"] / 2.0, a["y"] + a["h"] / 2.0
        bcx, bcy = b["x"] + b["w"] / 2.0, b["y"] + b["h"] / 2.0
        if abs(acy - bcy) < 1.0:
            if bcx >= acx:
                exitX, exitY, entryX, entryY = 1.0, 0.5, 0.0, 0.5
            else:
                exitX, exitY, entryX, entryY = 0.0, 0.5, 1.0, 0.5
            vertical = False
        elif abs(acx - bcx) < 1.0 or bcy > acy:
            exitX, exitY, entryX, entryY = 0.5, 1.0, 0.5, 0.0
            vertical = True
        else:
            exitX, exitY, entryX, entryY = 0.5, 0.0, 0.5, 1.0
            vertical = True
        attrs = {"id": "rel-%d" % (ri + 1), "parent": "content-layer", "edge": "1",
                 "source": a["id"], "target": b["id"]}
        if notation == "crowfoot":
            style = ("rounded=0;orthogonal=1;edgeStyle=orthogonalEdgeStyle;"
                     "strokeColor=%s;strokeWidth=%s;startArrow=%s;endArrow=%s;"
                     "startSize=12;endSize=12;dashed=0;exitPerimeter=1;entryPerimeter=1;"
                     "exitX=%.1f;exitY=%.1f;entryX=%.1f;entryY=%.1f;"
                     "fontFamily=%s;fontSize=%d;fontStyle=%d;fontColor=%s;"
                     % (STROKE_COLOR, STROKE, ER_ARROW[r["from_card"]], ER_ARROW[r["to_card"]],
                        exitX, exitY, entryX, entryY, FONT, FS_FIELD, FONT_STYLE, TEXT_COLOR))
            attrs["style"] = style
            cell = ET.Element("mxCell", attrs)
            ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
            root.append(cell)
        else:
            label = "%s:%s" % (r["from_card"], r["to_card"])
            style = ("rounded=0;orthogonal=1;edgeStyle=orthogonalEdgeStyle;"
                     "strokeColor=%s;strokeWidth=%s;startArrow=none;endArrow=none;"
                     "dashed=0;exitPerimeter=1;entryPerimeter=1;"
                     "exitX=%.1f;exitY=%.1f;entryX=%.1f;entryY=%.1f;"
                     "fontFamily=%s;fontSize=%d;fontStyle=%d;fontColor=%s;labelBackgroundColor=#FFFFFF;"
                     % (STROKE_COLOR, STROKE, exitX, exitY, entryX, entryY,
                        FONT, FS_FIELD, FONT_STYLE, TEXT_COLOR))
            attrs["style"] = style
            attrs["value"] = label
            cell = ET.Element("mxCell", attrs)
            g = ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
            if vertical:
                ox = max(18.0, len(label) * FS_FIELD * 0.5 / 2.0 + 10.0)
                ET.SubElement(g, "mxPoint", {"x": "%.1f" % ox, "y": "0.0", "as": "offset"})
            else:
                ET.SubElement(g, "mxPoint", {"x": "0.0", "y": "-16.5", "as": "offset"})
            root.append(cell)

    if legend_data:
        lstyle = ("shape=rectangle;rounded=0;whiteSpace=wrap;html=0;align=left;verticalAlign=top;"
                  "fillColor=%s;strokeColor=%s;strokeWidth=%s;spacingLeft=8;spacingTop=6;"
                  "fontFamily=%s;fontSize=%d;fontStyle=%d;fontColor=%s;"
                  % (BODY_FILL, STROKE_COLOR, STROKE, FONT, FS_FIELD, FONT_STYLE, TEXT_COLOR))
        c = ET.Element("mxCell", {"id": "legend", "parent": "content-layer", "vertex": "1",
                                  "value": legend_data["text"], "style": lstyle})
        ET.SubElement(c, "mxGeometry", {"x": "%.2f" % legend_data["x"], "y": "%.2f" % legend_data["y"],
                                        "width": "%.2f" % legend_data["w"],
                                        "height": "%.2f" % legend_data["h"], "as": "geometry"})
        root.append(c)

    ET.indent(mxfile, space="  ")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(mxfile).write(out, encoding="utf-8", xml_declaration=True)
    return out, len(order), len(relations), notation, page_w, page_h


def auto_validate(path, standalone=False):
    try:
        import check_drawio as _cd
    except Exception as exc:
        print("ВНИМАНИЕ: check_drawio.py не найден рядом (%s) — проверьте валидатором вручную" % exc)
        return True
    v = _cd.Validator(path, "er", standalone, FONT, False, "auto", "any")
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
    p = argparse.ArgumentParser(description="Генератор ER-схем БД по ГОСТ-графике (Crow's Foot / IDEF1X-подписи)")
    p.add_argument("--spec", required=True, help="JSON-описание ER-схемы")
    p.add_argument("--output", required=True, help="куда сохранить .drawio")
    p.add_argument("--font-family", default="",
                   help="семейство шрифта (в комплекте только OpenGOST type B; другой TTF скачайте "
                        "и положите в assets/font)")
    p.add_argument("--font-style", choices=[0, 2], type=int, default=0,
                   help="fontStyle: 0 — прямое (OpenGOST type B Regular); 2 — синтетический курсив, "
                        "только по явному согласию (валидатору нужен --allow-synthetic-italic)")
    args = p.parse_args()
    if args.font_family:
        if args.font_family not in FONT_FILES:
            print("ВНИМАНИЕ: семейство %r не входит в комплект (только OpenGOST type B) — "
                  "метрики берутся по OpenGOST type B; другой TTF скачайте и положите в assets/font"
                  % args.font_family)
        FONT = args.font_family
        FONT_STYLE = args.font_style
    elif args.font_style:
        FONT_STYLE = args.font_style
    _refresh_font_globals()
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        out, ne, nr, notation, pw, ph = build_drawio(spec, args.output)
    except (SpecError, OSError, json.JSONDecodeError) as exc:
        print("ОШИБКА: %s" % exc, file=sys.stderr)
        sys.exit(1)
    print("Создано: %s" % out)
    print("Сущностей: %d, связей: %d; нотация: %s; лист %.1f×%.1f px"
          % (ne, nr, notation, pw, ph))
    if not auto_validate(out, standalone=bool(isinstance(spec.get("frame"), dict)
                                              and spec.get("frame", {}).get("enabled", True))):
        print("ОШИБКА: результат не прошёл валидатор check_drawio.py — исправьте спеку; "
              "визуальная проверка обязательна после чистого валидатора.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
