#!/usr/bin/env python3
"""Демонстрационный лист «Примеры интерфейсов» (растровые скриншоты + подписи/аннотации).

Генератор детерминированный: JSON → .drawio. Каждое изображение вставляется как data URI,
под ним — подпись «Рисунок N – Название» (ГОСТ 7.32-2017 п. 6.5) и аннотация.
Рамка ЕСКД (full/basic, редакция 2.104) — через engineering-frame, как у блок-схем.
"""
import argparse
import base64
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import make_block_scheme as mbs  # noqa: E402


class SpecError(Exception):
    pass


def _wrap(text, fs, max_w):
    out = []
    for para in str(text).split("\n"):
        words = para.split()
        if not words:
            out.append("")
            continue
        line = words[0]
        for w in words[1:]:
            cand = line + " " + w
            if mbs.text_width(cand, fs) <= max_w:
                line = cand
            else:
                out.append(line)
                line = w
        out.append(line)
    return out


def build_demo(spec, out_path):
    if not isinstance(spec, dict):
        raise SpecError("JSON должен быть объектом")
    items_in = spec.get("items")
    if not isinstance(items_in, list) or not items_in:
        raise SpecError("нужен непустой массив items")
    try:
        from PIL import Image
    except Exception:
        raise SpecError("для демонстрационного листа нужен Pillow (pip install pillow)")
    try:
        from fontTools.ttLib import TTFont  # noqa: F401
    except Exception:
        pass
    fmt = spec.get("format", "A3")
    orientation = spec.get("orientation", "landscape")
    frame_spec = spec.get("frame")
    framed = isinstance(frame_spec, dict) and frame_spec.get("enabled", True)
    spec_path = Path(spec.get("_spec_path", ".")).resolve()
    if not framed:
        raise SpecError("демонстрационный лист должен иметь рамку (frame: {...}) — лист ЕСКД/отчёта")
    if fmt not in ("A4", "A3", "A2", "A1", "A0"):
        raise SpecError("формат %r не поддерживается" % fmt)
    if orientation not in ("portrait", "landscape"):
        raise SpecError("orientation=%r недопустима" % orientation)
    try:
        frame_cells, w_mm, h_mm, title_h = mbs.build_frame_layer(frame_spec, fmt, orientation)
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
    safe_w, safe_h = sx1 - sx0, sy1 - sy0

    cols = int(spec.get("columns", 2))
    if cols < 1:
        raise SpecError("columns должен быть >= 1")
    gap_x = float(spec.get("gap_x", 40.0))
    gap_y = float(spec.get("gap_y", 36.0))
    default_fs = round(mbs.row_px(2.5), 2)  # 2,5 мм по capHeight/em выбранного шрифта
    cap_fs = float(spec.get("caption_font_px") or default_fs)
    note_fs = float(spec.get("note_font_px") or default_fs)
    line_h = max(cap_fs, note_fs) * 1.3
    col_w = (safe_w - (cols - 1) * gap_x) / cols
    if col_w <= 100:
        raise SpecError("на листе слишком мало места для колонок изображений (%.0f px)" % col_w)

    items = []
    for idx, it in enumerate(items_in):
        if not isinstance(it, dict):
            raise SpecError("items[%d] должен быть объектом" % idx)
        img_arg = it.get("image")
        if not img_arg:
            raise SpecError("items[%d]: не указан image" % idx)
        img_path = Path(str(img_arg))
        if not img_path.is_absolute():
            img_path = spec_path / img_path
        if not img_path.exists():
            raise SpecError("items[%d]: файл изображения не найден: %s" % (idx, img_path))
        try:
            with Image.open(str(img_path)) as im:
                iw, ih = im.size
            data = img_path.read_bytes()
        except Exception as exc:
            raise SpecError("items[%d]: не удалось прочитать изображение %s: %s" % (idx, img_path, exc))
        ext = img_path.suffix.lower()
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/gif" if ext == ".gif" else "image/png")
        w = float(it.get("w", col_w))
        w = min(w, col_w)
        h = w * ih / iw
        cap_text = str(it.get("caption", "")).strip()
        if not cap_text:
            cap_text = "Рисунок %d – %s" % (idx + 1, img_path.stem.replace("_", " "))
        elif not cap_text.casefold().startswith("рисунок"):
            cap_text = "Рисунок %d – %s" % (idx + 1, cap_text)
        note_text = str(it.get("note", "") or "").strip()
        cap_lines = _wrap(cap_text, cap_fs, w)
        note_lines = _wrap(note_text, note_fs, w) if note_text else []
        cap_h = len(cap_lines) * line_h
        note_h = len(note_lines) * line_h
        total_h = h + 6.0 + cap_h + (8.0 + note_h if note_lines else 0.0)
        items.append({"idx": idx, "path": str(img_path), "data": data, "mime": mime,
                      "w": w, "h": h, "cap_w": col_w, "cap_lines": cap_lines,
                      "note_lines": note_lines, "cap_h": cap_h, "note_h": note_h,
                      "total_h": total_h, "col": it.get("col", idx % cols)})

    # auto-rows: последовательно по columns (col из item используется как подсказка)
    rows = []
    for it in items:
        if not rows or len(rows[-1]) >= cols:
            rows.append([])
        rows[-1].append(it)
    total_h = sum(max(x["total_h"] for x in row) for row in rows) + gap_y * (len(rows) - 1)
    if total_h > safe_h:
        raise SpecError("изображения с подписями (%.0f px) не помещаются в свободную область "
                        "листа %s %s (%.0f px); уменьшите изображения/columns или увеличьте формат"
                        % (total_h, fmt, orientation, safe_h))
    y_cursor = sy0 + (safe_h - total_h) / 2.0

    page_w, page_h = w_mm * K, h_mm * K
    mxfile = ET.Element("mxfile", {"host": "app.diagrams.net", "type": "device", "compressed": "false"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": "gost-demo-sheet",
                                                "name": str(spec.get("name", "Примеры интерфейсов"))})
    model = ET.SubElement(diagram, "mxGraphModel", {
        "dx": "1000", "dy": "800", "grid": "1", "gridSize": "10", "guides": "1",
        "tooltips": "1", "connect": "1", "arrows": "1", "fold": "1", "page": "1",
        "pageScale": "1", "pageWidth": "%.2f" % page_w, "pageHeight": "%.2f" % page_h,
        "background": "#FFFFFF", "math": "0", "shadow": "0",
        "gost": str(frame_spec.get("gost", "ГОСТ Р 2.104-2023")),
        "frameStyle": frame_style,
    })
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "frame-layer", "value": "Рамка", "parent": "0"})
    ET.SubElement(root, "mxCell", {"id": "content-layer", "value": "Содержимое", "parent": "0"})
    for c in frame_cells:
        root.append(c)
    for row in rows:
        row_h = max(x["total_h"] for x in row)
        row_w = len(row) * col_w + (len(row) - 1) * gap_x
        x_cursor = sx0 + (safe_w - row_w) / 2.0
        for it in row:
            idx = it["idx"]
            x = x_cursor
            b64 = base64.b64encode(it["data"]).decode("ascii")
            style = ("shape=image;html=0;imageAspect=1;aspect=fixed;"
                     "image=data:%s,%s;" % (it["mime"], b64))
            c = ET.Element("mxCell", {"id": "demo-img-%d" % idx, "parent": "content-layer",
                                      "vertex": "1", "value": "", "style": style})
            ET.SubElement(c, "mxGeometry", {"x": "%.2f" % (x + (col_w - it["w"]) / 2.0),
                                            "y": "%.2f" % y_cursor,
                                            "width": "%.2f" % it["w"], "height": "%.2f" % it["h"],
                                            "as": "geometry"})
            root.append(c)
            ty = y_cursor + it["h"] + 6.0
            cap_style = ("text;html=0;align=center;verticalAlign=top;fillColor=none;strokeColor=none;"
                         "whiteSpace=wrap;fontFamily=%s;fontSize=%g;fontStyle=%d;fontColor=#000000;"
                         % (mbs.FONT, cap_fs, mbs.FONT_STYLE))
            cap = ET.Element("mxCell", {"id": "demo-cap-%d" % idx, "parent": "content-layer",
                                        "vertex": "1", "value": "\n".join(it["cap_lines"]),
                                        "style": cap_style})
            ET.SubElement(cap, "mxGeometry", {"x": "%.2f" % x, "y": "%.2f" % ty,
                                              "width": "%.2f" % col_w,
                                              "height": "%.2f" % max(it["cap_h"], line_h),
                                              "as": "geometry"})
            root.append(cap)
            if it["note_lines"]:
                ny = ty + it["cap_h"] + 4.0
                nstyle = ("text;html=0;align=left;verticalAlign=top;fillColor=none;strokeColor=none;"
                          "whiteSpace=wrap;fontFamily=%s;fontSize=%g;fontStyle=%d;fontColor=#000000;"
                          % (mbs.FONT, note_fs, mbs.FONT_STYLE))
                note = ET.Element("mxCell", {"id": "demo-note-%d" % idx, "parent": "content-layer",
                                             "vertex": "1", "value": "\n".join(it["note_lines"]),
                                             "style": nstyle})
                ET.SubElement(note, "mxGeometry", {"x": "%.2f" % x, "y": "%.2f" % ny,
                                                   "width": "%.2f" % col_w,
                                                   "height": "%.2f" % max(it["note_h"], line_h),
                                                   "as": "geometry"})
                root.append(note)
            x_cursor += col_w + gap_x
        y_cursor += row_h + gap_y

    ET.indent(mxfile, space="  ")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(mxfile).write(out, encoding="utf-8", xml_declaration=True)
    return out, len(items), w_mm, h_mm, frame_style


