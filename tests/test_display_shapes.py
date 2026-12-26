from shapely.geometry import MultiPolygon, Polygon, box

from hideseek.geo import DISPLAY_MIN_HOLE_M2, DISPLAY_MIN_PART_M2, _display_shape


def _square(x, y, side):
    return box(x, y, x + side, y + side)


def test_drops_slivers_and_pinholes_but_keeps_real_ones():
    big_hole = _square(1000, 1000, 1000)                 # 1 km2: a real county pocket
    pin_hole = _square(3000, 3000, 100)                  # 0.01 km2
    city = Polygon(_square(0, 0, 5000).exterior, [big_hole.exterior.coords, pin_hole.exterior.coords])
    sliver = _square(6000, 0, 50)                        # 0.0025 km2 clipping scrap
    annex = _square(8000, 0, 400)                        # 0.16 km2 detached part
    g = _display_shape(MultiPolygon([city, sliver, annex]))
    parts = list(getattr(g, "geoms", [g]))
    assert len(parts) == 2
    assert sum(len(p.interiors) for p in parts) == 1
    assert sliver.area < DISPLAY_MIN_PART_M2 < annex.area
    assert pin_hole.area < DISPLAY_MIN_HOLE_M2 < big_hole.area


def test_a_region_reduced_to_a_scrap_still_shows():
    scrap = _square(0, 0, 20)
    assert _display_shape(scrap).equals(scrap)
