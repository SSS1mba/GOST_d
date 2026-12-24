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
FONT_FILE = "OpenGOSTtypeB-Regular.ttf"
OWN_FONT = SKILL_DIR / "assets" / "font" / FONT_FILE
ENGINEERING_FONT = SKILL_DIR.parent / "engineering-frame" / "assets" / "font" / FONT_FILE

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


def _font_metrics():
    global _FONT_CACHE
    if _FONT_CACHE is None:
        _FONT_CACHE = {}
        for p in (OWN_FONT, ENGINEERING_FONT):
            if TTFont and p.exists():
                try:
                    f = TTFont(str(p))
                    _FONT_CACHE = {"cmap": f.getBestCmap(), "hmtx": f["hmtx"],
                                   "upm": f["head"].unitsPerEm}
                    break
                except Exception:
                    pass
    return _FONT_CACHE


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

    maxx = max(e["x"] + e["w"] for e in entities.values())
    maxy = max(e["y"] + e["h"] for e in entities.values())
    page_w = maxx + 24.0
    page_h = maxy + 24.0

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
                "x": 24.0,
                "y": maxy + 36.0,
            }
            page_w = max(page_w, legend_data["x"] + legend_data["w"] + 24.0)
            page_h = max(page_h, legend_data["y"] + legend_data["h"] + 24.0)

    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "type": "device", "compressed": "false"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": "gost-er-scheme",
                                                "name": str(spec.get("name", "ER-схема"))})
    model = ET.SubElement(diagram, "mxGraphModel", {
        "dx": "1000", "dy": "800", "grid": "1", "gridSize": "10", "guides": "1",
        "tooltips": "1", "connect": "1", "arrows": "1", "fold": "1", "page": "1",
        "pageScale": "1", "pageWidth": "%.2f" % page_w, "pageHeight": "%.2f" % page_h,
        "background": "#FFFFFF", "math": "0", "shadow": "0",
    })
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "content-layer", "value": "Содержимое", "parent": "0"})

    base_style = ("fontFamily=%s;fontSize=%d;fontStyle=0;fontColor=%s;"
                  % (FONT, FS_HEAD, TEXT_COLOR))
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
                      "fontFamily=%s;fontSize=%d;fontStyle=0;fontColor=%s;"
                      % (FONT, FS_FIELD, TEXT_COLOR))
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
                     "fontFamily=%s;fontSize=%d;fontStyle=0;fontColor=%s;"
                     % (STROKE_COLOR, STROKE, ER_ARROW[r["from_card"]], ER_ARROW[r["to_card"]],
                        exitX, exitY, entryX, entryY, FONT, FS_FIELD, TEXT_COLOR))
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
                     "fontFamily=%s;fontSize=%d;fontStyle=0;fontColor=%s;labelBackgroundColor=#FFFFFF;"
                     % (STROKE_COLOR, STROKE, exitX, exitY, entryX, entryY,
                        FONT, FS_FIELD, TEXT_COLOR))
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
                  "fontFamily=%s;fontSize=%d;fontStyle=0;fontColor=%s;"
                  % (BODY_FILL, STROKE_COLOR, STROKE, FONT, FS_FIELD, TEXT_COLOR))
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


def main():
    p = argparse.ArgumentParser(description="Генератор ER-схем БД по ГОСТ-графике (Crow's Foot / IDEF1X-подписи)")
    p.add_argument("--spec", required=True, help="JSON-описание ER-схемы")
    p.add_argument("--output", required=True, help="куда сохранить .drawio")
    args = p.parse_args()
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        out, ne, nr, notation, pw, ph = build_drawio(spec, args.output)
    except (SpecError, OSError, json.JSONDecodeError) as exc:
        print("ОШИБКА: %s" % exc, file=sys.stderr)
        sys.exit(1)
    print("Создано: %s" % out)
    print("Сущностей: %d, связей: %d; нотация: %s; лист %.1f×%.1f px"
          % (ne, nr, notation, pw, ph))


if __name__ == "__main__":
    main()