def main():
    p = argparse.ArgumentParser(description="Генератор листа «Примеры интерфейсов» (скриншоты + подписи)")
    p.add_argument("--spec", required=True, help="JSON-описание листа")
    p.add_argument("--output", required=True, help="куда сохранить .drawio")
    p.add_argument("--font-family", default="",
                   help="семейство шрифта (в комплекте только OpenGOST type B; другой TTF скачайте "
                        "и положите в assets/font)")
    p.add_argument("--font-style", choices=[0, 2], type=int, default=0,
                   help="fontStyle: 0 — прямое (OpenGOST type B Regular); 2 — синтетический курсив, "
                        "только по явному согласию")
    args = p.parse_args()
    if args.font_family:
        mbs.FONT = args.font_family
    if args.font_family or args.font_style:
        mbs.FONT_STYLE = args.font_style
        mbs._refresh_font_globals()
    try:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        spec["_spec_path"] = str(Path(args.spec).parent)
        out, n, w_mm, h_mm, style = build_demo(spec, args.output)
    except (SpecError, OSError, json.JSONDecodeError) as exc:
        print("ОШИБКА: %s" % exc, file=sys.stderr)
        sys.exit(1)
    print("Создано: %s" % out)
    print("Изображений: %d; лист %.1f×%.1f мм; рамка: %s; подписи/аннотации включены" % (
        n, w_mm, h_mm, style))
    try:
        import check_drawio as _cd
        v = _cd.Validator(out, "demo", True, mbs.FONT, False, "auto", "any")
        v.runs()
        print("Валидатор: ошибок %d, предупреждений %d." % (len(v.errors), len(v.warnings)))
        for e in v.errors[:10]:
            print("  ❌", e)
        for w in v.warnings[:10]:
            print("  ⚠️", w)
        if v.errors:
            sys.exit(1)
    except ImportError:
        print("ВНИМАНИЕ: check_drawio.py не найден рядом — проверьте валидатором вручную")


if __name__ == "__main__":
    main()
