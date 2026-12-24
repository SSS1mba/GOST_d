#!/usr/bin/env python3
"""Проверка окружения для скиллов gost-check / gost-drawings / engineering-frame.

Запуск: python -B check_env.py
Код возврата 0 — всё обязательное на месте; 1 — чего-то не хватает.
"""
import importlib
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parent.parent


def check(name, ok, detail="", required=True, fail_detail=None):
    mark = "OK " if ok else ("FAIL" if required else "WARN")
    text = detail if ok else (fail_detail or detail)
    print("[%s] %s%s" % (mark, name, (": " + text) if text else ""))
    return ok or not required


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

    home = Path.home()
    font_cands = [
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "OpenGOSTtypeB-Regular.ttf",
        home / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts" / "OpenGOSTtypeB-Regular.ttf",
        home / ".local" / "share" / "fonts" / "OpenGOSTtypeB-Regular.ttf",
        home / ".fonts" / "OpenGOSTtypeB-Regular.ttf",
    ]
    font_ok = any(p.exists() for p in font_cands)
    ok &= check("Шрифт OpenGOST type B установлен", font_ok, "OpenGOSTtypeB-Regular.ttf", required=True,
                fail_detail="установите assets/font/OpenGOSTtypeB-Regular.ttf")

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
