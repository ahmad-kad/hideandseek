"""Source adapters: each turns one open dataset into normalised place features.

A feature is {"name", "lon", "lat", "src", "addr"?, "geom"?} where `geom` (GeoJSON, lon/lat) is
present for areas (parks, campuses) and lon/lat is then a point inside it. `src` names the record
in its source ("osm:w123", "atp:in_n_out:456", "overture:<id>", "imls:<FSCSKEY-FSCS_SEQ>").

All network access goes through callables passed in, so every adapter is testable offline.

| Adapter   | Data (USA)                                     | License                        |
| osm       | OpenStreetMap via Overpass                     | ODbL (attribute OSM)           |
| atp       | All the Places weekly run (brand store pages)  | CC0                            |
| overture  | Overture Maps places (GeoParquet via DuckDB)   | CDLA-Permissive-2.0 / Apache   |
| imls      | IMLS Public Libraries Survey outlet file (CSV) | public domain (US government)  |
| file      | any GeoJSON or CSV you supply                  | yours                          |
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path
from typing import Callable

from shapely.geometry import LineString, mapping, shape
from shapely.ops import polygonize, unary_union

from . import catalog

LICENSES = {"osm": "ODbL 1.0, © OpenStreetMap contributors", "atp": "CC0 1.0 (All the Places)",
            "overture": "CDLA-Permissive-2.0 / Apache-2.0 (Overture Maps)", "imls": "Public domain (IMLS PLS)",
            "file": "as supplied", "census": "Public domain (US Census Bureau TIGERweb)"}
OVERTURE_RELEASE = "2026-11-18.0"


def _in(b, lon, lat):
    s, w, n, e = b
    return s <= lat <= n and w <= lon <= e


# ---------------------------------------------------------------- OpenStreetMap (Overpass)
def osm_query(spec: dict, bbox: list[float]) -> str:
    s, w, n, e = bbox
    area = catalog.describe(spec)["area"]
    parts = "".join(f"nwr{f}({s},{w},{n},{e});" for f in catalog.osm_filters(spec))
    return f"[out:json][timeout:180];({parts});out {'geom' if area else 'center'} tags;"


def from_overpass(data: dict, area: bool) -> list[dict]:
    out = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        name = tags.get("name") or tags.get("brand") or tags.get("operator") or f"{el['type'][0]}{el['id']}"
        addr = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street"), tags.get("addr:city")) if x) or None
        f = {"name": name, "src": f"osm:{el['type'][0]}{el['id']}", "addr": addr}
        geom = None
        if area and el["type"] == "way" and len(el.get("geometry", [])) >= 4:
            ring = [(p["lon"], p["lat"]) for p in el["geometry"]]
            if ring[0] == ring[-1]:
                geom = shape({"type": "Polygon", "coordinates": [ring]}).buffer(0)
        elif area and el["type"] == "relation":
            segs = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]]) for m in el.get("members", [])
                    if m.get("type") == "way" and len(m.get("geometry") or []) >= 2 and m.get("role") in ("outer", "")]
            polys = list(polygonize(unary_union(segs))) if segs else []
            geom = unary_union(polys).buffer(0) if polys else None
        if geom is not None and not geom.is_empty:
            rp = geom.representative_point()
            f.update(lon=rp.x, lat=rp.y, geom=mapping(geom))
        elif "lat" in el:
            f.update(lon=el["lon"], lat=el["lat"])
        elif "center" in el:
            f.update(lon=el["center"]["lon"], lat=el["center"]["lat"])
        elif el.get("geometry"):
            pts = [(p["lon"], p["lat"]) for p in el["geometry"] if p]
            f.update(lon=sum(p[0] for p in pts) / len(pts), lat=sum(p[1] for p in pts) / len(pts))
        elif el.get("bounds"):
            b = el["bounds"]
            f.update(lon=(b["minlon"] + b["maxlon"]) / 2, lat=(b["minlat"] + b["maxlat"]) / 2)
        else:
            continue
        out.append(f)
    return out


def fetch_osm(spec: dict, bbox: list[float], overpass: Callable[[str], dict]) -> list[dict]:
    return from_overpass(overpass(osm_query(spec, bbox)), catalog.describe(spec)["area"])


# ---------------------------------------------------------------- All the Places
def atp_members(zf: zipfile.ZipFile, wikidata: str, index: dict | None = None) -> list[str]:
    """Spider files in an ATP output.zip that carry this brand. `index` (wikidata -> files) skips the scan."""
    if index is not None:
        return index.get(wikidata, [])
    hits = []
    for name in zf.namelist():
        if not name.endswith(".geojson"):
            continue
        with zf.open(name) as fh:
            head = fh.read(200_000).decode("utf-8", "ignore")
        if f'"brand:wikidata": "{wikidata}"' in head or f'"brand:wikidata":"{wikidata}"' in head:
            hits.append(name)
    return hits


def atp_index(zf: zipfile.ZipFile) -> dict:
    """wikidata -> [spider files], built once per ATP run (reads only the start of each file)."""
    import re
    idx: dict[str, list[str]] = {}
    pat = re.compile(r'"brand:wikidata":\s*"(Q\d+)"')
    for name in zf.namelist():
        if name.endswith(".geojson"):
            with zf.open(name) as fh:
                for q in set(pat.findall(fh.read(200_000).decode("utf-8", "ignore"))):
                    idx.setdefault(q, []).append(name)
    return idx


def from_atp_geojson(gj: dict, wikidata: str | None, bbox: list[float]) -> list[dict]:
    out = []
    for i, ft in enumerate(gj.get("features", [])):
        p, g = ft.get("properties") or {}, ft.get("geometry")
        if not g or g.get("type") != "Point":
            continue
        if wikidata and p.get("brand:wikidata") not in (wikidata, None):
            continue
        lon, lat = g["coordinates"][:2]
        if not _in(bbox, lon, lat):
            continue
        addr = p.get("addr:full") or " ".join(x for x in (p.get("addr:street_address"), p.get("addr:city")) if x) or None
        out.append({"name": p.get("name") or p.get("brand") or "?", "lon": lon, "lat": lat, "addr": addr,
                    "src": f"atp:{p.get('@spider', '?')}:{p.get('ref', ft.get('id', i))}"})
    return out


def fetch_atp(spec: dict, bbox: list[float], path: Path, index: dict | None = None) -> list[dict]:
    """`path`: an ATP output.zip (weekly run) or one spider's .geojson file."""
    qid = spec.get("wikidata")
    if str(path).endswith(".geojson"):
        return from_atp_geojson(json.loads(Path(path).read_text()), qid, bbox)
    out = []
    with zipfile.ZipFile(path) as zf:
        for name in atp_members(zf, qid, index):
            with zf.open(name) as fh:
                out += from_atp_geojson(json.load(fh), qid, bbox)
    return out


