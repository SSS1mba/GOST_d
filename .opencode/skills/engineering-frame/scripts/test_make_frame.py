#!/usr/bin/env python3
"""Самопроверка генератора рамок (запуск: python -B test_make_frame.py)."""
import sys
sys.dont_write_bytecode = True
import os
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "make_frame.py"
K = 100.0 / 25.4


def run_frame(args, tmp):
    out = Path(tmp) / "frame.drawio"
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    subprocess.run([sys.executable, "-B", str(SCRIPT)] + args + ["--output", str(out)],
                   check=True, capture_output=True, text=True, env=env)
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
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (230, 237, 185, 55))) for r in rs))
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (20, 5, 70, 14))) for r in rs))

            # нет дублирующейся вертикальной линии x=295
            v295 = 0
            for c in frame_children:
                if c.get("edge") != "1":
                    continue
                pts = {p.get("as"): float(p.get("x")) / K for p in c.iter("mxPoint")}
                if close(pts.get("sourcePoint", -1), pts.get("targetPoint", -2)) and close(pts.get("sourcePoint", -1), 295, 0.1):
                    v295 += 1
            self.assertEqual(v295, 1, "линия x=295 мм должна быть одна")

            # графа 26: две строки, повёрнутые на 180°
            rotated = [c for c in frame_children if "rotation=180" in (c.get("style") or "")]
            self.assertEqual(len(rotated), 2)
            self.assertEqual(sorted(c.get("value") for c in rotated),
                             ["91 01", "К.Р. 24КИ09026 - 01"])
            for c in rotated:
                self.assertIn("fontFamily=OpenGOST type B", c.get("style") or "")
                # текст сдвинут вниз с поправкой на draw.io (+1.45 мм)
                self.assertGreater(float(c.find("mxGeometry").get("y")) / K, 5.0)

    def test_form2a_and_a4_portrait(self):
        with tempfile.TemporaryDirectory() as tmp:
            root1 = run_frame(["--format", "A4", "--orientation", "portrait", "--form", "1",
                               "--designation", "К.Р. 24КИ09026 - 01 91 01",
                               "--title", "Логическая схема БД"], tmp)
            m1 = root1.find(".//mxGraphModel")
            self.assertTrue(close(float(m1.get("pageWidth")), 210 * K, 0.05))
            self.assertTrue(close(float(m1.get("pageHeight")), 297 * K, 0.05))
            vals1 = [c.get("value") for c in root1.iter("mxCell")]
            self.assertIn("1", vals1)  # номер листа по умолчанию для формы 1

            # форма 2а без --sheet: номер листа не должен подставляться
            root2 = run_frame(["--format", "A4", "--orientation", "portrait", "--form", "2a",
                               "--designation", ""], tmp)
            vals2 = [c.get("value") for c in root2.iter("mxCell")]
            self.assertNotIn("1", vals2)
            rect2 = []
            for c in root2.iter("mxCell"):
                if c.get("vertex") == "1" and not c.get("value") and "rounded=0" in (c.get("style") or ""):
                    g = c.find("mxGeometry")
                    if g is not None and g.get("width"):
                        rect2.append(tuple(float(g.get(k)) / K for k in ("x", "y", "width", "height")))
            self.assertTrue(any(all(close(a, b) for a, b in zip(r, (20, 277, 185, 15))) for r in rect2))

    def test_a2_landscape_and_no_font_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = run_frame(["--format", "A2", "--orientation", "landscape", "--form", "1",
                              "--designation", "К.Р. 123456 - 01 00 00",
                              "--title", "Тест", "--font-file", str(Path(tmp) / "missing.ttf")], tmp)
            m = root.find(".//mxGraphModel")
            self.assertTrue(close(float(m.get("pageWidth")), 594 * K, 0.05))
            self.assertTrue(close(float(m.get("pageHeight")), 420 * K, 0.05))


if __name__ == "__main__":
    unittest.main()
