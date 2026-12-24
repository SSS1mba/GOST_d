#!/usr/bin/env python3
"""Проверка окружения для скиллов gost-check / gost-drawings / engineering-frame.

Проверяет пакеты, draw.io, соседние скиллы и шрифты:
- наличие шрифтов в assets/font и в системе;
- что «наклонный» шрифт действительно наклонный — по геометрии контуров, а не по имени.
Запуск: python -B check_env.py
Код возврата 0 — всё обязательное на месте; 1 — чего-то не хватает.
"""
import importlib
import math
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent.parent
FONT_DIR = HERE.parent / "assets" / "font"

# файл в assets/font -> (семейство, тип, начертание, обязателен ли в ОС)
FONT_SPECS = {
    "GOST_BU.TTF": ("GOST Type BU", "Б", "прямое", True),
    "ГОСТ тип А.ttf": ("ГОСТ тип А", "А", "прямое", False),
    "ГОСТ тип А наклонный.ttf": ("ГОСТ тип А", "А", "наклонное", False),
    "ГОСТ тип В.ttf": ("ГОСТ тип В", "Б", "прямое (фиксированная ширина знака)", False),
    "ГОСТ тип В наклонный.ttf": ("ГОСТ тип В", "Б", "наклонное (фиксированная ширина знака)", False),
    "GOST.TTF": ("GOST type A", "А", "прямое", False),
    "GOST_0.TTF": ("GOST type B", "Б", "прямое", False),
    "GOST_AU.TTF": ("GOST Type AU", "А", "прямое (не рекомендуется: fsType=2)", False),
}


