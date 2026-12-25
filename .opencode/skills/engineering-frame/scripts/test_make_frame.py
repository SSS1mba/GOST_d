#!/usr/bin/env python3
"""Самопроверка генератора рамок (запуск: python -B test_make_frame.py)."""
import sys
sys.dont_write_bytecode = True
import json
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "make_frame.py"
K = 100.0 / 25.4


def run_cmd(args, tmp):
    out = Path(tmp) / "frame.drawio"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-B", str(SCRIPT)] + args + ["--output", str(out)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


def run_frame(args, tmp):
    r = run_cmd(args, tmp)
    if r.returncode != 0:
        raise AssertionError(r.stderr + r.stdout)
    out = Path(tmp) / "frame.drawio"
    return ET.parse(out).getroot()


def close(a, b, tol=0.05):
    return abs(a - b) <= tol


class FrameTests(unittest.TestCase):
    def test_a3_form1_geometry_and_layers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = run_frame([
                "--format", "A3", "--orientation", "landscape", "--form", "1",
                "--designation", "К.Р. 24КИ09026 - 01 91 01",
                "--title", "Логическая схема БД",
                "--razrab", "Голубев М.С", "--prov", "Кириллов В.Ю.",
                "--utv", "Кириллов В.Ю.", "--litera", "У", "--scale", "1:1",
                "--sheet", "1", "--total-sheets", "2",
                "--org", "КФ МГТУ", "--org", "ИУК5-51Б",
            ], tmp)
            model = root.find(".//mxGraphModel")
            self.assertTrue(close(float(model.get("pageWidth")), 420 * K, 0.05))
            self.assertTrue(close(float(model.get("pageHeight")), 297 * K, 0.05))
            cells = {c.get("id"): c for c in root.iter("mxCell")}
            self.assertEqual(cells["frame-layer"].get("value"), "Рамка")
            self.assertEqual(cells["content-layer"].get("value"), "Содержимое")
            content_children = [c for c in root.iter("mxCell") if c.get("parent") == "content-layer"]
            self.assertEqual(content_children, [], "слой «Содержимое» должен быть пустым")
            frame_children = [c for c in root.iter("mxCell") if c.get("parent") == "frame-layer"]
            self.assertTrue(len(frame_children) > 30)

            def rects():
                out = []
                for c in frame_children:
                    if c.get("vertex") != "1" or c.get("value"):
                        continue
                    g = c.find("mxGeometry")
                    st = c.get("style") or ""
                    if st.startswith("rounded=0") and g is not None and g.get("width"):
                        out.append((float(g.get("x")) / K, float(g.get("y")) / K,
                                    float(g.get("width")) / K, float(g.get("height")) / K))
                return out

            rs = rects()
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (20, 5, 395, 287))) for r in rs))
            # форма 1: основная надпись 185×55 над строкой 31/32 (297-10-55=232)
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (230, 232, 185, 55))) for r in rs))
            # графа 26 — ячейка 70×7 (сверху слева) в полосе 26-29/34
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (20, 5, 70, 7))) for r in rs))
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (90, 5, 14, 14))) for r in rs))
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (104, 5, 53, 7))) for r in rs))
            # левые дополнительные графы 19-23 (145 мм от низа) и 24-25 (120 мм под полосой 26-29)
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (20, 19, 12, 60))) for r in rs))
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (20, 232, 12, 35))) for r in rs))
            # строки 30 (пунктир) и 31/32
            vals_all = [c.get("value") for c in frame_children]
            self.assertIn("Копировал", vals_all)
            self.assertIn("Формат A3", vals_all)
            for v in ("Инв. № подл.", "Подп. и дата", "Взам. инв. №", "Инв. № дубл.",
                      "Перв. примен.", "Справ. №", "Вер."):
                self.assertIn(v, vals_all)

            # нет дублирующейся вертикальной линии x=295
            v295 = 0
            for c in frame_children:
                if c.get("edge") != "1":
                    continue
                pts = {p.get("as"): float(p.get("x")) / K for p in c.iter("mxPoint")}
                if close(pts.get("sourcePoint", -1), pts.get("targetPoint", -2)) and close(pts.get("sourcePoint", -1), 295, 0.1):
                    v295 += 1
            self.assertEqual(v295, 1, "линия x=295 мм должна быть одна")

            # графа 26: обозначение одной многострочной ячейкой, повернутой на 180°
            # (строки не наезжают друг на друга и не выходят за ячейку 70×7)
            rotated = [c for c in frame_children if "rotation=180" in (c.get("style") or "")]
            self.assertEqual(len(rotated), 1)
            val = rotated[0].get("value")
            self.assertIn("К.Р. 24КИ09026", val)
            self.assertIn("91 01", val)
            self.assertIn("fontFamily=OpenGOST type B", rotated[0].get("style") or "")
            g = rotated[0].find("mxGeometry")
            self.assertAlmostEqual(float(g.get("width")) / K, 66.0, delta=0.2)
            # кегль из ряда ГОСТ 2.304-81
            import re
            fs = float(re.search(r"fontSize=([0-9.]+)", rotated[0].get("style")).group(1))
            cap_ratio = 0.588  # OpenGOSTtypeB-Regular.ttf: capHeight/em
            self.assertTrue(any(abs(fs - h / (cap_ratio * 0.254)) <= 0.8
                                for h in (1.8, 2.5, 3.5, 5.0, 7.0)))

    def test_form2a_and_a4_portrait(self):
        with tempfile.TemporaryDirectory() as tmp:
            root1 = run_frame(["--format", "A4", "--orientation", "portrait", "--form", "1",
                               "--designation", "К.Р. 24КИ09026 - 01 91 01",
                               "--title", "Логическая схема БД", "--org", "КФ МГТУ",
                               "--razrab", "Иванов И.И."], tmp)
            m1 = root1.find(".//mxGraphModel")
            self.assertTrue(close(float(m1.get("pageWidth")), 210 * K, 0.05))
            self.assertTrue(close(float(m1.get("pageHeight")), 297 * K, 0.05))
            vals1 = [c.get("value") for c in root1.iter("mxCell")]
            # По умолчанию ГОСТ Р 2.104-2023: для однолистового «Листов» обязательно, «Лист 1 / Листов 1» — норма
            self.assertGreaterEqual(vals1.count("1"), 2)
            self.assertIn("1:1", vals1)
            # ГОСТ 2.104-2006: на однолистовом графы «Лист»/«Листов» не заполняются
            root1b = run_frame(["--format", "A4", "--orientation", "portrait", "--form", "1",
                                "--gost", "ГОСТ 2.104-2006",
                                "--designation", "К.Р. 24КИ09026 - 01 91 01",
                                "--title", "Логическая схема БД", "--org", "КФ МГТУ",
                                "--razrab", "Иванов И.И."], tmp)
            vals1b = [c.get("value") for c in root1b.iter("mxCell")]
            self.assertNotIn("1", vals1b)
            self.assertIn("1:1", vals1b)
            m1b = root1b.find(".//mxGraphModel")
            self.assertIn("2006", m1b.get("gost") or "")

            # форма 2а без --sheet: ошибка (номер последующего листа обязателен)
            r_bad = run_cmd(["--format", "A4", "--orientation", "portrait", "--form", "2a",
                             "--designation", "К.Р. 24КИ09026 - 01 91 01"], tmp)
            self.assertNotEqual(r_bad.returncode, 0)
            self.assertIn("2а", r_bad.stderr)
            root2 = run_frame(["--format", "A4", "--orientation", "portrait", "--form", "2a",
                               "--sheet", "2", "--designation",
                               "К.Р. 24КИ09026 - 01 91 01"], tmp)
            vals2 = [c.get("value") for c in root2.iter("mxCell")]
            self.assertIn("2", vals2)
            rect2 = []
            for c in root2.iter("mxCell"):
                if c.get("vertex") == "1" and not c.get("value") and "rounded=0" in (c.get("style") or ""):
                    g = c.find("mxGeometry")
                    if g is not None and g.get("width"):
                        rect2.append(tuple(float(g.get(k)) / K for k in ("x", "y", "width", "height")))
            # форма 2а: 185×15 над строкой 31/32 (297-10-15=272)
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (20, 272, 185, 15))) for r in rect2))
            vals2_all = [c.get("value") for c in root2.iter("mxCell")]
            self.assertIn("Копировал", vals2_all)
            self.assertIn("Формат A4", vals2_all)
            self.assertIn("Вер.", vals2_all)   # 2023: графа 35

    def test_a2_landscape_and_no_font_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = run_frame(["--format", "A2", "--orientation", "landscape", "--form", "1",
                              "--designation", "К.Р. 123456 - 01 00 00",
                              "--title", "Тест", "--org", "КФ МГТУ", "--razrab", "Иванов И.И.",
                              "--font-file", str(Path(tmp) / "missing.ttf")], tmp)
            m = root.find(".//mxGraphModel")
            self.assertTrue(close(float(m.get("pageWidth")), 594 * K, 0.05))
            self.assertTrue(close(float(m.get("pageHeight")), 420 * K, 0.05))
            vals = [c.get("value") for c in root.iter("mxCell")]
            # по умолчанию ГОСТ Р 2.104-2023 — «Лист 1 / Листов 1»
            self.assertGreaterEqual(vals.count("1"), 2)
            self.assertIn("1:1", vals)

    def test_multi_sheet_form1_numbering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = run_frame(["--format", "A3", "--orientation", "landscape", "--form", "1",
                              "--designation", "К.Р. 000001 - 01 01 01", "--title", "Схема",
                              "--org", "КФ МГТУ", "--razrab", "Иванов И.И.",
                              "--sheet", "1", "--total-sheets", "3"], tmp)
            vals = [c.get("value") for c in root.iter("mxCell")]
            self.assertIn("1", vals)
            self.assertIn("3", vals)
            # в ГОСТ 2.104-2006 явное 1/1 — отклонение по методичке (предупреждение), но допускается
            root2 = run_frame(["--format", "A3", "--orientation", "landscape", "--form", "1",
                               "--gost", "ГОСТ 2.104-2006",
                               "--designation", "К.Р. 000001 - 01 01 01", "--title", "Схема",
                               "--org", "КФ МГТУ", "--razrab", "Иванов И.И.",
                               "--sheet", "1", "--total-sheets", "1"], tmp)
            vals2 = [c.get("value") for c in root2.iter("mxCell")]
            self.assertIn("1", vals2)

    def test_frame_fields_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = ["--form", "1", "--designation", "X", "--title", "Y",
                    "--org", "Z", "--razrab", "Иванов И.И."]
            r = run_cmd(base + ["--sheet", "2", "--total-sheets", "1"], tmp)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("не может быть больше", r.stderr)
            r2 = run_cmd(base + ["--scale", ""], tmp)
            self.assertNotEqual(r2.returncode, 0)
            self.assertIn("scale", r2.stderr)
            r3 = run_cmd(base + ["--scale", "1/1"], tmp)
            self.assertNotEqual(r3.returncode, 0)
            # без ФИО/организации скрипт требует данные у пользователя
            r4 = run_cmd(["--form", "1", "--designation", "X", "--title", "Y"], tmp)
            self.assertNotEqual(r4.returncode, 0)
            self.assertIn("спросите данные у пользователя", r4.stderr)
            # осознанно пустые поля — только с --allow-empty-fields
            r5 = run_cmd(["--form", "1", "--designation", "X", "--title", "Y",
                          "--allow-empty-fields"], tmp)
            self.assertEqual(r5.returncode, 0, r5.stderr + r5.stdout)

    def test_editions_full_form_and_portrait_graph26(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 2023: графа 35 «Вер.» есть; 2006 — нет
            r23 = run_frame(["--format", "A3", "--orientation", "landscape", "--form", "1",
                             "--gost", "ГОСТ Р 2.104-2023", "--designation", "К.Р. 1 - 01",
                             "--title", "Схема", "--org", "КФ МГТУ", "--razrab", "Иванов И.И.",
                             "--version", "2"], tmp)
            v23 = [c.get("value") for c in r23.iter("mxCell")]
            self.assertIn("Вер.", v23)
            self.assertIn("2", v23)
            self.assertIn("Формат A3", v23)
            self.assertIn("Копировал", v23)
            for lbl in ("Инв. № подл.", "Подп. и дата", "Взам. инв. №", "Инв. № дубл.",
                        "Перв. примен.", "Справ. №"):
                self.assertIn(lbl, v23)
            r06 = run_frame(["--format", "A3", "--orientation", "landscape", "--form", "1",
                             "--gost", "ГОСТ 2.104-2006", "--designation", "К.Р. 1 - 01",
                             "--title", "Схема", "--org", "КФ МГТУ", "--razrab", "Иванов И.И."], tmp)
            v06 = [c.get("value") for c in r06.iter("mxCell")]
            self.assertNotIn("Вер.", v06)
            self.assertIn("Копировал", v06)
            # портрет A3: полоса 26-29/34 вертикально справа сверху, текст графы 26 повёрнут на 90°
            rp = run_frame(["--format", "A3", "--orientation", "portrait", "--form", "1",
                            "--gost", "ГОСТ Р 2.104-2023", "--designation", "К.Р. 1 - 01",
                            "--title", "Схема", "--org", "КФ МГТУ", "--razrab", "Иванов И.И."], tmp)
            frame = [c for c in rp.iter("mxCell") if c.get("parent") == "frame-layer"]
            rot90 = [c for c in frame if "rotation=90" in (c.get("style") or "")]
            self.assertGreaterEqual(len(rot90), 1)
            # ячейка 26 (7×70) у правого верхнего угла: x = 297-5-12..-5, y=5..75
            g = rot90[0].find("mxGeometry")
            cx = (float(g.get("x")) + float(g.get("width")) / 2) / K
            cy = (float(g.get("y")) + float(g.get("height")) / 2) / K
            self.assertAlmostEqual(cx, 297 - 5 - 3.5, delta=0.5)
            self.assertAlmostEqual(cy, 5 + 35.0, delta=0.5)
            # форма 2а 2023: обозначение 100 + «Вер.» 10 + «Лист» 10
            r2 = run_frame(["--format", "A3", "--orientation", "landscape", "--form", "2a",
                            "--gost", "ГОСТ Р 2.104-2023", "--sheet", "2",
                            "--designation", "К.Р. 1 - 01"], tmp)
            self.assertIn("Вер.", [c.get("value") for c in r2.iter("mxCell")])
            r26 = run_frame(["--format", "A3", "--orientation", "landscape", "--form", "2a",
                             "--gost", "ГОСТ 2.104-2006", "--sheet", "2",
                             "--designation", "К.Р. 1 - 01"], tmp)
            self.assertNotIn("Вер.", [c.get("value") for c in r26.iter("mxCell")])

    def test_manifest_batch_numbering(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "set.json"
            manifest.write_text(json.dumps({
                "defaults": {
                    "format": "A3", "orientation": "landscape",
                    "designation": "К.Р. 24КИ09026 - 01 91 01",
                    "scale": "1:1", "org": ["КФ МГТУ"], "razrab": "Иванов И.И.",
                },
                "sheets": [
                    {"title": "Схема 1", "filename": "sheet-01.drawio"},
                    {"title": "Схема 2", "filename": "sheet-02.drawio"},
                    {"title": "Схема 3", "filename": "sheet-03.drawio"},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            outdir = Path(tmp) / "out"
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, "-B", str(SCRIPT), "--manifest", str(manifest),
                                "--outdir", str(outdir)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            files = sorted(outdir.glob("sheet-*.drawio"))
            self.assertEqual(len(files), 3)
            for i, f in enumerate(files, start=1):
                root = ET.parse(f).getroot()
                vals = [c.get("value") for c in root.iter("mxCell")]
                self.assertIn(str(i), vals)
                # форма 1 только у первого листа, 2а у остальных
                frame_rects = []
                for c in root.iter("mxCell"):
                    if c.get("parent") == "frame-layer" and c.get("vertex") == "1" and not c.get("value"):
                        g = c.find("mxGeometry")
                        if g is not None and g.get("width"):
                            frame_rects.append((float(g.get("width")) / K, float(g.get("height")) / K))
                if i == 1:
                    self.assertTrue(any(close(w, 185, 0.2) and close(h, 55, 0.2) for w, h in frame_rects))
                    self.assertGreaterEqual(vals.count("3"), 1, "Листов=3 на первом листе")
                else:
                    self.assertTrue(any(close(w, 185, 0.2) and close(h, 15, 0.2) for w, h in frame_rects))


if __name__ == "__main__":
    unittest.main()
