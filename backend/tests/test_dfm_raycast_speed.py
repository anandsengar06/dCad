"""The grid-accelerated axis ray cast (dfm/geometry.py axis_first_hits) gives exactly the distances of the brute-force ray cast
(first_hits) on every ray: same hits, same misses, bit-identical floats (docs/PERFORMANCE.md, speed-up before v0.6.0)."""
import numpy as np
import trimesh

from dronecad.dfm.geometry import axis_first_hits, first_hits, stratified_points


def _meshes():
    box = trimesh.creation.box((40.0, 12.0, 3.0))
    tube = trimesh.creation.annulus(r_min=8.0, r_max=11.0, height=30.0, sections=40)     # a hollow part: rays cross two walls
    sph = trimesh.creation.icosphere(subdivisions=4, radius=17.0)
    cyl = trimesh.creation.cylinder(radius=6.0, height=50.0, sections=48)
    cyl.apply_transform(trimesh.transformations.rotation_matrix(0.4, [1, 1, 0]))
    return [box, tube, sph, cyl]


def test_axis_ray_cast_is_bit_identical_to_brute_force():
    for m in _meshes():
        pts, _ = stratified_points(m, 700)
        pts = np.vstack([pts, m.bounds[0] - 1.0, m.bounds[1] + 1.0])          # two rays outside the grid
        for k in range(3):
            for sgn in (1.0, -1.0):
                d = np.zeros(3)
                d[k] = sgn
                ref = first_hits(pts, np.tile(d, (len(pts), 1)), m.triangles, 1e-6, 400_000)
                for chunk in (400_000, 997):                                   # tiny blocks: the block split must not change anything
                    got = axis_first_hits(pts, k, sgn, m.triangles, 1e-6, chunk)
                    assert np.array_equal(got, ref), (k, sgn, chunk)
                assert np.isfinite(ref).any()


def test_empty_inputs():
    m = trimesh.creation.box((1.0, 1.0, 1.0))
    assert axis_first_hits(np.zeros((0, 3)), 2, 1.0, m.triangles, 0.0, 1000).shape == (0,)
    assert np.isinf(axis_first_hits(np.zeros((2, 3)), 2, 1.0, m.triangles[:0], 0.0, 1000)).all()