def font_slant_deg(path):
    """Наклон по контурам глифов (градусы от вертикали), не по имени файла."""
    try:
        from fontTools.ttLib import TTFont
    except Exception:
        return None
    try:
        f = TTFont(str(path))
        glyf = f["glyf"]
        cmap = f.getBestCmap()
        slopes = []
        for cp in (0x48, 0x49, 0x41D, 0x41F, 0x42, 0x415):  # H I Н П В А
            gn = cmap.get(cp)
            if not gn:
                continue
            try:
                coords, _ends, _flags = glyf[gn].getCoordinates(glyf)
            except Exception:
                continue
            if len(coords) < 4:
                continue
            xs = [p[0] for p in coords]
            ys = [p[1] for p in coords]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            den = sum((y - my) ** 2 for y in ys)
            if den <= 0:
                continue
            num = sum((y - my) * (x - mx) for x, y in coords)
            slopes.append(num / den)
        if not slopes:
            return None
        slopes.sort()
        med = slopes[len(slopes) // 2]
        return math.degrees(math.atan(med))
    except Exception:
        return None


def font_names(path):
    """Имена семейства/начертания/полного имени из Windows Unicode-записей TTF."""
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(str(path))

        def best(nid):
            fallback = ""
            for rec in f["name"].names:
                if rec.nameID != nid:
                    continue
                try:
                    txt = rec.toUnicode()
                except Exception:
                    continue
                if rec.platformID == 3 and rec.langID == 0x0409:
                    return txt
                if not fallback and rec.platformID in (0, 3):
                    fallback = txt
            return fallback
        return (best(1), best(2), best(4))
    except Exception:
        return ("", "", "")


def check(name, ok, detail="", required=True, fail_detail=None):
    mark = "OK " if ok else ("FAIL" if required else "WARN")
    text = detail if ok else (fail_detail or detail)
    print("[%s] %s%s" % (mark, name, (": " + text) if text else ""))
    return ok or not required


def system_font_candidates(filename):
    home = Path.home()
    return [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / filename,
        home / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts" / filename,
        home / ".local" / "share" / "fonts" / filename,
        home / ".fonts" / filename,
        Path("/usr/share/fonts/truetype/gost") / filename,
    ]


def main():
    ok = True
    ok &= check("Python >= 3.10", sys.version_info >= (3, 10), sys.version.split()[0])
    for mod, req in (("PIL", True), ("pymupdf", True), ("fontTools", False), ("lxml", False)):
        try:
            importlib.import_module(mod)
            ok &= check("Python-пакет %s" % mod, True, "", required=req)
        except Exception:
            ok &= check("Python-пакет %s" % mod, False, "pip install %s" % (
                "pillow" if mod == "PIL" else mod), required=req)

    drawio = None
    for cand in (os.environ.get("DRAWIO_EXE"),
                 r"C:\Program Files\draw.io\draw.io.exe",
                 shutil.which("drawio"), shutil.which("draw.io")):
        if cand and Path(cand).exists():
            drawio = cand
            break
    ok &= check("draw.io CLI", bool(drawio), drawio or "", required=True,
                fail_detail="установите draw.io Desktop")

    # ---- встроенные шрифты: наличие, семья, геометрия наклона ----
    for fn, (family, typ, style, _req) in FONT_SPECS.items():
        p = FONT_DIR / fn
        present = p.exists()
        ok &= check("Встроенный шрифт %s" % fn, present,
                    "%s (тип %s, %s)" % (family, typ, style), required=True,
                    fail_detail="файл отсутствует в assets/font — шрифты идут комплектом")
        if present:
            geom = font_slant_deg(p)
            fam, sub, full = font_names(p)
            if geom is None:
                print("     наклон: неизвестен (нет fontTools/не удалось прочитать контуры)")
            else:
                want_slanted = "наклон" in style
                truly = abs(geom) >= 4.0
                label = "наклонный" if truly else "прямой"
                if want_slanted and not truly:
                    ok &= check("  проверка наклона %s" % fn, False,
                                "геометрия контуров: %.1f° — прямолинейный, хотя помечен как наклонный"
                                % geom, required=True)
                else:
                    print("     наклон по контурам: %.1f° (%s); name=%r/%r/%r"
                          % (geom, label, fam, sub, full))
                    if family and fam and family not in fam:
                        print("     ВНИМАНИЕ: ожидалось семейство %r, в TTF %r" % (family, fam))

    # ---- установленные в системе шрифты ----
    default_file = "GOST_BU.TTF"
    default_installed = any(p.exists() for p in system_font_candidates(default_file))
    ok &= check("Шрифт GOST Type BU (по умолчанию) установлен в ОС", default_installed,
                default_file, required=True,
                fail_detail="запустите: python -B scripts/install_fonts.py (или установите "
                            "assets/font/GOST_BU.TTF вручную)")
    # наклонные шрифты в системе: проверяем именно геометрию установленного файла
    for fn in ("ГОСТ тип А наклонный.ttf", "ГОСТ тип В наклонный.ttf"):
        found = [p for p in system_font_candidates(fn) if p.exists()]
        if not found:
            print("[INFO] Наклонный шрифт %s в ОС не установлен — при выборе наклонного начертания "
                  "установите его из assets/font" % fn)
            continue
        geom = font_slant_deg(found[0])
        if geom is None:
            print("[WARN] %s установлен, но проверить наклон контуров не удалось" % fn)
        else:
            ok &= check("Установленный наклонный %s" % fn, abs(geom) >= 4.0,
                        "наклон по контурам %.1f°" % geom, required=True,
                        fail_detail="файл в системе прямой (%.1f°) — переустановите из assets/font" % geom)

    for name in ("gost-check", "gost-drawings", "engineering-frame"):
        ok &= check("Скилл %s" % name, (SKILLS / name / "SKILL.md").exists(),
                    str(SKILLS / name), required=False,
                    fail_detail="установите %s рядом с gost-drawings (в одном каталоге скиллов)" % name)
    lib_index = SKILLS / "gost-check" / "reference" / "library" / "INDEX.md"
    ok &= check("Библиотека ГОСТ (соседний gost-check)", lib_index.exists(),
                str(lib_index), required=False,
                fail_detail="установите gost-check рядом с gost-drawings: не найдена "
                            "../gost-check/reference/library/INDEX.md")
    frame_script = SKILLS / "engineering-frame" / "scripts" / "make_frame.py"
    ok &= check("Генератор рамки (соседний engineering-frame)", frame_script.exists(),
                str(frame_script), required=False,
                fail_detail="установите engineering-frame рядом с gost-drawings: не найден "
                            "../engineering-frame/scripts/make_frame.py")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
