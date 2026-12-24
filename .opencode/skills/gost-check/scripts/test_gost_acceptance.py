#!/usr/bin/env python3
"""Тесты gost_acceptance.py: подписи с коротким тире «–» по ГОСТ 7.32-2017.

Запуск: python -B test_gost_acceptance.py
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def load_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("gost_acceptance", HERE / "gost_acceptance.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GA = load_module()


class AcceptanceCaptionTests(unittest.TestCase):
    def test_regex_requires_en_dash(self):
        self.assertTrue(GA.FIGURE_RE.match("Рисунок 8 – Меню"))
        self.assertTrue(GA.TABLE_RE.match("Таблица 1 – Название"))
        self.assertTrue(GA.CAPTION_STRICT.match("Рисунок 1.2 – Схема"))
        self.assertFalse(GA.FIGURE_RE.match("Рисунок 8 — Меню"))
        self.assertFalse(GA.TABLE_RE.match("Таблица 1 — Название"))

    def test_docx_captions_with_en_dash_pass(self):
        try:
            from docx import Document
        except Exception:
            self.skipTest("python-docx не установлен")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cap.docx"
            doc = Document()
            doc.add_paragraph("Рисунок 8 – Меню")
            doc.add_paragraph("Таблица 1 – Название")
            doc.save(str(p))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                GA.main([str(p), "--json"])
            data = json.loads(buf.getvalue())
            names = [v["name"] for v in data["violations"]]
            self.assertFalse(any("подписи рисунков вида" in n for n in names), names)
            self.assertFalse(any("над каждой таблицей" in n for n in names), names)
            # с длинным тире подпись должна валиться
            p2 = Path(tmp) / "bad.docx"
            doc2 = Document()
            doc2.add_paragraph("Рисунок 8 — Меню")
            doc2.save(str(p2))
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                GA.main([str(p2), "--json"])
            data2 = json.loads(buf2.getvalue())
            names2 = [v["name"] for v in data2["violations"]]
            self.assertTrue(any("подписи рисунков вида" in n for n in names2), names2)


if __name__ == "__main__":
    unittest.main()
