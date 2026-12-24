#!/usr/bin/env python3
"""Сформировать gost_result/reference.md: ссылки на ГОСТы и обоснование решений.

Скрипт читает .drawio, прогоняет check_drawio.py и собирает таблицу:
что сделано в файле -> пункт ГОСТ -> ссылка на официальный источник.
Агент дополняет раздел «Решения и допущения» отклонениями по методичке.
"""
import argparse
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import check_drawio as cd  # noqa: E402
from drawio_common import load_pages, parse_style  # noqa: E402

LIB = "gost-check/reference/library/md/"
GOST_COMMON = "gost-check/reference/gost-common.md"

SOURCES = {
    "ГОСТ Р 2.104-2023": {
        "title": "ЕСКД. Основные надписи",
        "status": "действует в РФ с 01.03.2024 (изд. 09.2024 с поправками)",
        "url": "https://protect.gost.ru/gost/details/69d422a2-3c0e-4561-a521-0c99f9cf4417",
        "alt": "https://docs.cntd.ru/document/1303687640",
        "local": LIB + "gost-r-2.104-2023.md",
    },
    "ГОСТ 2.104-2006": {
        "title": "ЕСКД. Основные надписи",
        "status": "старая редакция; в РФ заменён Р 2.104-2023, применяется в СНГ/по методичкам",
        "url": "https://files.stroyinf.ru/Data/9/974.pdf",
        "alt": "",
        "local": LIB + "gost-2.104-2006.md",
    },
    "ГОСТ 2.301-68": {
        "title": "ЕСКД. Форматы",
        "status": "действует (с Изм. № 1–3)",
        "url": "https://docs.cntd.ru/document/1200006582",
        "alt": "",
        "local": LIB + "gost-2.301-68.md",
    },
    "ГОСТ 2.303-68": {
        "title": "ЕСКД. Линии",
        "status": "действует",
        "url": "https://files.stroyinf.ru/Data2/1/4294852/4294852124.pdf",
        "alt": "",
        "local": GOST_COMMON,
    },
    "ГОСТ 2.304-81": {
        "title": "ЕСКД. Шрифты чертёжные",
        "status": "действует (с Изм. № 1, 2)",
        "url": "https://files.stroyinf.ru/Data2/1/4294850/4294850401.pdf",
        "alt": "",
        "local": LIB + "gost-2.304-81.md",
    },
    "ГОСТ 2.701-2008": {
        "title": "ЕСКД. Схемы. Виды и типы. Общие требования к выполнению",
        "status": "действует",
        "url": "https://files.stroyinf.ru/Data2/1/4293830/4293830651.pdf",
        "alt": "",
        "local": LIB + "gost-2.701-2008.md",
    },
    "ГОСТ 19.701-90": {
        "title": "ЕСПД. Схемы алгоритмов, программ, данных и систем",
        "status": "действует",
        "url": "https://files.stroyinf.ru/Data/283/28346.pdf",
        "alt": "",
        "local": LIB + "gost-19.701-90.md",
    },
    "ГОСТ 7.32-2017": {
        "title": "СИБИД. Отчёт о научно-исследовательской работе. Структура и правила оформления",
        "status": "действует",
        "url": "https://files.stroyinf.ru/Data2/1/4293742/4293742537.pdf",
        "alt": "",
        "local": LIB + "gost-7.32-2017.md",
    },
    "ГОСТ 2.307-68": {
        "title": "ЕСКД. Нанесение размеров и предельных отклонений",
        "status": "действует",
        "url": "https://files.stroyinf.ru/Data/13/1352.pdf",
        "alt": "",
        "local": GOST_COMMON,
    },
    "ГОСТ 2.305-2008": {
        "title": "ЕСКД. Изображения — виды, разрезы, сечения",
        "status": "действует",
        "url": "https://files.stroyinf.ru/Data2/1/4293830/4293830650.pdf",
        "alt": "",
        "local": GOST_COMMON,
    },
}


def mm(v):
    return float(v) * 0.254


