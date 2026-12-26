from collections import Counter

import pytest
from shapely.geometry import box, mapping

from hideseek.geo import load_map, map_exists, read_map
from tools.admin_tidy import identity, overlaps, tidy_level

MAPS = [m for m in ("testville", "caltrain", "san_jose") if map_exists(m)]


@pytest.mark.parametrize("map_id", MAPS)
def test_boundary_sets_are_a_partition(map_id):
    """'Same X as me?' is only answerable if every point is in at most one X."""
    for level, regions in read_map(map_id).get("admin", {}).items():
        assert not overlaps(regions), (level, overlaps(regions)[:3])
        dup = [k for k, n in Counter(identity(level, r["name"]) for r in regions).items() if n > 1]
        assert not dup, (level, dup)


def test_tidy_merges_copies_and_trims_overlap():
    regions = [
        {"id": "c1", "name": "Congressional District 19", "polygon": mapping(box(0, 0, 0.01, 0.01))},
        {"id": "c2", "name": "Congressional District 18", "polygon": mapping(box(0.009, 0, 0.02, 0.01))},
        {"id": "pa1", "name": "19", "polygon": mapping(box(0, 0.0095, 0.01, 0.02))},
    ]
    out = tidy_level("congressional", regions)
    assert [r["id"] for r in out] == ["c1", "c2"]
    assert out[0]["name"] == "Congressional District 19"
    assert not overlaps(out)


@pytest.mark.skipif("san_jose" not in MAPS, reason="San Jose map not built")
def test_seam_point_is_in_one_tract():
    """Soak seed 57: a hider in the Palo Alto seam strip was in two tracts, so 'No' carved them out."""
    snap = load_map("san_jose")
    hider = snap.pt(-121.95704501497403, 37.392354921922156)
    seeker = snap.pt(-121.961348, 37.393884)
    h_id, _, _ = snap.admin_at("tract", hider)
    s_id, _, s_poly = snap.admin_at("tract", seeker)
    if h_id == s_id:
        assert s_poly.distance(hider) == 0
    else:
        assert s_poly.buffer(-1).distance(hider) > 0
