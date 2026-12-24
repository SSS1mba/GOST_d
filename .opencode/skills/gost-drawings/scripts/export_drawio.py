#!/usr/bin/env python3
"""Экспорт .drawio → PNG (300 dpi, размер страницы) и SVG (текст в кривых).

Поддерживает сжатые и многолистовые .drawio (каждая страница экспортируется отдельно).
Пример:
  python -B export_drawio.py "gost_result/Draw.io/block.drawio" --outdir gost_result
  python -B export_drawio.py "файл.drawio" --outdir tmp_preview --preview-only
Результат: <outdir>/PNG/<имя>.png (DPI в метаданных), <outdir>/SVG/<имя>.svg,
опционально <outdir>/PREVIEW/<имя>.png.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape

sys.dont_write_bytecode = True

from drawio_common import load_pages, page_size, parse_style, safe_filename_part

DEFAULT_FONT = "GOST Type BU"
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


def find_drawio(arg):
    candidates = [arg, os.environ.get("DRAWIO_EXE"), r"C:\Program Files\draw.io\draw.io.exe",
                  shutil.which("drawio"), shutil.which("draw.io")]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def wait_file(path, timeout=60.0):
    # Ждём не только появления файла, но и стабилизации размера: draw.io на Windows
    # может вернуть управление раньше, чем допишет PDF.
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


def _system_font_paths(filename):
    home = Path.home()
    return [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / filename,
        home / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts" / filename,
        home / ".local" / "share" / "fonts" / filename,
        home / ".fonts" / filename,
        Path("/usr/share/fonts/truetype/opengost") / filename,
        Path("/usr/share/fonts/truetype/gost") / filename,
        Path("/usr/share/fonts/truetype/gost") / filename,
    ]


def font_installed(filename="GOST_BU.TTF"):
    return any(p.exists() for p in _system_font_paths(filename))


def expected_font_specs(path):
    """Пары (семейство, fontStyle) шрифтов, реально использованные в .drawio."""
    try:
        pages = load_pages(path)
    except Exception:
        return []
    counts = {}
    for page in pages:
        for c in page["model"].iter("mxCell"):
            if not (c.get("value") or "").strip():
                continue
            st = parse_style(c.get("style") or "")
            ff = st.get("fontFamily")
            if ff:
                fstyle = str(st.get("fontStyle", "0") or "0").strip()
                key = (ff, "2" if fstyle == "2" else "0")
                counts[key] = counts.get(key, 0) + 1
    return sorted(counts, key=counts.get, reverse=True)


def expected_families(path):
    seen = []
    for fam, _style in expected_font_specs(path):
        if fam not in seen:
            seen.append(fam)
    return seen


def expected_font_files(path):
    """Имена TTF, которые должны быть установлены для шрифтов из .drawio."""
    files = []
    for fam, style in expected_font_specs(path):
        if fam in FONT_FILES:
            fn = FONT_ITALIC_FILES.get(fam) if style == "2" else None
            fn = fn or FONT_FILES.get(fam)
            if fn and fn not in files:
                files.append(fn)
    return files


def _font_tokens(families, extra=()):
    toks = set()
    for fam in list(families) + list(extra):
        s = str(fam).strip()
        if not s:
            continue
        toks.add(s.lower())
        toks.add(re.sub(r"[\s_\-]+", "", s).lower())
        toks.add(re.sub(r"[^0-9a-zа-яё]+", "", s.lower()))
    return {t for t in toks if len(t) >= 4}


def _pdf_font_text(fonts):
    """Нормализованные имена шрифтов PDF (чинит UTF-8-в-latin1 в именах кириллических шрифтов)."""
    parts = []
    for f in fonts:
        for item in f:
            s = str(item)
            try:
                s = s.encode("latin-1").decode("utf-8")
            except Exception:
                pass
            parts.append(s)
    return re.sub(r"[^0-9a-zа-яё]+", "", " ".join(parts).lower())


def check_installed_fonts(path_or_files):
    if isinstance(path_or_files, (str, Path)):
        files = expected_font_files(path_or_files)
    else:
        files = list(path_or_files)
    missing = []
    for fn in files:
        if not font_installed(fn):
            fams = [fam for fam, f in FONT_FILES.items() if f == fn] + \
                   [fam for fam, f in FONT_ITALIC_FILES.items() if f == fn]
            missing.append("%s (%s)" % ("/".join(sorted(set(fams))) or fn, fn))
    return missing


def effective_scale(args):
    if args.scale is not None:
        return float(args.scale)
    return float(args.dpi) / 100.0


def svg_physical_size(pw, ph):
    """Физический размер SVG в мм из размеров страницы draw.io (px при 100 dpi)."""
    return "%.2fmm" % (float(pw) * 25.4 / 100.0), "%.2fmm" % (float(ph) * 25.4 / 100.0)


def export_one(src, exe, outdir, args):
    try:
        pages = load_pages(src)
    except Exception as exc:
        print("ОШИБКА: %s (%s)" % (exc, src.name), file=sys.stderr)
        return False
    if len(pages) > 1:
        print("ВНИМАНИЕ: многолистовой файл %s: %d страниц — экспортируются все"
              % (src.name, len(pages)), file=sys.stderr)
    families = expected_families(src)
    if not args.allow_missing_font:
        missing = check_installed_fonts(src)
        if missing:
            print("ОШИБКА: в ОС не установлены шрифты, использованные в файле: %s — установите их: "
                  "python -B install_fonts.py --font \"<семейство>\" (или --all) или используйте "
                  "--allow-missing-font" % ", ".join(missing), file=sys.stderr)
            return False
    scale = effective_scale(args)
    base_stem = src.stem
    ok = True
    with tempfile.TemporaryDirectory(prefix="gost_export_") as td:
        td = Path(td)
        try:
            import pymupdf
        except Exception:
            print("ОШИБКА: нужен PyMuPDF (pip install pymupdf)", file=sys.stderr)
            return False
        try:
            from PIL import Image
        except Exception:
            Image = None

        for idx, page_info in enumerate(pages):
            page_name = page_info["name"]
            pw, ph = page_size(page_info["model"])
            if len(pages) == 1:
                base = base_stem
            else:
                base = "%s - %02d %s" % (base_stem, idx + 1, safe_filename_part(page_name))
            tmp_pdf = td / ("page-%d.pdf" % idx)
            cmd = [exe, "--export", "--format", "pdf", "--size", "page",
                   "--output", str(tmp_pdf)]
            if len(pages) > 1:
                cmd += ["--page-index", str(idx)]
            cmd.append(str(src))
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=120)
            except Exception as exc:
                print("ОШИБКА: не удалось запустить draw.io (%s)" % exc, file=sys.stderr)
                return False
            if proc.returncode != 0:
                print("ОШИБКА: draw.io вернул код %d (%s)\n%s"
                      % (proc.returncode, src.name, (proc.stderr or proc.stdout or "")[:500]),
                      file=sys.stderr)
                return False
            if not wait_file(tmp_pdf):
                print("ОШИБКА: draw.io не создал PDF (%s)\n%s"
                      % (src.name, (proc.stderr or proc.stdout or "")[:500]), file=sys.stderr)
                return False
            doc = pymupdf.open(str(tmp_pdf))
            if not doc:
                print("ОШИБКА: пустой PDF (%s)" % src.name, file=sys.stderr)
                return False
            page = doc[0]
            if not args.allow_missing_font:
                fonts = page.get_fonts()
                fonts_text = _pdf_font_text(fonts)
                tokens = _font_tokens(families or [DEFAULT_FONT], getattr(args, "font_name", []))
                if fonts and not any(t in fonts_text for t in tokens):
                    found = ", ".join(sorted({str(f[3]) for f in fonts if len(f) > 3}))
                    print("ОШИБКА: в PDF не найден ожидаемый шрифт (%s; найдены: %s) — установите "
                          "нужный TTF из assets/font, укажите --font-name или --allow-missing-font"
                          % (", ".join(sorted(families)) or DEFAULT_FONT, found), file=sys.stderr)
                    doc.close()
                    return False
            if not args.no_png:
                if Image is None:
                    print("ОШИБКА: для PNG нужен Pillow (pip install pillow)", file=sys.stderr)
                    doc.close()
                    return False
                ew, eh = round(pw * scale), round(ph * scale)
                pix = page.get_pixmap(matrix=pymupdf.Matrix(ew / page.rect.width,
                                                             eh / page.rect.height),
                                      alpha=False)
                tmp = td / ("page-%d.png" % idx)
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
                svg_w, svg_h = svg_physical_size(pw, ph)
                svg = re.sub(r'<svg ([^>]*?)width="[^"]+" height="[^"]+"',
                             lambda m: '<svg ' + m.group(1) + 'width="%s" height="%s"' % (svg_w, svg_h),
                             svg, count=1)
                m = re.match(r'(<svg[^>]*>)', svg)
                inject = ('\n<title>%s</title>\n<rect x="0" y="0" width="%.2f" height="%.2f" fill="#FFFFFF"/>'
                          % (title, pdf_w, pdf_h))
                svg = svg[:m.end()] + inject + svg[m.end():]
                out = outdir / "SVG" / (base + ".svg")
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(svg, encoding="utf-8")
                print("SVG:", out, "text elements:", svg.count("<text"))
            if getattr(args, "preview", False):
                zoom = float(getattr(args, "preview_width", 1200)) / page.rect.width
                pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
                out = outdir / "PREVIEW" / (base + ".png")
                out.parent.mkdir(parents=True, exist_ok=True)
                pix.save(str(out))
                print("PREVIEW:", out, pix.width, "x", pix.height)
            doc.close()
    return ok


def copy_font(outdir, filenames=None):
    """Скопировать в outdir/font только фактически использованные TTF и README (не весь комплект)."""
    candidates = [
        Path(__file__).resolve().parent.parent / "assets" / "font",
        Path(__file__).resolve().parent.parent.parent / "engineering-frame" / "assets" / "font",
        Path(__file__).resolve().parent.parent.parent / "gost-check" / "assets" / "font",
    ]
    need = [fn for fn in (filenames or [FONT_FILES[DEFAULT_FONT]]) if fn]
    for d in candidates:
        if any((d / fn).exists() for fn in need) or (d / "README.md").exists():
            fout = outdir / "font"
            if fout.exists() and any(fout.iterdir()):
                return
            fout.mkdir(parents=True, exist_ok=True)
            for fn in need + ["README.md"]:
                src = d / fn
                if src.exists():
                    shutil.copyfile(src, fout / fn)
            print("FONT:", fout)
            return


def main():
    p = argparse.ArgumentParser(description="Экспорт Draw.io в PNG (300 dpi) и SVG (текст в кривых). "
                                             "Можно передать папку — экспортируются все *.drawio в ней.")
    p.add_argument("drawio", help="исходный .drawio или папка с *.drawio")
    p.add_argument("--outdir", default="gost_result", help="папка результата (PNG/, SVG/, PREVIEW/)")
    p.add_argument("--drawio-exe", default="", help="путь к draw.io.exe / drawio")
    p.add_argument("--scale", type=float, default=None,
                   help="масштаб PNG относительно 100 ед/дюйм; по умолчанию scale = dpi/100")
    p.add_argument("--dpi", type=int, default=300,
                   help="DPI PNG (по умолчанию 300; если --scale не задан, задаёт и масштаб)")
    p.add_argument("--no-png", action="store_true")
    p.add_argument("--no-svg", action="store_true")
    p.add_argument("--no-font", action="store_true", help="не копировать font/ в outdir")
    p.add_argument("--allow-missing-font", action="store_true",
                   help="разрешить экспорт без проверки установленного шрифта/имени шрифта в PDF")
    p.add_argument("--font-name", action="append", default=[],
                   help="доп. подстрока имени шрифта для проверки в PDF (можно повторять)")
    p.add_argument("--preview", action="store_true",
                   help="дополнительно сохранить PREVIEW/<имя>.png")
    p.add_argument("--preview-only", action="store_true",
                   help="ТОЛЬКО уменьшенный PREVIEW/<имя>.png (без PNG/SVG 300 dpi)")
    p.add_argument("--preview-width", type=int, default=1200,
                   help="ширина предпросмотра в px (по умолчанию 1200)")
    args = p.parse_args()
    if args.preview_only:
        args.no_png = True
        args.no_svg = True
        args.preview = True

    src = Path(args.drawio).resolve()
    if not src.exists():
        print("ОШИБКА: файл не найден:", src, file=sys.stderr)
        sys.exit(1)
    exe = find_drawio(args.drawio_exe)
    if not exe:
        print("ОШИБКА: не найден draw.io CLI (укажите --drawio-exe)", file=sys.stderr)
        sys.exit(1)
    outdir = Path(args.outdir)
    if src.is_dir():
        files = sorted(src.glob("*.drawio"))
        if not files:
            print("ОШИБКА: в папке нет *.drawio:", src, file=sys.stderr)
            sys.exit(1)
        failed = 0
        used = []
        for f in files:
            if not export_one(f, exe, outdir, args):
                failed += 1
            for fn in expected_font_files(f):
                if fn not in used:
                    used.append(fn)
        if not args.no_font and not args.preview_only:
            copy_font(outdir, used)
        if failed:
            sys.exit(1)
        return
    if not export_one(src, exe, outdir, args):
        sys.exit(1)
    if not args.no_font and not args.preview_only:
        copy_font(outdir, expected_font_files(src))


if __name__ == "__main__":
    main()