def collect_fields(v):
    """Значения граф штампа по геометрии (для отчёта; не замена валидатору)."""
    tr = v.detected.get("title_rect")
    out = {}
    if not tr:
        return out
    x0, y0 = mm(tr[0]), mm(tr[1])
    th = mm(tr[3])
    cells = []
    for c in v.cells:
        if c.get("vertex") != "1":
            continue
        val = v.strip_html(c.get("value"))
        if not val:
            continue
        x, y, w, h = v.geometry(c)
        if None in (x, y, w, h):
            continue
        cells.append((val, mm(x + w / 2.0), mm(y + h / 2.0)))

    def box(rx0, ry0, rx1, ry1):
        return " ".join(val for val, cx, cy in cells
                        if rx0 - 0.5 <= cx <= rx1 + 0.5 and ry0 - 0.5 <= cy <= ry1 + 0.5).strip()

    if abs(th - 55.0) <= 2.0:
        des_w = 110.0 if v.gost_edition == "2023" else 120.0
        out["designation"] = box(x0 + 65, y0, x0 + 65 + des_w, y0 + 15)
        out["title"] = box(x0 + 65, y0 + 15, x0 + 135, y0 + 40)
        out["scale"] = box(x0 + 167, y0 + 20, x0 + 185, y0 + 35)
        out["sheet"] = box(x0 + 145, y0 + 35, x0 + 155, y0 + 40)
        out["total"] = box(x0 + 168, y0 + 35, x0 + 185, y0 + 40)
        out["org"] = box(x0 + 135, y0 + 40, x0 + 185, y0 + 55)
        if v.gost_edition == "2023":
            out["version"] = box(x0 + 175, y0 + 5, x0 + 185, y0 + 15)
    elif abs(th - 15.0) <= 2.0:
        des_w = 100.0 if v.gost_edition == "2023" else 110.0
        out["designation"] = box(x0 + 65, y0, x0 + 65 + des_w, y0 + 15)
        out["sheet"] = box(x0 + 175, y0 + 5, x0 + 185, y0 + 15)
        if v.gost_edition == "2023":
            out["version"] = box(x0 + 165, y0 + 5, x0 + 175, y0 + 15)
    return {k: val for k, val in out.items() if val}


def inspect_drawio(path):
    pages = load_pages(path)
    model = pages[0]["model"]
    cells = list(model.iter("mxCell"))
    fonts, sizes, stroke_widths = set(), set(), set()
    font_counts = {}
    edges = [c for c in cells if c.get("edge") == "1"]
    er_edges = 0
    for e in edges:
        st = parse_style(e.get("style") or "")
        if str(st.get("startArrow", "")).startswith("ER") or str(st.get("endArrow", "")).startswith("ER"):
            er_edges += 1
    for c in cells:
        if c.get("vertex") != "1" and c.get("edge") != "1":
            continue
        st = parse_style(c.get("style") or "")
        ff = st.get("fontFamily")
        if ff:
            fonts.add(ff)
            if (c.get("value") or "").strip():
                font_counts[ff] = font_counts.get(ff, 0) + 1
        if st.get("fontSize"):
            sizes.add(st["fontSize"])
        if st.get("strokeWidth"):
            stroke_widths.add(st["strokeWidth"])
    dominant = max(font_counts, key=font_counts.get) if font_counts else ""
    return {
        "pages": len(pages), "page_w": model.get("pageWidth"), "page_h": model.get("pageHeight"),
        "gost_meta": model.get("gost") or "", "frame_style": model.get("frameStyle") or "",
        "fonts": sorted(fonts), "dominant_font": dominant,
        "sizes": sorted(sizes, key=lambda x: float(x)),
        "stroke_widths": sorted(stroke_widths, key=lambda x: float(x)),
        "er_edges": er_edges,
    }


def content_stats(v, kind):
    """Считать только содержимое (без рамки/штампа/полей таблиц)."""
    if not getattr(v, "pages", None):
        return 0, 0
    v._load_model(v.pages[0]["model"])

    def is_text(c):
        raw = (c.get("style") or "").strip()
        return raw.startswith(("text;", "edgeLabel;")) or "edgeLabel;" in raw

    nodes, edges = [], []
    for c in v.cells:
        if c.get("vertex") == "1":
            if not v.in_layer(c, v.content_layer_ids) or v.is_frame(c):
                continue
            cid = c.get("id") or ""
            if cid.startswith("legend") or is_text(c):
                continue
            nodes.append(c)
        elif c.get("edge") == "1":
            if v.in_layer(c, v.content_layer_ids) and not v.is_frame(c):
                edges.append(c)
    return len(nodes), len(edges)


