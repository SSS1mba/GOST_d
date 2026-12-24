#!/usr/bin/env python3
"""Общий разбор Draw.io для check_drawio.py и export_drawio.py:
сжатые (base64+deflate) диаграммы, многолистовые файлы, стили.
"""
import base64
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path


def parse_style(style):
    out = {}
    for part in (style or "").split(";"):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
        else:
            out[part] = True
    return out


def decode_diagram_text(text):
    """Текст сжатой <diagram> (base64 + raw deflate + URL-encode) → mxGraphModel."""
    raw = (text or "").strip()
    if not raw:
        return None
    if raw.startswith("<"):
        root = ET.fromstring(raw)
        return root if root.tag == "mxGraphModel" else root.find(".//mxGraphModel")
    data = base64.b64decode(raw)
    for wbits in (-15, 15, 47):
        try:
            xml_text = zlib.decompress(data, wbits).decode("utf-8")
            break
        except Exception:
            xml_text = None
    if xml_text is None:
        return None
    xml_text = urllib.parse.unquote(xml_text)
    root = ET.fromstring(xml_text)
    return root if root.tag == "mxGraphModel" else root.find(".//mxGraphModel")


def load_pages(path):
    """Вернуть список страниц: [{"name": str, "model": mxGraphModel}, ...]."""
    tree = ET.parse(str(path))
    root = tree.getroot()
    diagrams = root.findall(".//diagram")
    pages = []
    if diagrams:
        for i, d in enumerate(diagrams, start=1):
            model = d.find("mxGraphModel")
            if model is None:
                model = decode_diagram_text(d.text)
            if model is not None:
                pages.append({"name": d.get("name") or ("Страница %d" % i), "model": model})
    if not pages:
        model = root.find(".//mxGraphModel")
        if model is not None:
            pages.append({"name": root.get("name") or "Страница 1", "model": model})
    if not pages:
        raise ValueError("в файле нет mxGraphModel (не Draw.io?)")
    return pages


def page_size(model):
    try:
        return float(model.get("pageWidth", 0) or 0), float(model.get("pageHeight", 0) or 0)
    except (TypeError, ValueError):
        return 0.0, 0.0


def safe_filename_part(name):
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip())
    return s.strip("_") or "page"
