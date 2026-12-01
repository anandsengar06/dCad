"""Minimal, spec-conformant 3MF writer (core spec, millimetres). Opens in Bambu Studio and OrcaSlicer."""
from __future__ import annotations

import zipfile
from xml.sax.saxutils import quoteattr

import numpy as np

_CT = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
       '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')


def model_xml(objects: list[tuple[str, np.ndarray, np.ndarray]], title: str) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
           f'<metadata name="Title">{title}</metadata><metadata name="Application">DroneCAD</metadata><resources>']
    for i, (name, v, f) in enumerate(objects, start=1):
        out.append(f'<object id="{i}" type="model" name={quoteattr(name)}><mesh><vertices>')
        out.extend(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in v)
        out.append('</vertices><triangles>')
        out.extend(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in f)
        out.append('</triangles></mesh></object>')
    out.append('</resources><build>')
    out.extend(f'<item objectid="{i}"/>' for i in range(1, len(objects) + 1))
    out.append('</build></model>')
    return "".join(out)


def write_3mf(path, objects: list[tuple[str, np.ndarray, np.ndarray]], title: str = "DroneCAD plate") -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("3D/3dmodel.model", model_xml(objects, title))


def read_3mf(path) -> list[dict]:
    """Re-read for verification: object names, vertex/triangle counts, bounding boxes (mm)."""
    import re
    with zipfile.ZipFile(path) as z:
        xml = z.read("3D/3dmodel.model").decode()
    assert 'unit="millimeter"' in xml
    objs = []
    for m in re.finditer(r'<object id="(\d+)"[^>]*name="([^"]*)"><mesh><vertices>(.*?)</vertices><triangles>(.*?)</triangles>', xml, re.S):
        v = np.array([[float(a) for a in t] for t in re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"/>', m.group(3))])
        objs.append({"id": int(m.group(1)), "name": m.group(2), "vertices": len(v), "triangles": m.group(4).count("<triangle "),
                     "bbox": [v.min(axis=0).tolist(), v.max(axis=0).tolist()]})
    return objs