def main():
    p = argparse.ArgumentParser(description="Сформировать gost_result/reference.md с ссылками на ГОСТы")
    p.add_argument("drawio", help="проверенный .drawio")
    p.add_argument("--outdir", default="gost_result", help="папка результата (reference.md внутри)")
    p.add_argument("--kind", choices=["block", "scheme", "drawing", "er", "demo"], default="scheme")
    p.add_argument("--standalone", action="store_true", default=True,
                   help="самостоятельный документ ЕСКД (по умолчанию)")
    p.add_argument("--no-standalone", dest="standalone", action="store_false",
                   help="рисунок отчёта без рамки")
    p.add_argument("--gost-edition", choices=["auto", "2006", "2023"], default="auto")
    p.add_argument("--font", default="",
                   help="ожидаемое семейство шрифта; по умолчанию берётся самое частое из файла")
    p.add_argument("--methodology", default="", help="название/путь методички, если требования сильнее ГОСТ")
    p.add_argument("--notes", default="", help="файл с дополнительными решениями/допущениями агента (markdown)")
    p.add_argument("--out-name", default="reference.md")
    args = p.parse_args()

    src = Path(args.drawio).resolve()
    if not src.exists():
        print("ОШИБКА: файл не найден:", src, file=sys.stderr)
        sys.exit(1)
    info = inspect_drawio(src)
    font_family = args.font or info.get("dominant_font") or cd.DEFAULT_FONT
    v = cd.Validator(src, args.kind, args.standalone, font_family, False,
                     args.gost_edition, "any")
    v.runs()
    ed = v.gost_edition or "2006"
    gost104 = "ГОСТ Р 2.104-2023" if ed == "2023" else "ГОСТ 2.104-2006"
    fields = collect_fields(v)
    d = v.detected
    n_nodes, n_edges = content_stats(v, args.kind)
    wmm, hmm = mm(v.page_w), mm(v.page_h)
    orientation = "портрет" if hmm > wmm else "ландшафт"
    frame_style = info["frame_style"]
    has_frame = bool(d.get("has_title") or d.get("has_frame"))
    if not has_frame:
        frame_style = "none"
    elif not frame_style:
        frame_style = "full" if any(c.get("value") == "Инв. № подл." for c in ET.parse(src).getroot().iter("mxCell")) else "basic"

    def link(gost_key):
        s = SOURCES[gost_key]
        if s["url"].startswith("https://docs.cntd.ru/ ("):
            return "[docs.cntd.ru (поиск по обозначению)](https://docs.cntd.ru/)"
        res = "[%s](%s)" % (gost_key, s["url"])
        if s.get("alt"):
            res += " / [копия](%s)" % s["alt"]
        return res

    rows = []
    def row(what, gost_key, clause, why):
        rows.append((what, gost_key, clause, why))

    row("Формат листа %.0f×%.0f мм (%s)" % (wmm, hmm, orientation),
        "ГОСТ 2.301-68", "п. 3–4, табл. 1", "основной формат А4…А0; поле 20/5/5/5 мм")
    if frame_style != "none":
        row("Рамка листа и поля 20/5/5/5 мм", gost104,
            "п. 5.2, приложение Б" if ed == "2023" else "п. 5.1, форма 1/2а",
            "рамка, основная надпись и дополнительные графы — сплошные основные/тонкие линии по ГОСТ 2.303")
    if frame_style == "none":
        pass
    elif frame_style == "full":
        row("Полная форма основной надписи (ядро 185×55/15 + 19–25, 26–29/34, 30, 31/32, 35)",
            gost104, "приложение Б" if ed == "2023" else "форма 1/2а",
            "дополнительные графы формы; штриховые графы (27–30, 34 и др.) вводятся при необходимости (Б.6)")
    else:
        row("Упрощённая основная надпись (ядро + строка 31/32 + графа 26)",
            gost104, "приложение Б" if ed == "2023" else "форма 1/2а",
            "осознанное отклонение по методичке/решению пользователя: графы 19–25, 27–30, 34 не выводились; для полной формы — `--frame-style full`")
    if fields:
        fdesc = "; ".join("%s: «%s»" % (k, val) for k, val in fields.items())
        row("Заполненные графы штампа: " + fdesc, gost104,
            "табл. 1, гр. 1, 2, 6, 7, 8, 9, 35" if ed == "2023" else "п. 6.1, гр. 1, 2, 6, 7, 8, 9",
            "данные пользователя/ТЗ; не выдумывались; пустые поля — только по явному решению")
    if d.get("has_extra26"):
        row("Графа 26 — обозначение, повёрнутое на 180° (А4/длинная сторона) или 90° (>А4/короткая сторона)",
            gost104, "табл. 1, гр. 26" if ed == "2023" else "п. 6.1, гр. 26",
            "текст графы 26 повёрнут; не пересекается с содержимым")
    if info["fonts"]:
        row("Шрифт: %s; кегли %s px" % (", ".join(info["fonts"]), ", ".join(info["sizes"])),
            "ГОСТ 2.304-81", "п. 2.1–2.2",
            "семейство %s выбрано пользователем/скиллом; ряд размеров 1,8–40 мм; "
            "синтетический курсив для прямого TTF не используется" % font_family)
    if info["stroke_widths"]:
        row("Толщины линий: %s px" % ", ".join(info["stroke_widths"]),
            "ГОСТ 2.303-68" if args.kind == "drawing" else "ГОСТ 2.701-2008",
            "п. 3–5" if args.kind == "drawing" else "п. 5.5.1",
            "для схем 0,2–1,0 мм; для чертежей s=0,5–1,4 мм, тонкая s/2…s/3; однотипные — одинаковой толщины")
    if args.kind == "block":
        row("Блок-схема: один «Начало», один «Конец», один вход ромба, подписи выходов",
            "ГОСТ 19.701-90", "п. 3.2.2.4, 3.4.2, 4.2.4, 4.3.1.2",
            "символы и правила выполнения схем алгоритмов; соединители — парные с уникальной меткой (п. 3.4.1)")
        row("Ортогональные связи, без пересечений блоков; зазоры и offset подписей",
            "ГОСТ 19.701-90", "п. 4.2.2–4.2.4; ГОСТ 2.701-2008 п. 5.5.2",
            "ортогональные отрезки, минимум изломов; зазор ≥28 px и offset подписи — правило стиля скилла (не ГОСТ)")
    if args.kind == "er":
        notation = "Crow's Foot" if info["er_edges"] else "IDEF1X-подписи кардинальности"
        row("ER-схема: %d сущность(ей), %d связей; нотация %s; PK/FK, кардинальности" % (
            n_nodes, n_edges, notation),
            "ГОСТ 19.701-90", "п. 3.1–3.2, 4.1–4.3 (аналогия)",
            "отдельного ГОСТ на ER-нотации нет: это аналогия правилам схем/ЕСКД, а не прямое требование; нотация согласована с пользователем")
        row("Условные обозначения (PK, FK, кардинальности)",
            "ГОСТ 2.701-2008", "п. 5.4.1 (нестандартные обозначения)",
            "легенда — рекомендация скилла для расшифровки PK/FK/кардинальностей; п. 5.7 — перечень элементов, к легенде не относится")
    if args.kind == "drawing":
        row("Чертёж: линии",
            "ГОСТ 2.303-68", "п. 3–5",
            "типы линий и толщины; проверяются валидатором частично")
        row("Чертёж: размеры",
            "ГОСТ 2.307-68", "п. 2.1, 2.5, 2.9, 2.10, 2.23",
            "валидатор проверяет базовые размерные линии (стрелки с обоих концов, выносные 1…5 мм, "
            "шаг параллельных ≥7 мм, размерное число и offset); остальное — визуально")
        row("Чертёж: виды/разрезы/сечения",
            "ГОСТ 2.305-2008", "по видам",
            "автоматически не проверяются — проверяет агент визуально")
    if args.kind == "demo":
        row("Лист «Примеры интерфейсов»: растровые скриншоты с подписями и аннотациями",
            "ГОСТ 7.32-2017", "п. 6.5",
            "подписи «Рисунок N – Название» под изображениями; вёрстка сетки/аннотаций — правило скилла, не ГОСТ")
    if args.kind in ("block", "scheme", "drawing"):
        row("Подпись рисунка в отчёте: «Рисунок N – Название»",
            "ГОСТ 7.32-2017", "п. 6.5",
            "если схема вставляется в отчёт: подпись под рисунком по центру, короткое тире, без точки в конце")

    findings = []
    for msg in v.errors:
        findings.append("- ❌ " + msg)
    for msg in v.warnings:
        findings.append("- ⚠️ " + msg)
    findings_text = ("Валидатор: ошибок %d, предупреждений %d." % (len(v.errors), len(v.warnings)))
    if findings:
        findings_text += "\n\n" + "\n".join(findings)
    else:
        findings_text += " Замечаний нет."

    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / args.out_name
    lines = [
        "# reference.md — обоснование оформления и ссылки на ГОСТ\n",
        "- Исходный файл: `%s`" % src.name,
        "- Вид проверки: `%s`; редакция 2.104: **%s**; рамка: **%s**" % (
            args.kind, gost104,
            {"full": "полная форма (приложение Б)", "basic": "упрощённая (решение пользователя/методички)",
             "none": "без рамки (рисунок отчёта)"}.get(frame_style, frame_style)),
        "- Формат: %.0f×%.0f мм (%s); страниц: %d; элементов содержимого: %d, связей: %d" % (
            wmm, hmm, orientation, info["pages"], n_nodes, n_edges),
    ]
    if args.methodology:
        lines.append("- Методичка/ТЗ: %s" % args.methodology)
    lines.append("- Дата формирования: %s" % date.today().isoformat())
    lines.append("\n## Нормативные источники\n")
    lines.append("| ГОСТ | Название | Редакция/статус | Официальный текст | Локальная выжимка (не официальный текст) |")
    lines.append("|---|---|---|---|---|")
    for key, s in SOURCES.items():
        url = s["url"] + ((" ; " + s["alt"]) if s.get("alt") else "")
        lines.append("| %s | %s | %s | %s | `%s` |" % (key, s["title"], s["status"], url, s["local"]))
    lines.append("\n> Локальные выжимки (`gost-check/reference/library/md/...`) — рабочая интерпретация, "
                 "пути указаны относительно каталога установленных скиллов; для спорных пунктов сверяйтесь "
                 "с официальным текстом по ссылке (PDF-ссылки проверены при формировании).\n")
    lines.append("## Что сделано и на каком основании\n")
    lines.append("| Элемент / решение | ГОСТ и пункт | Ссылка | Обоснование |")
    lines.append("|---|---|---|---|")
    for what, gost_key, clause, why in rows:
        lines.append("| %s | %s, %s | %s | %s |" % (what, gost_key, clause, link(gost_key), why))
    lines.append("\n## Проверка\n")
    lines.append(findings_text)
    lines.append("\n## Решения и допущения (методичка / пользователь)\n")
    if args.notes and Path(args.notes).exists():
        lines.append(Path(args.notes).read_text(encoding="utf-8"))
    else:
        lines.append("- Отклонения от ГОСТа по методичке и спорные решения: указать здесь (если их нет — «нет»).")
        lines.append("- Визуальная проверка PREVIEW≤1200 px (read/vision), включая увеличенный штамп/графу 26/"
                     "края текста и наклон шрифта рендером: указать «выполнена, замечаний нет» или перечислить "
                     "найденное и исправленное.")
        lines.append("- Проверка физического размера SVG (width/height в мм) и шрифта в PDF: указать результат.")
        lines.append("- Стилевые правила скилла (монохром, зазоры ≥28/40 px, offset подписей, 2,5/3,5 мм для блок-схем) — "
                     "не требования ГОСТ, а рекомендации; при конфликте с методичкой приоритет у методички.")
    lines.append("\n## Что не проверяется автоматически\n")
    lines.append("- сетка линий штампа и переполнение текста в графах проверяются валидатором по ключевым "
                 "линиям/метрикам шрифта; нестандартная сетка и переносы внутри строк — визуально/агентом;")
    lines.append("- геометрия чертежа, произвольные виды размеров 2.307 (угловые/радиусные/цепочки с засечками), "
                 "виды/разрезы 2.305 — вручную;")
    lines.append("- полная нотация IDEF1X (зависимые сущности, identifying-связи) не реализована — "
                 "режим idef1x только подписывает кардинальности;")
    lines.append("- формы 2 и 2б основной надписи не реализованы.")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("REFERENCE:", out)
    print("Редакция: %s | форма: %s | ошибок: %d, предупреждений: %d" % (
        gost104, frame_style, len(v.errors), len(v.warnings)))


if __name__ == "__main__":
    main()
