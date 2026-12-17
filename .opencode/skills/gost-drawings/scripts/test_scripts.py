#!/usr/bin/env python3
"""Самопроверка make_block_scheme.py и check_drawio.py (python -B test_scripts.py)."""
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
SKILL = HERE.parent
GEN = HERE / "make_block_scheme.py"
CHK = HERE / "check_drawio.py"
EXAMPLE = SKILL / "assets" / "examples" / "example_flowchart.json"
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")


def run(cmd):
    # encoding="utf-8" обязателен: иначе на Windows (cp1251) чтение русского вывода
    # в потоке subprocess падает с UnicodeDecodeError и stdout остаётся None.
    return subprocess.run([sys.executable, "-B", "-X", "utf8"] + [str(c) for c in cmd],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV)


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.out = self.dir / "flow.drawio"
        r = run([GEN, "--spec", EXAMPLE, "--output", self.out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, path, *extra):
        return run([CHK, path] + list(extra))

    def mutate(self, fn, name="bad.drawio"):
        tree = ET.parse(self.out)
        fn(tree.getroot())
        p = self.dir / name
        tree.write(p, encoding="utf-8", xml_declaration=True)
        return p

    def test_generated_valid(self):
        r = self.check(self.out, "--kind", "block")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ошибок нет", r.stdout)
        root = ET.parse(self.out).getroot()
        vals = [c.get("value") for c in root.iter("mxCell")]
        self.assertIn("Начало", vals)
        self.assertEqual(vals.count("Конец"), 1)
        layers = [c.get("value") for c in root.iter("mxCell") if c.get("parent") == "0"]
        self.assertIn("Содержимое", layers)

    def test_frame_and_standalone(self):
        spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        spec.update({
            "format": "A3", "orientation": "landscape",
            "frame": {
                "form": "1", "designation": "К.Р. 000000 - 01 01 01",
                "title": "Пример блок-схемы", "razrab": "Иванов И.И.",
                "sheet": "1", "total_sheets": "1", "org": "КФ МГТУ",
                "litera": "У", "scale": "1:1",
            },
        })
        sp = self.dir / "framed.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / "framed.drawio"
        r = run([GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        r2 = self.check(out, "--kind", "block", "--standalone")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("формат: A3", r2.stdout)
        layers = [c.get("value") for c in ET.parse(out).getroot().iter("mxCell") if c.get("parent") == "0"]
        self.assertIn("Рамка", layers)
        self.assertIn("Содержимое", layers)
        # без рамки при --standalone должна быть ошибка
        r3 = self.check(self.out, "--kind", "block", "--standalone")
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("рамка", r3.stdout.lower())
        # форма 2а (последующий лист)
        spec["frame"].update({"form": "2a", "sheet": "2"})
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out2 = self.dir / "framed2a.drawio"
        r4 = run([GEN, "--spec", sp, "--output", out2])
        self.assertEqual(r4.returncode, 0, r4.stderr + r4.stdout)
        r5 = self.check(out2, "--kind", "block", "--standalone")
        self.assertEqual(r5.returncode, 0, r5.stdout + r5.stderr)

    def test_bad_decision_label(self):
        def f(root):
            for c in root.iter("mxCell"):
                if c.get("edge") == "1" and c.get("value") == "Нет":
                    c.attrib.pop("value", None)
        r = self.check(self.mutate(f))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("без подписи условия", r.stdout)

    def test_bad_color_and_font(self):
        def f(root):
            for c in root.iter("mxCell"):
                cid = c.get("id")
                if cid == "node-save":
                    c.set("style", c.get("style").replace("fillColor=#F2F2F2", "fillColor=#FF0000"))
                if cid == "node-input":
                    c.set("style", c.get("style").replace("fontFamily=OpenGOST type B", "fontFamily=Arial"))
        r = self.check(self.mutate(f))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("цветная", r.stdout)
        self.assertIn("Arial", r.stdout)

    def test_bad_rounded_process_and_second_end(self):
        def f(root):
            for c in root.iter("mxCell"):
                if c.get("id") == "node-save":
                    c.set("style", c.get("style").replace("rounded=0", "rounded=1;arcSize=15"))
                if c.get("id") == "node-end":
                    c2 = ET.fromstring(ET.tostring(c))
                    c2.set("id", "node-end2")
                    root.find(".//root").append(c2)
        r = self.check(self.mutate(f))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("скруглённые углы", r.stdout)
        self.assertIn("несколько блоков «Конец»", r.stdout)

    def test_bad_connector_and_unattached_edge(self):
        def f(root):
            n = 0
            for c in root.iter("mxCell"):
                if c.get("vertex") == "1" and c.get("value") == "1":
                    n += 1
                    if n == 1:
                        c.set("value", "2")
                if c.get("id") == "edge-1":
                    c.attrib.pop("source", None)
        r = self.check(self.mutate(f))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("не имеет пары", r.stdout)
        self.assertIn("не привязана", r.stdout)

    def test_geometry_and_sides(self):
        def f(root):
            cells = list(root.iter("mxCell"))
            for c in cells:
                cid = c.get("id")
                if cid == "edge-2":  # vertical input→check: добавляем диагональную точку
                    g = c.find("mxGeometry")
                    arr = ET.SubElement(g, "Array", {"as": "points"})
                    ET.SubElement(arr, "mxPoint", {"x": "333", "y": "222"})
                if cid == "edge-4":  # горизонтальная ветвь check→error: выход слева, вход справа
                    st = c.get("style").replace("exitX=1.0", "exitX=0.0").replace("entryX=0.0", "entryX=1.0")
                    c.set("style", st)
                if cid == "edge-1":
                    c.set("style", c.get("style").replace("endArrow=block", "endArrow=none"))
                if cid == "edge-5":
                    c.set("style", c.get("style").replace("orthogonal=1", "orthogonal=1;curved=1"))
            # второй вход в ромб check
            e = ET.Element("mxCell", {"id": "edge-extra", "parent": "content-layer", "edge": "1",
                                      "source": "node-start", "target": "node-check",
                                      "style": "orthogonal=1;endArrow=block;exitX=0.5;exitY=1.0;entryX=0.5;entryY=0.0;"})
            ET.SubElement(e, "mxGeometry", {"relative": "1", "as": "geometry"})
            root.find(".//root").append(e)
        r = self.check(self.mutate(f))
        self.assertNotEqual(r.returncode, 0)
        for frag in ("диагональный участок", "выходит", "входит", "нет стрелки",
                     "криволинейная", "вход должен быть один"):
            self.assertIn(frag, r.stdout)

    def test_slop_colors_font_and_stencil(self):
        def f(root):
            for c in root.iter("mxCell"):
                cid = c.get("id")
                if cid == "node-save":
                    c.set("value", "Сохранить 😀")
                    st = c.get("style")
                    st = st.replace("fillColor=#F2F2F2", "fillColor=red")
                    st = st.replace("strokeWidth=1.5", "strokeWidth=0.5")
                    st = st.replace("fontSize=23", "fontSize=14") + "shadow=1;gradientColor=#FFFFFF;"
                    c.set("style", st)
                if cid == "node-input":
                    c.set("style", c.get("style").replace("shape=parallelogram;",
                                                          "shape=mxgraph.basic.cloud;"))
        r = self.check(self.mutate(f), "--kind", "scheme")
        self.assertNotEqual(r.returncode, 0)
        for frag in ("цветная", "эмодзи", "shadow=1", "градиент", "слишком мелок",
                     "вне 0,2–1,0 мм", "стенсил"):
            self.assertIn(frag, r.stdout)

    def test_generator_bad_inputs(self):
        base = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        cases = [
            ("side", lambda s: s["edges"][0].update({"from_side": "top"}), "выход только справа"),
            ("diag", lambda s: s["edges"].__setitem__(0, {"from": "start", "to": "input",
                                                           "points": [[10, 10]]}), "не ортогонален"),
            ("wh", lambda s: s["nodes"][0].update({"w": "abc"}), "w/h должны быть числами"),
            ("lay", lambda s: s.update({"layout": "bad"}), "layout должен быть объектом"),
            ("fmt", lambda s: s.update({"format": "A5", "orientation": "landscape",
                                        "frame": {"form": "1", "designation": "X", "title": "Y",
                                                  "org": "Z"}}), "не поддерживается для рамки"),
        ]
        for name, fn, frag in cases:
            spec = json.loads(json.dumps(base))
            fn(spec)
            sp = self.dir / ("bad_%s.json" % name)
            sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            r = run([GEN, "--spec", sp, "--output", self.dir / ("bad_%s.drawio" % name)])
            self.assertNotEqual(r.returncode, 0, name + ": " + r.stdout)
            self.assertIn(frag, r.stderr, name + ": " + r.stderr)

    def test_label_needs_offset(self):
        def f(root):
            for c in root.iter("mxCell"):
                if c.get("id") == "edge-3" and (c.get("value") or "").strip():
                    g = c.find("mxGeometry")
                    for pt in list(g.findall("mxPoint")):
                        if pt.get("as") == "offset":
                            g.remove(pt)
        r = self.check(self.mutate(f))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("без смещения", r.stdout)

    def test_short_link_gap(self):
        def f(root):
            cells = {c.get("id"): c for c in root.iter("mxCell")}
            gs = cells["node-start"].find("mxGeometry")
            gi = cells["node-input"].find("mxGeometry")
            gi.set("y", str(float(gs.get("y")) + float(gs.get("height")) + 6))
        r = self.check(self.mutate(f))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("слишком близко", r.stdout)

    def test_frame_graph26_not_overlapped_and_empty_fields_warn(self):
        # 9 широких блоков по вертикали: схема почти на всю высоту A3 и пересекает графу 26,
        # должна съехать ниже неё
        nodes = [{"id": "start", "type": "terminator", "text": "Начало", "row": 0, "w": 1200, "h": 40}]
        for i in range(1, 8):
            nodes.append({"id": "p%d" % i, "type": "process", "text": "Шаг %d" % i,
                          "row": i, "w": 1200, "h": 40})
        nodes.append({"id": "end", "type": "terminator", "text": "Конец", "row": 8, "w": 1200, "h": 40})
        edges = [{"from": nodes[i]["id"], "to": nodes[i + 1]["id"]} for i in range(len(nodes) - 1)]
        spec = {
            "name": "Высокая схема", "format": "A3", "orientation": "landscape",
            "layout": {"row_pitch": 96, "col_pitch": 300},
            "frame": {"form": "1", "designation": "", "title": "Высокая схема",
                      "sheet": "1", "total_sheets": "1", "org": "КФ МГТУ"},
            "nodes": nodes, "edges": edges,
        }
        sp = self.dir / "tall.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / "tall.drawio"
        r = run([GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("ВНИМАНИЕ", r.stdout)  # пустое designation
        root = ET.parse(out).getroot()
        geoms = [c.find("mxGeometry") for c in root.iter("mxCell")
                 if c.get("vertex") == "1" and c.get("parent") == "content-layer"]
        K = 100.0 / 25.4
        minx = min(float(g.get("x")) for g in geoms)
        miny = min(float(g.get("y")) for g in geoms)
        maxx = max(float(g.get("x")) + float(g.get("width")) for g in geoms)
        maxy = max(float(g.get("y")) + float(g.get("height")) for g in geoms)
        # графа 26: x 20..90 мм, y 5..19 мм (+ запас 2 мм) — схема сдвинута ниже неё
        self.assertGreaterEqual(miny, 21 * K - 0.1, "схема пересекает графу 26")
        r2 = self.check(out, "--kind", "block", "--standalone")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)


if __name__ == "__main__":
    unittest.main()
