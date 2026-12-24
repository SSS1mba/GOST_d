#!/usr/bin/env python3
"""Самопроверка make_block_scheme.py и check_drawio.py (python -B test_scripts.py)."""
import sys
sys.dont_write_bytecode = True
import base64
import json
import os
import subprocess
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
GEN = HERE / "make_block_scheme.py"
ER_GEN = HERE / "make_er_scheme.py"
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
        spec["frame"].update({"form": "2a", "sheet": "2", "total_sheets": "2"})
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
                    c.set("style", c.get("style").replace("fontFamily=GOST Type BU", "fontFamily=Arial"))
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
                    st = st.replace("fontSize=20", "fontSize=8") + "shadow=1;gradientColor=#FFFFFF;"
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
            "layout": {"row_pitch": 88, "col_pitch": 300},
            "frame": {"form": "1", "designation": "К.Р. 000000 - 01 01 01",
                      "title": "Высокая схема", "scale": "1:1",
                      "sheet": "1", "total_sheets": "1", "org": "КФ МГТУ",
                      "razrab": "Иванов И.И."},
            "nodes": nodes, "edges": edges,
        }
        sp = self.dir / "tall.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / "tall.drawio"
        r = run([GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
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

    def test_frame_validator_requires_title_block_fields(self):
        spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        spec.update({
            "format": "A3", "orientation": "landscape",
            "frame": {"form": "1", "designation": "К.Р. 000000 - 01 01 01", "title": "Схема",
                      "scale": "", "sheet": "1", "total_sheets": "1", "org": "КФ МГТУ",
                      "razrab": "Иванов И.И."},
        })
        sp = self.dir / "nofields.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / "nofields.drawio"
        r = run([GEN, "--spec", sp, "--output", out])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("масштаб", (r.stderr + r.stdout).lower())

    def _write_er(self, spec, name="er.json"):
        sp = self.dir / name
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / (name + ".drawio")
        r = run([ER_GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return out

    def test_er_crowfoot_and_notation_mixing(self):
        spec = {
            "name": "ER test", "notation": "crowfoot", "layout": {"columns": 2},
            "entities": [
                {"name": "users", "fields": [
                    {"name": "id", "type": "bigint", "pk": True, "nullable": False},
                    {"name": "email", "type": "varchar(255)", "nullable": False}]},
                {"name": "orders", "fields": [
                    {"name": "id", "type": "bigint", "pk": True},
                    {"name": "user_id", "type": "bigint", "nullable": False,
                     "references": {"entity": "users", "field": "id"}}]},
            ],
            "relations": [{"from": "users", "to": "orders", "from_card": "1", "to_card": "1..N"}],
            "legend": {"items": ["PK — первичный ключ", "FK — внешний ключ"]},
        }
        out = self._write_er(spec)
        r = self.check(out, "--kind", "er")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ошибок нет", r.stdout)
        root = ET.parse(out).getroot()
        edges = [c for c in root.iter("mxCell") if c.get("edge") == "1"]
        self.assertEqual(len(edges), 1)
        st = edges[0].get("style") or ""
        self.assertIn("startArrow=ERmandOne", st)
        self.assertIn("endArrow=ERoneToMany", st)

        # смешение нотаций: одна связь с ER-стрелкой, другая с текстовой подписью
        spec2 = json.loads(json.dumps(spec))
        spec2["entities"].append({"name": "logs", "fields": [{"name": "id", "pk": True}]})
        spec2["relations"].append({"from": "orders", "to": "logs", "from_card": "1", "to_card": "0..N"})
        out2 = self._write_er(spec2, "er_mix.json")
        r2 = self.check(out2, "--kind", "er")
        self.assertEqual(r2.returncode, 0, r2.stdout)
        tree = ET.parse(out2)
        edged = [c for c in tree.getroot().iter("mxCell") if c.get("edge") == "1"][-1]
        edged.set("style", edged.get("style").replace("endArrow=ERzeroToMany", "endArrow=block"))
        edged.set("value", "1:0..N")
        bad = self.dir / "er_mix_bad.drawio"
        tree.write(bad, encoding="utf-8", xml_declaration=True)
        r3 = self.check(bad, "--kind", "er")
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("смешение", r3.stdout.lower())

    def test_er_idef1x_and_fk_validation(self):
        spec = {
            "notation": "idef1x",
            "entities": [
                {"name": "a", "fields": [{"name": "id", "pk": True}]},
                {"name": "b", "fields": [{"name": "id", "pk": True},
                                          {"name": "a_id", "references": {"entity": "a", "field": "id"}}]},
            ],
            "relations": [{"from": "a", "to": "b", "from_card": "1", "to_card": "0..N"}],
        }
        out = self._write_er(spec, "er_idef.json")
        r = self.check(out, "--kind", "er")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        root = ET.parse(out).getroot()
        edge = [c for c in root.iter("mxCell") if c.get("edge") == "1"][0]
        self.assertEqual(edge.get("value"), "1:0..N")

        badspec = json.loads(json.dumps(spec))
        badspec["entities"][1]["fields"][1]["references"] = {"entity": "a", "field": "nope"}
        sp = self.dir / "er_bad.json"
        sp.write_text(json.dumps(badspec, ensure_ascii=False), encoding="utf-8")
        r2 = run([ER_GEN, "--spec", sp, "--output", self.dir / "er_bad.drawio"])
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("неизвестное поле", r2.stderr)

    def test_auto_layout_and_legend(self):
        spec = {
            "name": "Auto", "legend": {"title": "Условные обозначения", "items": ["— пояснение"]},
            "nodes": [
                {"id": "start", "type": "terminator", "text": "Начало", "col": 0, "row": 0},
                {"id": "p1", "type": "process", "text": "Очень длинный текст операции, который должен переноситься на несколько строк автоматически", "col": 0, "row": 1},
                {"id": "end", "type": "terminator", "text": "Конец", "col": 0, "row": 2},
            ],
            "edges": [{"from": "start", "to": "p1"}, {"from": "p1", "to": "end"}],
        }
        # генератор блок-схем, не ER:
        sp = self.dir / "auto_block.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        outp = self.dir / "auto_block.drawio"
        r = run([GEN, "--spec", sp, "--output", outp])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        r2 = self.check(outp, "--kind", "block")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        root = ET.parse(outp).getroot()
        ids = [c.get("id") for c in root.iter("mxCell")]
        self.assertIn("legend", ids)


    # --- контрактные тесты P0 (сжатые/многолистовые, слои, вложенность, ER, связи) ---
    def _framed_example(self, frame_extra=None, name="framed.json"):
        spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        spec.update({"format": "A3", "orientation": "landscape"})
        frame = {"form": "1", "designation": "К.Р. 000000 - 01 01 01",
                 "title": "Пример схемы", "org": "КФ МГТУ", "razrab": "Иванов И.И.",
                 "scale": "1:1"}
        if frame_extra:
            frame.update(frame_extra)
        spec["frame"] = frame
        sp = self.dir / name
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / (name + ".drawio")
        r = run([GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return out

    def test_compressed_and_multipage(self):
        root = ET.parse(self.out).getroot()
        model = root.find(".//mxGraphModel")
        xml = ET.tostring(model, encoding="unicode")
        comp = zlib.compressobj(9, zlib.DEFLATED, -15)
        data = comp.compress(urllib.parse.quote(xml).encode("utf-8")) + comp.flush()
        b64 = base64.b64encode(data).decode("ascii")
        p = self.dir / "compressed.drawio"
        p.write_text('<mxfile host="app.diagrams.net"><diagram id="d" name="P1">%s</diagram></mxfile>'
                     % b64, encoding="utf-8")
        r = self.check(p, "--kind", "block")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ошибок нет", r.stdout)
        # многолистовой: лист 1 валиден, лист 2 без «Конец»
        model2 = ET.fromstring(ET.tostring(model))
        root2 = model2.find("root")
        for cell in list(root2):
            if cell.get("id") == "node-end":
                root2.remove(cell)
        mx = ET.Element("mxfile")
        d1 = ET.SubElement(mx, "diagram", {"id": "a", "name": "Норм"})
        d1.append(ET.fromstring(ET.tostring(model)))
        d2 = ET.SubElement(mx, "diagram", {"id": "b", "name": "Битая"})
        d2.append(model2)
        mp = self.dir / "multi.drawio"
        ET.ElementTree(mx).write(mp, encoding="utf-8", xml_declaration=True)
        r2 = self.check(mp, "--kind", "block")
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("многолистовой", r2.stdout)
        self.assertIn("[лист 2", r2.stdout)
        self.assertIn("Конец", r2.stdout)

    def test_frame_renamed_layer_and_single_sheet(self):
        out = self._framed_example()
        model = ET.parse(out).getroot().find(".//mxGraphModel")
        self.assertIn("2023", model.get("gost") or "")
        r = self.check(out, "--kind", "block", "--standalone", "--brief")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("❌", r.stdout)
        tree = ET.parse(out)
        for c in tree.getroot().iter("mxCell"):
            if c.get("id") == "frame-layer":
                c.set("id", "layer-1")
                c.set("value", "Layer 1")
            elif c.get("parent") == "frame-layer":
                c.set("parent", "layer-1")
        renamed = self.dir / "renamed.drawio"
        tree.write(renamed, encoding="utf-8", xml_declaration=True)
        r2 = self.check(renamed, "--kind", "block", "--standalone", "--brief")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertNotIn("❌", r2.stdout)
        # ГОСТ 2.104-2006: однолистовой по умолчанию без Лист/Листов, 1/1 — отклонение по методичке
        out2006 = self._framed_example({"gost": "ГОСТ 2.104-2006"}, "framed2006.json")
        r_ok = self.check(out2006, "--kind", "block", "--standalone", "--brief")
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        self.assertIn("2006", r_ok.stdout)
        r_2023 = self.check(out2006, "--kind", "block", "--standalone", "--brief",
                            "--gost-edition", "2023")
        self.assertNotEqual(r_2023.returncode, 0)
        self.assertIn("Листов", r_2023.stdout)
        out2 = self._framed_example({"gost": "ГОСТ 2.104-2006", "sheet": "1", "total_sheets": "1"},
                                    "framed11.json")
        r3 = self.check(out2, "--kind", "block", "--standalone", "--brief")
        self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
        self.assertIn("методичк", r3.stdout.lower())

    def test_nested_group_geometry_graph26(self):
        out = self._framed_example()
        tree = ET.parse(out)
        root = tree.getroot()
        rootel = root.find(".//root")
        K = 100.0 / 25.4
        grp = ET.Element("mxCell", {"id": "grp-test", "parent": "content-layer",
                                    "vertex": "1", "style": "group;"})
        ET.SubElement(grp, "mxGeometry", {"x": str(200 * K), "y": str(200 * K),
                                          "width": str(50 * K), "height": str(50 * K),
                                          "as": "geometry"})
        rootel.append(grp)
        child = ET.Element("mxCell", {
            "id": "grp-child", "parent": "grp-test", "vertex": "1",
            "style": "text;html=0;fontFamily=GOST Type BU;fontSize=14.34;fontStyle=0;fontColor=#202020;",
            "value": "X"})
        # абсолютный центр ребёнка — внутри графы 26 (50,10 мм), локальные координаты отрицательные
        ET.SubElement(child, "mxGeometry",
                      {"x": str((50 - 200) * K), "y": str((10 - 200) * K),
                       "width": str(1 * K), "height": str(1 * K), "as": "geometry"})
        rootel.append(child)
        p = self.dir / "nested.drawio"
        tree.write(p, encoding="utf-8", xml_declaration=True)
        r = self.check(p, "--kind", "block", "--standalone", "--brief")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("перекрывает графу 26", r.stdout)

    def test_er_nested_containers_and_common_checks(self):
        style_tbl = ("shape=rectangle;rounded=0;whiteSpace=wrap;html=0;fillColor=#FFFFFF;"
                     "strokeColor=#303030;strokeWidth=1.5;fontFamily=GOST Type BU;"
                     "fontSize=14.34;fontStyle=0;fontColor=#202020;")
        edge_style = ("rounded=0;orthogonal=1;edgeStyle=orthogonalEdgeStyle;strokeColor=#303030;"
                      "strokeWidth=1.5;startArrow=none;endArrow=none;exitX=1.0;exitY=0.5;"
                      "entryX=0.0;entryY=0.5;fontFamily=GOST Type BU;fontSize=14.34;fontStyle=0;"
                      "fontColor=#202020;labelBackgroundColor=#FFFFFF;")
        cells = [
            '<mxCell id="content-layer" value="Содержимое" parent="0"/>',
            '<mxCell id="g1" style="group;" vertex="1" parent="content-layer"><mxGeometry x="100" y="100" width="120" height="80" as="geometry"/></mxCell>',
            '<mxCell id="t1" value="users" style="%s" vertex="1" parent="g1"><mxGeometry x="0" y="0" width="120" height="80" as="geometry"/></mxCell>' % style_tbl,
            '<mxCell id="g2" style="group;" vertex="1" parent="content-layer"><mxGeometry x="260" y="100" width="120" height="80" as="geometry"/></mxCell>',
            '<mxCell id="t2" value="orders" style="%s" vertex="1" parent="g2"><mxGeometry x="0" y="0" width="120" height="80" as="geometry"/></mxCell>' % style_tbl,
            '<mxCell id="rel1" value="1:0..N" style="%s" edge="1" parent="content-layer" source="t1" target="t2">'
            '<mxGeometry relative="1" as="geometry"><mxPoint x="0" y="-16.5" as="offset"/></mxGeometry></mxCell>' % edge_style,
        ]
        xml = ('<mxfile><diagram id="d" name="ER"><mxGraphModel pageWidth="600" pageHeight="400">'
               '<root><mxCell id="0"/>%s</root></mxGraphModel></diagram></mxfile>' % "".join(cells))
        p = self.dir / "nested_er.drawio"
        p.write_text(xml, encoding="utf-8")
        r = self.check(p, "--kind", "er", "--brief")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("пересекаются", r.stdout)
        # удалённый offset → ошибка
        p2 = self.dir / "nested_er_nooffset.drawio"
        p2.write_text(xml.replace('<mxPoint x="0" y="-16.5" as="offset"/>', ""), encoding="utf-8")
        r2 = self.check(p2, "--kind", "er", "--brief")
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("без смещения", r2.stdout)
        # диагональная точка маршрута → ошибка
        diag = ('<Array as="points"><mxPoint x="240" y="60"/><mxPoint x="250" y="140"/></Array>'
                '<mxPoint x="0" y="-16.5" as="offset"/>')
        p3 = self.dir / "nested_er_diag.drawio"
        p3.write_text(xml.replace('<mxPoint x="0" y="-16.5" as="offset"/>', diag), encoding="utf-8")
        r3 = self.check(p3, "--kind", "er", "--brief")
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("диагональный", r3.stdout)

    def test_block_disconnected_and_crossing(self):
        tree = ET.parse(self.out)
        root = tree.getroot()
        rootel = root.find(".//root")
        iso = ET.Element("mxCell", {
            "id": "node-iso", "parent": "content-layer", "vertex": "1",
            "value": "Изолированный",
            "style": ("shape=rectangle;rounded=0;whiteSpace=wrap;html=0;align=center;"
                      "verticalAlign=middle;strokeWidth=1.5;strokeColor=#5E5E5E;fillColor=#F2F2F2;"
                      "fontFamily=GOST Type BU;fontSize=20.08;fontStyle=0;fontColor=#202020;")})
        ET.SubElement(iso, "mxGeometry", {"x": "900", "y": "900", "width": "280",
                                          "height": "76", "as": "geometry"})
        rootel.append(iso)
        p = self.dir / "disconnected.drawio"
        tree.write(p, encoding="utf-8", xml_declaration=True)
        r = self.check(p, "--kind", "block", "--brief")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("не связан со схемой", r.stdout)

        # линия сквозь чужой блок: добавим связь start→end с точкой внутри node-save
        tree2 = ET.parse(self.out)
        root2 = tree2.getroot()
        cells = {c.get("id"): c for c in root2.iter("mxCell")}
        gs = cells["node-save"].find("mxGeometry")
        sx, sy = float(gs.get("x")), float(gs.get("y"))
        sw, sh = float(gs.get("width")), float(gs.get("height"))
        gi = cells["node-input"].find("mxGeometry")
        istart_y = float(gi.get("y")) + float(gi.get("height")) / 2.0
        edge = ET.fromstring(
            '<mxCell id="edge-cross" parent="content-layer" edge="1" source="node-start" target="node-end" '
            'style="rounded=0;orthogonal=1;strokeColor=#303030;strokeWidth=1.5;startArrow=none;'
            'endArrow=block;endSize=11;exitX=0.5;exitY=1.0;entryX=0.5;entryY=0.0;'
            'fontFamily=GOST Type BU;fontSize=14.34;fontStyle=0;fontColor=#202020;">'
            '<mxGeometry relative="1" as="geometry"><Array as="points">'
            '<mxPoint x="%f" y="%f"/><mxPoint x="%f" y="%f"/></Array></mxGeometry></mxCell>'
            % (sx + sw / 2.0, istart_y, sx + sw / 2.0, sy + sh / 2.0))
        root2.find(".//root").append(edge)
        p2 = self.dir / "cross_block.drawio"
        tree2.write(p2, encoding="utf-8", xml_declaration=True)
        r2 = self.check(p2, "--kind", "block", "--brief")
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("пересекает блок", r2.stdout)

    def test_connector_pairs_connectivity(self):
        spec = {
            "name": "Пара соединителей",
            "nodes": [
                {"id": "start", "type": "terminator", "text": "Начало", "col": 0, "row": 0},
                {"id": "step1", "type": "process", "text": "Шаг 1", "col": 0, "row": 1},
                {"id": "c1", "type": "connector", "text": "1", "col": 0, "row": 2},
                {"id": "c2", "type": "connector", "text": "1", "col": 1, "row": 0},
                {"id": "step2", "type": "process", "text": "Шаг 2", "col": 1, "row": 1},
                {"id": "end", "type": "terminator", "text": "Конец", "col": 1, "row": 2},
            ],
            "edges": [
                {"from": "start", "to": "step1"},
                {"from": "step1", "to": "c1"},
                {"from": "c2", "to": "step2"},
                {"from": "step2", "to": "end"},
            ],
        }
        sp = self.dir / "conn.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        outp = self.dir / "conn.drawio"
        r = run([GEN, "--spec", sp, "--output", outp])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        r2 = self.check(outp, "--kind", "block", "--brief")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertNotIn("не связан", r2.stdout)
        tree = ET.parse(outp)
        rootel = tree.getroot().find(".//root")
        for cell in list(rootel):
            if cell.get("edge") == "1" and cell.get("source") == "node-c2":
                rootel.remove(cell)
        bad = self.dir / "conn_bad.drawio"
        tree.write(bad, encoding="utf-8", xml_declaration=True)
        r3 = self.check(bad, "--kind", "block", "--brief")
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("не имеет продолжения", r3.stdout)

    def test_font_size_18mm_allowed_type_b(self):
        tree = ET.parse(self.out)
        for c in tree.getroot().iter("mxCell"):
            if c.get("id") == "node-save":
                c.set("style", (c.get("style") or "").replace("fontSize=20", "fontSize=10"))
        p = self.dir / "font12.drawio"
        tree.write(p, encoding="utf-8", xml_declaration=True)
        r = self.check(p, "--kind", "block", "--brief")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1,8", r.stdout)
        self.assertNotIn("❌", r.stdout)

    def test_single_layer_content_overlapping_graph26(self):
        out = self._framed_example()
        tree = ET.parse(out)
        root = tree.getroot()
        rootel = root.find(".//root")
        for c in list(rootel):
            if c.get("id") in ("frame-layer", "content-layer"):
                rootel.remove(c)
        layer = ET.Element("mxCell", {"id": "layer-1", "value": "Layer 1", "parent": "0"})
        rootel.insert(1, layer)
        for c in rootel:
            if c.get("parent") in ("frame-layer", "content-layer"):
                c.set("parent", "layer-1")
        K = 100.0 / 25.4
        block = ET.Element("mxCell", {
            "id": "overlap-block", "parent": "layer-1", "vertex": "1", "value": "Блок",
            "style": ("shape=rectangle;rounded=0;whiteSpace=wrap;html=0;strokeWidth=1.5;"
                      "strokeColor=#5E5E5E;fillColor=#F2F2F2;fontFamily=GOST Type BU;"
                      "fontSize=14.34;fontStyle=0;fontColor=#202020;")})
        ET.SubElement(block, "mxGeometry", {"x": str(25 * K), "y": str(6 * K),
                                            "width": "60", "height": "25", "as": "geometry"})
        rootel.append(block)
        p = self.dir / "single_layer.drawio"
        tree.write(p, encoding="utf-8", xml_declaration=True)
        r = self.check(p, "--kind", "block", "--standalone", "--brief")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("перекрывает графу 26", r.stdout)
        self.assertIn("overlap-block", r.stdout)

    def test_fail_on_gost_for_style_only(self):
        tree = ET.parse(self.out)
        for c in tree.getroot().iter("mxCell"):
            if c.get("id") == "node-save":
                c.set("style", (c.get("style") or "").replace("fontStyle=0", "fontStyle=2"))
        p = self.dir / "style_only.drawio"
        tree.write(p, encoding="utf-8", xml_declaration=True)
        r_any = self.check(p, "--kind", "block", "--brief")
        self.assertNotEqual(r_any.returncode, 0)
        r_gost = self.check(p, "--kind", "block", "--brief", "--fail-on", "gost")
        self.assertEqual(r_gost.returncode, 0, r_gost.stdout + r_gost.stderr)
        r_json = self.check(p, "--kind", "block", "--json", "--fail-on", "gost")
        self.assertEqual(r_json.returncode, 0, r_json.stdout + r_json.stderr)
        data = json.loads(r_json.stdout)
        self.assertTrue(data["gost_ok"])

    def test_allow_synthetic_italic(self):
        tree = ET.parse(self.out)
        for c in tree.getroot().iter("mxCell"):
            if c.get("id") == "node-save":
                c.set("style", (c.get("style") or "").replace("fontStyle=0", "fontStyle=2"))
        p = self.dir / "synthetic_italic.drawio"
        tree.write(p, encoding="utf-8", xml_declaration=True)
        r = self.check(p, "--kind", "block", "--brief")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("fontStyle=2", r.stdout)
        r2 = self.check(p, "--kind", "block", "--brief", "--allow-synthetic-italic")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertIn("согласию пользователя", r2.stdout)
        # жирный синтетический (fontStyle=1) флаг не разрешает
        tree2 = ET.parse(self.out)
        for c in tree2.getroot().iter("mxCell"):
            if c.get("id") == "node-save":
                c.set("style", (c.get("style") or "").replace("fontStyle=0", "fontStyle=1"))
        p2 = self.dir / "synthetic_bold.drawio"
        tree2.write(p2, encoding="utf-8", xml_declaration=True)
        r3 = self.check(p2, "--kind", "block", "--brief", "--allow-synthetic-italic")
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("fontStyle=1", r3.stdout)

    def test_stamp_grid_and_text_overflow(self):
        spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        spec.update({"format": "A3", "orientation": "landscape",
                     "frame": {"form": "1", "style": "basic", "gost": "ГОСТ Р 2.104-2023",
                               "designation": "К.Р. 000000 - 01 01 01", "title": "Схема",
                               "org": "КФ МГТУ", "razrab": "Иванов И.И.", "scale": "1:1"}})
        sp = self.dir / "fgrid.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / "fgrid.drawio"
        r = run([GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        # удалить одну ключевую линию сетки штампа (горизонталь y0+40, x0+65…x0+185)
        K = 100.0 / 25.4
        x0 = (420.0 - 5.0 - 185.0) * K
        y0 = (297.0 - 10.0 - 55.0) * K
        tree = ET.parse(out)
        victim = None
        for c in list(tree.getroot().iter("mxCell")):
            if c.get("edge") != "1":
                continue
            pts = {p.get("as"): p for p in c.iter("mxPoint")}
            try:
                ya = float(pts["sourcePoint"].get("y")) * 0.254
                yb = float(pts["targetPoint"].get("y")) * 0.254
                xa = float(pts["sourcePoint"].get("x")) * 0.254
                xb = float(pts["targetPoint"].get("x")) * 0.254
            except Exception:
                continue
            if abs(ya - yb) < 0.2 and abs(ya - 272.0) < 0.5 and min(xa, xb) <= 295.5 and max(xa, xb) >= 414.5:
                victim = c
                break
        self.assertIsNotNone(victim)
        for rootel in tree.getroot().iter("root"):
            if victim in list(rootel):
                rootel.remove(victim)
                break
        p_grid = self.dir / "fgrid_missing.drawio"
        tree.write(p_grid, encoding="utf-8", xml_declaration=True)
        rg = self.check(p_grid, "--kind", "block", "--standalone", "--brief")
        self.assertNotEqual(rg.returncode, 0)
        self.assertIn("линия сетки", rg.stdout)
        # переполнение по высоте: 3 строки вместо одной в графе 5 мм
        tree2 = ET.parse(out)
        for c in tree2.getroot().iter("mxCell"):
            if (c.get("value") or "").startswith("Разраб."):
                c.set("value", "Разраб.\nСтрока 2\nСтрока 3")
                break
        p_txt = self.dir / "fgrid_overflow.drawio"
        tree2.write(p_txt, encoding="utf-8", xml_declaration=True)
        rt = self.check(p_txt, "--kind", "block", "--standalone", "--brief")
        self.assertNotEqual(rt.returncode, 0)
        self.assertIn("не помещаются по высоте", rt.stdout)

    def test_drawing_dimensions(self):
        def make(dim_start="classic", ext_y="243", second_dim=False):
            dim2 = ""
            if second_dim:
                dim2 = """
        <mxCell id="dim-2" parent="content-layer" edge="1" value="20"
          style="endArrow=classic;startArrow=classic;html=0;rounded=0;orthogonal=1;strokeColor=#000000;strokeWidth=1.378;fontFamily=GOST Type BU;fontSize=14.34;fontStyle=0;fontColor=#000000;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="200" y="273" as="sourcePoint"/>
            <mxPoint x="500" y="273" as="targetPoint"/>
            <mxPoint x="0" y="-18" as="offset"/>
          </mxGeometry>
        </mxCell>"""
            xml = """<mxfile host="app.diagrams.net" type="device" compressed="false">
  <diagram id="p1" name="Page-1">
    <mxGraphModel dx="1000" dy="800" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="1169.29" pageHeight="826.77" background="#FFFFFF" math="0" shadow="0">
      <root>
        <mxCell id="0"/>
        <mxCell id="content-layer" value="Содержимое" parent="0"/>
        <mxCell id="contour" parent="content-layer" vertex="1" value=""
          style="rounded=0;fillColor=none;strokeColor=#000000;strokeWidth=2.756;">
          <mxGeometry x="200" y="300" width="300" height="150" as="geometry"/>
        </mxCell>
        <mxCell id="dim-1" parent="content-layer" edge="1" value="100"
          style="endArrow=classic;startArrow=%s;html=0;rounded=0;orthogonal=1;strokeColor=#000000;strokeWidth=1.378;fontFamily=GOST Type BU;fontSize=14.34;fontStyle=0;fontColor=#000000;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="200" y="250" as="sourcePoint"/>
            <mxPoint x="500" y="250" as="targetPoint"/>
            <mxPoint x="0" y="-18" as="offset"/>
          </mxGeometry>
        </mxCell>
        <mxCell id="ext-1" parent="content-layer" edge="1" value=""
          style="endArrow=none;startArrow=none;html=0;rounded=0;strokeColor=#000000;strokeWidth=1.378;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="200" y="300" as="sourcePoint"/>
            <mxPoint x="200" y="%s" as="targetPoint"/>
          </mxGeometry>
        </mxCell>
        <mxCell id="ext-2" parent="content-layer" edge="1" value=""
          style="endArrow=none;startArrow=none;html=0;rounded=0;strokeColor=#000000;strokeWidth=1.378;">
          <mxGeometry relative="1" as="geometry">
            <mxPoint x="500" y="300" as="sourcePoint"/>
            <mxPoint x="500" y="%s" as="targetPoint"/>
          </mxGeometry>
        </mxCell>%s
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
""" % (dim_start, ext_y, ext_y, dim2)
            p = self.dir / ("drawing_%d.drawio" % len(list(self.dir.glob("drawing_*.drawio"))))
            p.write_text(xml, encoding="utf-8")
            return p

        p_ok = make()
        r_ok = self.check(p_ok, "--kind", "drawing", "--brief", "--fail-on", "any")
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        r_bad_arrow = self.check(make(dim_start="none"), "--kind", "drawing", "--brief")
        self.assertNotEqual(r_bad_arrow.returncode, 0)
        self.assertIn("стрелками с обоих концов", r_bad_arrow.stdout)
        r_bad_ext = self.check(make(ext_y="250"), "--kind", "drawing", "--brief")
        self.assertNotEqual(r_bad_ext.returncode, 0)
        self.assertIn("выносная линия", r_bad_ext.stdout)
        self.assertIn("2.9", r_bad_ext.stdout)
        r_bad_space = self.check(make(second_dim=True), "--kind", "drawing", "--brief")
        self.assertNotEqual(r_bad_space.returncode, 0)
        self.assertIn("минимально 7 мм", r_bad_space.stdout)
        self.assertIn("2.10", r_bad_space.stdout)

    def test_full_form_editions_and_2006_total_only(self):
        # 2006, форма 1: «Лист» пуст, «Листов 1» — допустимо (графа 8 необязательна, но заполнена)
        spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        spec.update({"format": "A3", "orientation": "landscape",
                     "frame": {"form": "1", "gost": "ГОСТ 2.104-2006",
                               "designation": "К.Р. 000000 - 01 01 01",
                               "title": "Схема", "org": "КФ МГТУ", "razrab": "Иванов И.И.",
                               "scale": "1:1"}})
        sp = self.dir / "f2006.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / "f2006.drawio"
        r = run([GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        tree = ET.parse(out)
        K = 100.0 / 25.4
        rootel = tree.getroot().find(".//root")
        # вставляем «1» в поле «Листов» (x0+168..x0+185, y0+35..y0+40; y0=297-10-55=232)
        x0 = 420.0 - 5.0 - 185.0
        cell = ET.Element("mxCell", {"id": "total-sheets", "parent": "frame-layer", "vertex": "1",
                                     "value": "1",
                                     "style": "text;html=0;align=center;verticalAlign=middle;fontFamily=GOST Type BU;"
                                              "fontSize=14.34;fontStyle=0;fontColor=#000000;"})
        ET.SubElement(cell, "mxGeometry", {"x": str((x0 + 168) * K), "y": str((232 + 35) * K),
                                           "width": str(17 * K), "height": str(5 * K), "as": "geometry"})
        rootel.append(cell)
        out2 = self.dir / "f2006_total1.drawio"
        tree.write(out2, encoding="utf-8", xml_declaration=True)
        r2 = self.check(out2, "--kind", "block", "--standalone", "--brief", "--fail-on", "gost")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        # 2023 форма 2а: валидатор принимает (Вер.+Лист) и портретный 2023
        spec2 = json.loads(json.dumps(spec))
        spec2["frame"] = {"form": "2a", "gost": "ГОСТ Р 2.104-2023", "sheet": "2",
                          "designation": "К.Р. 000000 - 01 01 01", "title": "Схема",
                          "org": "КФ МГТУ", "razrab": "Иванов И.И.", "scale": "1:1"}
        sp2 = self.dir / "f2a.json"
        sp2.write_text(json.dumps(spec2, ensure_ascii=False), encoding="utf-8")
        out3 = self.dir / "f2a.drawio"
        r3 = run([GEN, "--spec", sp2, "--output", out3])
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        r4 = self.check(out3, "--kind", "block", "--standalone", "--brief", "--fail-on", "gost")
        self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
        spec3 = json.loads(json.dumps(spec))
        spec3["orientation"] = "portrait"
        spec3["frame"] = {"form": "1", "gost": "ГОСТ Р 2.104-2023",
                          "designation": "К.Р. 000000 - 01 01 01", "title": "Схема",
                          "org": "КФ МГТУ", "razrab": "Иванов И.И.", "scale": "1:1"}
        sp3 = self.dir / "fport.json"
        sp3.write_text(json.dumps(spec3, ensure_ascii=False), encoding="utf-8")
        out4 = self.dir / "fport.drawio"
        r5 = run([GEN, "--spec", sp3, "--output", out4])
        self.assertEqual(r5.returncode, 0, r5.stderr + r5.stdout)
        r6 = self.check(out4, "--kind", "block", "--standalone", "--brief", "--fail-on", "gost")
        self.assertEqual(r6.returncode, 0, r6.stdout + r6.stderr)

    def test_basic_frame_and_reference_md(self):
        spec = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        spec.update({"format": "A3", "orientation": "landscape",
                     "frame": {"form": "1", "style": "basic", "gost": "ГОСТ Р 2.104-2023",
                               "designation": "К.Р. 000000 - 01 01 01", "title": "Схема",
                               "org": "КФ МГТУ", "razrab": "Иванов И.И.", "scale": "1:1"}})
        sp = self.dir / "fbasic.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / "fbasic.drawio"
        r = run([GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        vals = [c.get("value") for c in ET.parse(out).getroot().iter("mxCell")]
        self.assertNotIn("Перв. примен.", vals)
        self.assertNotIn("Инв. № подл.", vals)
        model = ET.parse(out).getroot().find(".//mxGraphModel")
        self.assertEqual(model.get("frameStyle"), "basic")
        r2 = self.check(out, "--kind", "block", "--standalone", "--brief", "--fail-on", "gost")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        # reference.md с ГОСТами и ссылками
        ref = HERE / "make_reference.py"
        r3 = run([ref, out, "--kind", "block", "--outdir", self.dir / "gost_result",
                  "--methodology", "Тестовая методичка"])
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        md = (self.dir / "gost_result" / "reference.md").read_text(encoding="utf-8")
        for frag in ("ГОСТ Р 2.104-2023", "ГОСТ 19.701-90", "protect.gost.ru",
                     "Упрощённая основная надпись", "Тестовая методичка", "Проверка"):
            self.assertIn(frag, md)
        # полная форма содержит левые графы
        spec["frame"]["style"] = "full"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out2 = self.dir / "ffull.drawio"
        r4 = run([GEN, "--spec", sp, "--output", out2])
        self.assertEqual(r4.returncode, 0, r4.stderr + r4.stdout)
        vals2 = [c.get("value") for c in ET.parse(out2).getroot().iter("mxCell")]
        self.assertIn("Перв. примен.", vals2)
        self.assertIn("Инв. № подл.", vals2)

    def test_er_frame_and_demo_sheet(self):
        # ER в рамке ЕСКД (basic, 2023): генератор сам валидирует как standalone
        spec = {
            "name": "ER в рамке", "notation": "crowfoot",
            "format": "A3", "orientation": "landscape",
            "frame": {"form": "1", "style": "basic", "gost": "ГОСТ Р 2.104-2023",
                      "designation": "К.Р. 000000 - 01 01 01", "title": "Схема БД",
                      "org": "КФ МГТУ", "razrab": "Иванов И.И.", "scale": "1:1"},
            "entities": [
                {"name": "users", "fields": [{"name": "id", "type": "bigint", "pk": True}]},
                {"name": "orders", "fields": [
                    {"name": "id", "type": "bigint", "pk": True},
                    {"name": "user_id", "type": "bigint", "nullable": False,
                     "references": {"entity": "users", "field": "id"}}]},
            ],
            "relations": [{"from": "users", "to": "orders", "from_card": "1", "to_card": "1..N"}],
        }
        sp = self.dir / "erf.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        out = self.dir / "erf.drawio"
        r = run([ER_GEN, "--spec", sp, "--output", out])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        r2 = self.check(out, "--kind", "er", "--standalone", "--brief", "--fail-on", "gost")
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        # демонстрационный лист со скриншотами
        try:
            from PIL import Image
        except Exception:
            self.skipTest("Pillow не установлен")
        imgdir = self.dir / "screens"
        imgdir.mkdir()
        for name in ("login.png", "main.png"):
            Image.new("RGB", (800, 500), (240, 244, 250)).save(str(imgdir / name))
        demo = {
            "name": "Примеры интерфейсов", "format": "A3", "orientation": "landscape",
            "columns": 2,
            "frame": {"form": "1", "style": "basic", "gost": "ГОСТ Р 2.104-2023",
                      "designation": "К.Р. 000000 - 01 01 01", "title": "Примеры интерфейсов",
                      "org": "КФ МГТУ", "razrab": "Иванов И.И.", "scale": "1:1"},
            "items": [
                {"image": "screens/login.png", "caption": "Экран входа",
                 "note": "1 — поле логина; 2 — кнопка входа"},
                {"image": "screens/main.png", "caption": "Главный экран",
                 "note": "1 — список разделов"},
            ],
        }
        sp2 = self.dir / "demo.json"
        sp2.write_text(json.dumps(demo, ensure_ascii=False), encoding="utf-8")
        out2 = self.dir / "demo.drawio"
        demo_gen = HERE / "make_demo_sheet.py"
        r3 = run([demo_gen, "--spec", sp2, "--output", out2])
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        r4 = self.check(out2, "--kind", "demo", "--standalone", "--brief", "--fail-on", "gost")
        self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
        vals = [c.get("value") for c in ET.parse(out2).getroot().iter("mxCell")]
        self.assertIn("Рисунок 1 – Экран входа", vals)
        self.assertIn("Рисунок 2 – Главный экран", vals)
        # без demo-режима картинки запрещены (kind scheme)
        r5 = self.check(out2, "--kind", "scheme", "--standalone", "--brief")
        self.assertNotEqual(r5.returncode, 0)
        self.assertIn("растровая", r5.stdout)
        # reference.md для kind drawing не падает на составных ссылках
        ref = HERE / "make_reference.py"
        r6 = run([ref, self.out, "--kind", "drawing", "--outdir", self.dir / "refdraw",
                  "--no-standalone"])
        self.assertEqual(r6.returncode, 0, r6.stderr + r6.stdout)

    def test_install_fonts_script(self):
        install = HERE / "install_fonts.py"
        ttfs = {p.name for p in (SKILL / "assets" / "font").glob("*.ttf")}
        import install_fonts
        covered = {fn for files in install_fonts.FAMILIES.values() for fn in files}
        # GOST_AU.TTF намеренно не поддерживается скриптами (fsType=2, PDF Type3 без имени)
        self.assertEqual(ttfs - {"GOST_AU.TTF"}, covered)
        self.assertEqual(install_fonts.resolve_family("gost type bu"), "GOST Type BU")
        self.assertEqual(install_fonts.resolve_family("ГОСТ тип А наклонный.ttf"), "ГОСТ тип А")
        self.assertIsNone(install_fonts.resolve_family("нет такого"))
        r = run([install, "--dry-run", "--all"])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        for fn in covered:
            self.assertIn(fn, r.stdout)
        r2 = run([install, "--check"])
        self.assertIn(r2.returncode, (0, 1), r2.stderr + r2.stdout)
        self.assertIn("GOST Type BU", r2.stdout)
        r3 = run([install, "--check", "--font", "ГОСТ тип А"])
        self.assertIn(r3.returncode, (0, 1), r3.stderr + r3.stdout)
        self.assertIn("ГОСТ тип А наклонный.ttf", r3.stdout)
        r4 = run([install, "--font", "нет такого"])
        self.assertEqual(r4.returncode, 2)
        self.assertIn("неизвестный шрифт", r4.stderr)

    def test_er_generator_semantic_rules(self):
        def base_spec():
            return {
                "notation": "crowfoot",
                "entities": [
                    {"name": "users", "fields": [
                        {"name": "id", "type": "bigint", "pk": True},
                        {"name": "name", "type": "text"}]},
                    {"name": "orders", "fields": [
                        {"name": "id", "type": "bigint", "pk": True},
                        {"name": "user_id", "type": "bigint", "nullable": False,
                         "references": {"entity": "users", "field": "id"}}]},
                ],
                "relations": [{"from": "users", "to": "orders",
                               "from_card": "1", "to_card": "1..N"}],
            }

        def check_bad(mut, frag):
            spec = base_spec()
            mut(spec)
            sp = self.dir / ("er_bad_%d.json" % abs(hash(frag)))
            sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            r = run([ER_GEN, "--spec", sp, "--output", self.dir / ("er_bad_%d.drawio" % abs(hash(frag)))])
            self.assertNotEqual(r.returncode, 0, frag)
            self.assertIn(frag, r.stderr + r.stdout)

        check_bad(lambda s: s["relations"][0].update({"from_card": "0..N", "to_card": "0..N"}),
                  "M:N")
        check_bad(lambda s: s["entities"][0]["fields"][0].update({"nullable": True}),
                  "PK-поле не может быть nullable")
        check_bad(lambda s: s["entities"][1]["fields"][1].update(
            {"references": {"entity": "users", "field": "name"}}),
            "PK или UNIQUE")
        check_bad(lambda s: s["relations"][0].update({"to_card": "0..N"}),
                  "NOT NULL")
        check_bad(lambda s: (s["entities"][1]["fields"][1].update({"nullable": True}),
                             s["relations"][0].update({"to_card": "0..1"})),
                  "UNIQUE")


if __name__ == "__main__":
    unittest.main()
