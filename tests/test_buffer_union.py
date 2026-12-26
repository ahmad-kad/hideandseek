import json
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import box

from hideseek.geo import PARALLEL_MIN_PARTS, buffer_union, clip_rect

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE = json.loads((FIXTURES / "union_hole_2029.json").read_text())


def _case():
    parts = np.array(shapely.from_wkb(FIXTURE["parts_wkb"]), dtype=object)
    return parts, FIXTURE["r"], shapely.Point(*FIXTURE["hider"])


def test_union_keeps_the_hole_a_ring_of_buffers_leaves():
    """A 'further' answer subtracts this union: a filled hole would carve out a hider 667 m from any border."""
    parts, r, hider = _case()
    assert len(parts) >= PARALLEL_MIN_PARTS          # the chunked path, where the hole was lost
    assert min(shapely.distance(parts, hider)) > r
    assert not buffer_union(parts, r).covers(hider)


def test_union_matches_its_parts_at_sample_points():
    parts, r, _ = _case()
    bufs = shapely.buffer(parts, r, quad_segs=16)
    u = buffer_union(parts, r)
    x0, y0, x1, y1 = shapely.total_bounds(bufs)
    rng = np.random.default_rng(1)
    pts = shapely.points(rng.uniform(x0, x1, 2000), rng.uniform(y0, y1, 2000))
    inside = shapely.covers(bufs[:, None], pts[None, :]).any(axis=0)
    near = (np.abs(shapely.distance(u.boundary, pts)) < 0.05)
    assert ((shapely.covers(u, pts) == inside) | near).all()


def test_clip_survives_a_zero_area_sliver():
    """GEOS's rectangle clip throws on this; an answer that hit it left the question unanswerable."""
    f = json.loads((FIXTURES / "clip_rect_485.json").read_text())
    sliver = shapely.from_wkb(f["geom_wkb"])
    try:
        shapely.clip_by_rect(sliver, *f["box"])
        raw_ok = True
    except shapely.errors.GEOSException:
        raw_ok = False
    assert not raw_ok or shapely.geos_version >= (3, 12, 0)   # the fixture still reproduces on this GEOS
    out = clip_rect(sliver, *f["box"])
    assert out.area < 1e-6


def test_clip_returns_a_valid_shape():
    """GEOS's rectangle clip turns this valid border-buffer piece into a self-crossing ring; carving
    the full shape away then removed the hider's side (soak seed 14546)."""
    f = json.loads((FIXTURES / "clip_rect_14546.json").read_text())
    piece = shapely.from_wkb(f["geom_wkb"])
    assert piece.is_valid
    assert not shapely.clip_by_rect(piece, *f["box"]).is_valid or shapely.geos_version >= (3, 12, 0)
    out = clip_rect(piece, *f["box"])
    assert out.is_valid
    assert abs(out.area - piece.intersection(box(*f["box"])).area) < 1.0
