#!/usr/bin/env python3
"""Установка чертёжных шрифтов ГОСТ 2.304-81 из assets/font в операционную систему.

Скрипт-помощник для скилла gost-drawings: без установленного в ОС шрифта draw.io
подставит другой при экспорте PNG/SVG/PDF. Установка идёт для текущего пользователя
(без прав администратора): Windows — %LOCALAPPDATA%\\Microsoft\\Windows\\Fonts + реестр
HKCU; Linux — ~/.local/share/fonts/gost + fc-cache; macOS — ~/Library/Fonts.

Запуск:
  python -B install_fonts.py --check                 # что установлено (код 0/1)
  python -B install_fonts.py                         # установить GOST Type BU
  python -B install_fonts.py --font "ГОСТ тип А"     # конкретное семейство (оба начертания)
  python -B install_fonts.py --all                   # весь поддерживаемый комплект
  python -B install_fonts.py --all --dry-run         # только показать план
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONT_DIR = HERE.parent / "assets" / "font"
DEFAULT_FAMILY = "GOST Type BU"

# семейство draw.io -> файлы TTF (для ГОСТ тип А/В ставятся оба начертания — прямое и наклонное)
FAMILIES = {
    "GOST Type BU": ["GOST_BU.TTF"],
    "ГОСТ тип А": ["ГОСТ тип А.ttf", "ГОСТ тип А наклонный.ttf"],
    "ГОСТ тип В": ["ГОСТ тип В.ttf", "ГОСТ тип В наклонный.ttf"],
    "GOST type A": ["GOST.TTF"],
    "GOST type B": ["GOST_0.TTF"],
}


def user_font_dir():
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Microsoft" / "Windows" / "Fonts"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Fonts"
    return Path.home() / ".local" / "share" / "fonts" / "gost"


def installed_paths(filename):
    """Где файл шрифта уже лежит в системе (пользовательская и общая папки)."""
    home = Path.home()
    cands = [
        user_font_dir() / filename,
        Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / filename,
        home / ".local" / "share" / "fonts" / filename,
        home / ".fonts" / filename,
        Path("/usr/local/share/fonts/gost") / filename,
        Path("/usr/share/fonts/truetype/gost") / filename,
        Path("/usr/share/fonts/truetype/opengost") / filename,
        Path("/usr/share/fonts/truetype/gost") / filename,
    ]
    out = []
    for p in cands:
        if p.exists() and all(p != q for q in out):
            out.append(p)
    return out


def font_display_name(path):
    """Полное имя шрифта из Windows Unicode-записи TTF (для реестра Windows)."""
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(str(path))
        fallback = ""
        for nid in (4, 1):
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
            if fallback:
                return fallback
        return path.stem
    except Exception:
        return path.stem


def install_windows(src, dest):
    import ctypes
    import winreg
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(src), str(dest))
    display = font_display_name(src)
    key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows NT\CurrentVersion\Fonts",
                             0, winreg.KEY_SET_VALUE)
    try:
        winreg.SetValueEx(key, "%s (TrueType)" % display, 0, winreg.REG_SZ, str(dest))
    finally:
        winreg.CloseKey(key)
    gdi32 = ctypes.windll.gdi32
    user32 = ctypes.windll.user32
    added = gdi32.AddFontResourceW(str(dest))
    user32.SendMessageTimeoutW(0xFFFF, 0x001D, 0, 0, 0x0002, 5000, None)
    return added


def install_unix(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(src), str(dest))
    if sys.platform != "darwin":
        fc_cache = shutil.which("fc-cache")
        if fc_cache:
            subprocess.run([fc_cache, "-f", str(dest.parent)], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 1


def install_file(src, dest):
    if sys.platform == "win32":
        return install_windows(src, dest)
    return install_unix(src, dest)


def resolve_family(value):
    key = value.strip()
    for fam in FAMILIES:
        if fam.casefold() == key.casefold():
            return fam
    for fam, files in FAMILIES.items():
        if any(f.casefold() == key.casefold() or Path(f).stem.casefold() == key.casefold()
               for f in files):
            return fam
    return None


def main():
    p = argparse.ArgumentParser(description="Установка чертёжных шрифтов ГОСТ 2.304-81 в ОС")
    p.add_argument("--check", action="store_true", help="только проверить, что установлено")
    p.add_argument("--font", action="append", default=[],
                   help="семейство или файл TTF из assets/font (можно повторять)")
    p.add_argument("--all", action="store_true", help="весь комплект шрифтов")
    p.add_argument("--dry-run", action="store_true", help="показать план, ничего не устанавливать")
    args = p.parse_args()

    targets = list(FAMILIES) if args.all else []
    for value in args.font:
        fam = resolve_family(value)
        if not fam:
            print("ОШИБКА: неизвестный шрифт %r. Доступно: %s"
                  % (value, ", ".join(FAMILIES)), file=sys.stderr)
            sys.exit(2)
        if fam not in targets:
            targets.append(fam)
    explicit = bool(targets)
    if not targets:
        targets = [DEFAULT_FAMILY]

    if args.check:
        for fam in FAMILIES:
            files = FAMILIES[fam]
            found = {fn: installed_paths(fn) for fn in files}
            ok = all(found.values())
            print("[%s] %-30s %s" % ("OK" if ok else "--", fam,
                                     ", ".join(files)))
            for fn in files:
                if found[fn]:
                    print("       %s: %s" % (fn, found[fn][0]))
                else:
                    print("       %s: не установлен" % fn)
        if args.all:
            all_ok = all(installed_paths(fn) for files in FAMILIES.values() for fn in files)
        else:
            all_ok = all(installed_paths(fn) for fam in targets for fn in FAMILIES[fam])
        if not all_ok:
            print("Установить: python -B %s --font \"<семейство>\" (или --all)"
                  % Path(__file__).name)
        sys.exit(0 if all_ok else 1)

    dest_dir = user_font_dir()
    failed = False
    for fam in targets:
        for fn in FAMILIES[fam]:
            src = FONT_DIR / fn
            if not src.exists():
                print("ОШИБКА: нет файла %s в assets/font" % fn, file=sys.stderr)
                failed = True
                continue
            dest = dest_dir / fn
            if args.dry_run:
                print("[dry-run] %s: %s -> %s" % (fam, src.name, dest))
                continue
            same = [p for p in installed_paths(fn)
                    if p.exists() and p.read_bytes() == src.read_bytes()]
            if same:
                print("[OK] %s — уже установлен: %s" % (fam, same[0]))
                continue
            try:
                added = install_file(src, dest)
            except Exception as exc:
                print("ОШИБКА: не удалось установить %s: %s" % (fn, exc), file=sys.stderr)
                failed = True
                continue
            if installed_paths(fn):
                print("[OK] %s — установлен: %s" % (fam, dest))
            else:
                print("ВНИМАНИЕ: %s скопирован в %s, но проверка установки не прошла"
                      % (fn, dest), file=sys.stderr)
                failed = True
    if failed:
        sys.exit(1)
    if args.dry_run:
        print("План вывода (dry-run): ничего не изменено.")
        return
    print("Готово. Если draw.io был открыт — перезапустите его, чтобы он увидел новый шрифт.")
    print("Проверка: python -B %s --check" % Path(__file__).name)


if __name__ == "__main__":
    main()
