#!/usr/bin/env python3
"""Тесты экспорта и общего разбора Draw.io (сжатые/многолистовые, --preview-only, dpi/scale)."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
GEN = HERE / "make_block_scheme.py"
EXPORT = HERE / "export_drawio.py"
EXAMPLE = SKILL / "assets" / "examples" / "example_flowchart.json"
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import drawio_common  # noqa: E402
import export_drawio  # noqa: E402


def run(cmd):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, "-B", "-X", "utf8"] + [str(c) for c in cmd],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.out = self.dir / "flow.drawio"
        r = run([GEN, "--spec", EXAMPLE, "--output", self.out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def tearDown(self):
        self.tmp.cleanup()

    def test_common_compressed_and_multipage(self):
        root = ET.parse(self.out).getroot()
        model = root.find(".//mxGraphModel")
        xml = ET.tostring(model, encoding="unicode")
        comp = zlib.compressobj(9, zlib.DEFLATED, -15)
        data = comp.compress(urllib.parse.quote(xml).encode("utf-8")) + comp.flush()
        b64 = base64.b64encode(data).decode("ascii")
        p = self.dir / "c.drawio"
        p.write_text('<mxfile><diagram id="d" name="Стр1">%s</diagram></mxfile>' % b64,
                     encoding="utf-8")
        pages = drawio_common.load_pages(p)
        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0]["name"], "Стр1")
        self.assertGreater(drawio_common.page_size(pages[0]["model"])[0], 0)
        # многолистовой
        mx = ET.Element("mxfile")
        for i, name in enumerate(("A", "B"), start=1):
            d = ET.SubElement(mx, "diagram", {"id": str(i), "name": name})
            d.append(ET.fromstring(ET.tostring(model)))
        p2 = self.dir / "m.drawio"
        ET.ElementTree(mx).write(p2, encoding="utf-8", xml_declaration=True)
        self.assertEqual([x["name"] for x in drawio_common.load_pages(p2)], ["A", "B"])
        self.assertEqual(drawio_common.safe_filename_part("лист 1/2"), "лист_1_2")

    def test_effective_scale_from_dpi(self):
        self.assertEqual(export_drawio.effective_scale(SimpleNamespace(scale=None, dpi=300)), 3.0)
        self.assertEqual(export_drawio.effective_scale(SimpleNamespace(scale=None, dpi=600)), 6.0)
        self.assertEqual(export_drawio.effective_scale(SimpleNamespace(scale=2.0, dpi=600)), 2.0)

    def test_svg_physical_size_mm(self):
        self.assertEqual(export_drawio.svg_physical_size(420 * 100 / 25.4, 297 * 100 / 25.4),
                         ("420.00mm", "297.00mm"))
        self.assertEqual(export_drawio.svg_physical_size(210 * 100 / 25.4, 297 * 100 / 25.4),
                         ("210.00mm", "297.00mm"))

    def test_font_helpers(self):
        self.assertEqual(export_drawio.expected_font_files(self.out),
                         ["OpenGOSTtypeB-Regular.ttf"])
        self.assertIn("госттипа", export_drawio._font_tokens(["ГОСТ тип А"]))
        mojibake = "ГОСТ тип А".encode("utf-8").decode("latin-1")
        self.assertIn("госттипа", export_drawio._pdf_font_text(
            [(6, "n/a", "TrueType", "AAAAAA+" + mojibake, "F6")]))
        self.assertIn("opengosttypeb", export_drawio._pdf_font_text(
            [(6, "n/a", "TrueType", "AAAAAA+OpenGOSTtypeB", "F6")]))

    @unittest.skipUnless(export_drawio.find_drawio(""), "draw.io CLI не установлен")
    def test_preview_only_does_not_create_full_export(self):
        outdir = self.dir / "out"
        r = run([EXPORT, self.out, "--outdir", outdir, "--preview-only", "--no-font",
                 "--allow-missing-font"])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue((outdir / "PREVIEW" / "flow.png").exists())
        self.assertFalse((outdir / "PNG").exists())
        self.assertFalse((outdir / "SVG").exists())
        self.assertIn("PREVIEW:", r.stdout)


if __name__ == "__main__":
    unittest.main()