# ---------------------------------------------------------------- Overture Maps (DuckDB)
def overture_sql(spec: dict, bbox: list[float], source: str) -> tuple[str, list]:
    s, w, n, e = bbox
    where, params = [], []
    if spec["type"] == "brand":
        where.append("brand.wikidata = ?")
        params.append(spec["wikidata"])
    elif spec.get("overture_category"):
        where.append("basic_category = ?")
        params.append(spec["overture_category"])
    else:
        raise ValueError("Overture needs a brand or an overture_category")
    sql = f"""
      SELECT id, names.primary AS name, (bbox.xmin + bbox.xmax) / 2 AS lon, (bbox.ymin + bbox.ymax) / 2 AS lat,
             addresses[1].freeform AS addr, confidence
      FROM read_parquet('{source}', hive_partitioning=1)
      WHERE bbox.xmin BETWEEN ? AND ? AND bbox.ymin BETWEEN ? AND ? AND ({' AND '.join(where)})
        AND coalesce(confidence, 1) >= ?"""
    return sql, [w, e, s, n, *params, spec.get("min_confidence", 0.6)]


def fetch_overture(spec: dict, bbox: list[float], source: str | None = None) -> list[dict]:
    """source: a local GeoParquet path/glob, or default the public S3 release (needs network)."""
    import duckdb

    con = duckdb.connect()   # place points are read from their bbox, so no spatial extension is needed
    if source is None:
        con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
        source = f"s3://overturemaps-us-west-2/release/{OVERTURE_RELEASE}/theme=places/type=place/*"
    sql, params = overture_sql(spec, bbox, source)
    rows = con.execute(sql, params).fetchall()
    return [{"name": r[1] or spec.get("name", "?"), "lon": r[2], "lat": r[3], "addr": r[4], "src": f"overture:{r[0]}"}
            for r in rows]


