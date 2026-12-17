#!/usr/bin/env python3
"""Экспорт .drawio → PNG (300 dpi, размер страницы) и SVG (текст в кривых).

Требуется draw.io CLI (Windows: C:\\Program Files\\draw.io\\draw.io.exe) и PyMuPDF для SVG.
Пример:
  python -B export_drawio.py "gost_result/Draw.io/block.drawio" --outdir gost_result
Результат: <outdir>/PNG/<имя>.png (с DPI=300 в метаданных) и <outdir>/SVG/<имя>.svg.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True


def find_drawio(arg):
    candidates = [arg, os.environ.get("DRAWIO_EXE"), r"C:\Program Files\draw.io\draw.io.exe",
                  shutil.which("drawio"), shutil.which("draw.io")]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def read_page(path):
    root = ET.parse(path).getroot()
    model = root.find(".//mxGraphModel")
    if model is None:
        raise ValueError("в файле нет mxGraphModel")
    return float(model.get("pageWidth", 0)), float(model.get("pageHeight", 0))


def wait_file(path, timeout=60.0):
    # Ждём не только появления файла, но и стабилизации размера: draw.io на Windows
    # может вернуть управление раньше, чем допишет PNG/PDF (иначе экспорт обрежется).
    t0 = time.time()
    last_size = -1
    while time.time() - t0 < timeout:
        if path.exists():
            size = path.stat().st_size
            if size > 500 and size == last_size:
                return True
            last_size = size
        time.sleep(0.3)
    return False


def main():
    p = argparse.ArgumentParser(description="Экспорт Draw.io в PNG 300 dpi и SVG (текст в кривых)")
    p.add_argument("drawio", help="исходный .drawio")
    p.add_argument("--outdir", default="gost_result", help="папка результата (PNG/ и SVG/ внутри)")
    p.add_argument("--drawio-exe", default="", help="путь к draw.io.exe / drawio")
    p.add_argument("--scale", type=float, default=3.0, help="масштаб PNG (3 = 300 dpi для 100 ед/дюйм)")
    p.add_argument("--dpi", type=int, default=300, help="DPI в метаданных PNG")
    p.add_argument("--no-png", action="store_true")
    p.add_argument("--no-svg", action="store_true")
    p.add_argument("--no-font", action="store_true", help="не копировать font/ в outdir")
    args = p.parse_args()

    src = Path(args.drawio).resolve()
    if not src.exists():
        print("ОШИБКА: файл не найден:", src, file=sys.stderr)
        sys.exit(1)
    exe = find_drawio(args.drawio_exe)
    if not exe:
        print("ОШИБКА: не найден draw.io CLI (укажите --drawio-exe)", file=sys.stderr)
        sys.exit(1)
    try:
        pw, ph = read_page(src)
    except Exception as exc:
        print("ОШИБКА: %s" % exc, file=sys.stderr)
        sys.exit(1)
    outdir = Path(args.outdir)
    base = src.stem
    with tempfile.TemporaryDirectory(prefix="gost_export_") as td:
        td = Path(td)
        if not (args.no_png and args.no_svg):
            try:
                import pymupdf
            except Exception:
                print("ОШИБКА: для PNG/SVG нужен PyMuPDF (pip install pymupdf)", file=sys.stderr)
                sys.exit(1)
            # Один PDF из draw.io: векторный, без ограничения размера растрового экспорта
            # (draw.io PNG-экспорт обрезает большие листы на ~100 МБ битмапа).
            tmp_pdf = td / "page.pdf"
            subprocess.run([exe, "--export", "--format", "pdf", "--size", "page",
                            "--output", str(tmp_pdf), str(src)],
                           capture_output=True, text=True, timeout=120)
            if not wait_file(tmp_pdf):
                print("ОШИБКА: draw.io не создал PDF", file=sys.stderr)
                sys.exit(1)
            doc = pymupdf.open(str(tmp_pdf))
            page = doc[0]
            if not args.no_png:
                try:
                    from PIL import Image
                except Exception:
                    print("ОШИБКА: для PNG нужен Pillow (pip install pillow)", file=sys.stderr)
                    doc.close()
                    sys.exit(1)
                ew, eh = round(pw * args.scale), round(ph * args.scale)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(ew / page.rect.width,
                                                             eh / page.rect.height),
                                      alpha=False)
                tmp = td / "page.png"
                pix.save(str(tmp))
                im = Image.open(tmp).convert("RGB")
                out = outdir / "PNG" / (base + ".png")
                out.parent.mkdir(parents=True, exist_ok=True)
                im.save(out, dpi=(args.dpi, args.dpi))
                print("PNG:", out, im.size, "dpi", args.dpi)
            if not args.no_svg:
                svg = page.get_svg_image(text_as_path=True)
                pdf_w, pdf_h = page.rect.width, page.rect.height
                title = escape(base.replace("_", " "))
                svg = re.sub(r'<svg ([^>]*?)width="[^"]+" height="[^"]+"',
                             lambda m: '<svg ' + m.group(1) + 'width="%d" height="%d"' % (round(pw), round(ph)),
                             svg, count=1)
                m = re.match(r'(<svg[^>]*>)', svg)
                inject = ('\n<title>%s</title>\n<rect x="0" y="0" width="%.2f" height="%.2f" fill="#FFFFFF"/>'
                          % (title, pdf_w, pdf_h))
                svg = svg[:m.end()] + inject + svg[m.end():]
                out = outdir / "SVG" / (base + ".svg")
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(svg, encoding="utf-8")
                print("SVG:", out, "text elements:", svg.count("<text"))
            doc.close()
    if not args.no_font:
        candidates = [
            Path(__file__).resolve().parent.parent / "assets" / "font",
            Path(__file__).resolve().parent.parent.parent / "engineering-frame" / "assets" / "font",
            Path(__file__).resolve().parent.parent.parent / "gost-check" / "assets" / "font",
        ]
        for d in candidates:
            if (d / "OpenGOSTtypeB-Regular.ttf").exists():
                fout = outdir / "font"
                fout.mkdir(parents=True, exist_ok=True)
                for fn in ("OpenGOSTtypeB-Regular.ttf", "FONTLOG.txt", "LICENSE.txt"):
                    if (d / fn).exists():
                        shutil.copyfile(d / fn, fout / fn)
                print("FONT:", fout)
                break


if __name__ == "__main__":
    main()
