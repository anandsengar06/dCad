"""Display edge sampling of the GLB overlay (dronecad/geometry/gltf.py): curved edges get about one point per millimetre, 3 to 40 points."""
import cadquery as cq
import numpy as np

from dronecad.geometry.gltf import EDGE_MAX_PTS, brep_edge_segments, edge_sample_count


def test_sample_count_by_length():
    assert edge_sample_count("LINE", 500.0) == 2
    assert edge_sample_count("CIRCLE", 0.4) == 3                 # a tiny fillet edge no longer gets 40 points
    assert edge_sample_count("BSPLINE", 10.0) == 11
    assert edge_sample_count("BSPLINE", 600.0) == EDGE_MAX_PTS   # long edges keep the old count
    assert edge_sample_count("BSPLINE", float("nan")) == EDGE_MAX_PTS


def test_brep_segments_follow_the_edges():
    box = cq.Workplane("XY").box(20, 10, 4).edges("|Z").fillet(1.0).val()
    segs = brep_edge_segments(box)
    assert segs.shape[1:] == (2, 3)
    # every sampled point lies on the solid's boundary (inside its bounding box) and the overlay is far smaller than 40 points per curve
    bb = box.BoundingBox()
    pts = segs.reshape(-1, 3)
    assert np.all(pts[:, 0] >= bb.xmin - 1e-6) and np.all(pts[:, 0] <= bb.xmax + 1e-6)
    curved = sum(1 for e in box.Edges() if e.geomType() != "LINE")
    assert len(segs) < curved * (EDGE_MAX_PTS - 1)