# ---------------------------------------------------------------- IMLS public libraries
def fetch_imls(bbox: list[float], csv_text: str) -> list[dict]:
    """IMLS Public Libraries Survey *outlet* file. Central libraries and branches only
    (bookmobiles and books-by-mail have no fixed place)."""
    out = []
    rows = csv.DictReader(io.StringIO(csv_text))
    for r in rows:
        r = {k.strip().upper(): (v or "").strip() for k, v in r.items() if k}
        if r.get("C_OUT_TY") and r["C_OUT_TY"] not in ("CE", "BR"):
            continue
        try:
            lat, lon = float(r["LATITUDE"]), float(r["LONGITUD"])
        except (KeyError, ValueError):
            continue
        if not _in(bbox, lon, lat):
            continue
        addr = ", ".join(x for x in (r.get("ADDRESS"), r.get("CITY"), r.get("STABR")) if x) or None
        key = "-".join(x for x in (r.get("FSCSKEY"), r.get("FSCS_SEQ")) if x) or f"{lat},{lon}"
        out.append({"name": r.get("LIBNAME", "Library").title(), "lon": lon, "lat": lat, "addr": addr, "src": f"imls:{key}"})
    return out


# ---------------------------------------------------------------- US Census (TIGERweb special land use)
CENSUS_ABBR = {"Univ": "University", "Colg": "College", "Schl": "School", "Inst": "Institute", "Cmnty": "Community",
               "Natl": "National", "Ctr": "Center", "Acad": "Academy", "Sem": "Seminary"}


def census_name(n: str) -> str:
    """TIGER abbreviates words in names ('San Jose State Univ'); spell them out."""
    import re
    return re.sub(r"\b(" + "|".join(CENSUS_ABBR) + r")\b", lambda m: CENSUS_ABBR[m.group(1)], n)


def fetch_census(spec: dict, bbox: list[float], get=None) -> list[dict]:
    """Colleges and universities, national park units or military installations as areas."""
    from .. import census
    kind = catalog.CATEGORIES[spec["preset"]].get("census") if spec.get("type") == "category" else spec.get("census")
    if not kind:
        raise ValueError("The Census has no layer for this kind of place")
    feats = census.query(kind, bbox, **({"get": get} if get else {}))
    out = []
    for ft in feats:
        g = shape(ft["geometry"]).buffer(0) if ft.get("geometry") else None
        if g is None or g.is_empty:
            continue
        p = ft.get("properties") or {}
        rp = g.representative_point()
        out.append({"name": census_name(p.get("FULLNAME") or p.get("NAME") or p.get("BASENAME") or "?"), "lon": rp.x, "lat": rp.y,
                    "geom": mapping(g), "src": f"census:{p.get('GEOID') or p.get('AREAID') or p.get('OBJECTID')}"})
    return out


# ---------------------------------------------------------------- any file
LAT_COLS, LON_COLS, NAME_COLS = ("lat", "latitude", "y"), ("lon", "lng", "long", "longitude", "longitud", "x"), ("name", "title", "libname", "label")


def fetch_file(bbox: list[float], text: str, filename: str, name_field: str | None = None) -> list[dict]:
    out = []
    if filename.lower().endswith((".geojson", ".json")):
        gj = json.loads(text)
        feats = gj["features"] if gj.get("type") == "FeatureCollection" else [gj]
        for i, ft in enumerate(feats):
            g = shape(ft["geometry"]) if ft.get("geometry") else None
            if g is None or g.is_empty:
                continue
            props = ft.get("properties") or {}
            name = str(props.get(name_field) if name_field else next((props[k] for k in props if k.lower() in NAME_COLS), f"place {i + 1}"))
            f = {"name": name, "src": f"file:{i}"}
            if g.geom_type in ("Polygon", "MultiPolygon"):
                rp = g.representative_point()
                f.update(lon=rp.x, lat=rp.y, geom=mapping(g.buffer(0)))
            else:
                c = g.centroid
                f.update(lon=c.x, lat=c.y)
            if _in(bbox, f["lon"], f["lat"]) or ("geom" in f and shape(f["geom"]).intersects(
                    shape({"type": "Polygon", "coordinates": [[(bbox[1], bbox[0]), (bbox[3], bbox[0]), (bbox[3], bbox[2]), (bbox[1], bbox[2]), (bbox[1], bbox[0])]]}))):
                out.append(f)
        return out
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return out
    cols = {c.lower().strip(): c for c in rows[0] if c}
    la = next((cols[c] for c in LAT_COLS if c in cols), None)
    lo = next((cols[c] for c in LON_COLS if c in cols), None)
    nm = cols.get(name_field.lower()) if name_field else next((cols[c] for c in NAME_COLS if c in cols), None)
    if not la or not lo:
        raise ValueError(f"CSV needs latitude and longitude columns (found: {', '.join(rows[0])})")
    for i, r in enumerate(rows):
        try:
            lat, lon = float(r[la]), float(r[lo])
        except (TypeError, ValueError):
            continue
        if _in(bbox, lon, lat):
            out.append({"name": (r.get(nm) if nm else None) or f"place {i + 1}", "lon": lon, "lat": lat, "src": f"file:{i}"})
    return out
