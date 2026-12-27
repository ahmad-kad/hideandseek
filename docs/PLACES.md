# Card maker: place data pipeline and question logic (USA)

Turn any chain ("In-N-Out", "McDonald's"), kind of place ("library", "park") or your own list into
question cards, with answers that the app can compute and carve from frozen data.

```
 Lobby → Card maker
   │  pick: brand (NSI catalog, offline) │ category preset │ your file
   ▼
 POST /api/maps/{map}/layers  ──►  background job (poll /layers/jobs/{key})
   │
   ├─ 1 resolve    spec → key, wording ("In-N-Out Burger" / "In-N-Out Burger locations"), point or area
   ├─ 2 fetch      each chosen source over the map's box + margin (start 15 km)
   │                 osm       Overpass: brand:wikidata=Q…, or brand/name + amenity; category tag filters
   │                 atp       All the Places weekly run (output.zip, indexed by brand:wikidata once)
   │                 overture  Overture places GeoParquet via DuckDB: brand.wikidata or basic_category
   │                 imls      IMLS Public Libraries Survey outlet CSV (central + branch outlets)
   │                 file      any GeoJSON / CSV with lat/lon
   ├─ 3 normalise  {name, lon, lat, addr?, geom? (areas), src}
   ├─ 4 conflate   same place from several sources (≤ 80 m, or inside the same area) → one feature,
   │               first-listed source wins name and shape, every source's record id kept
   ├─ 5 coverage   for a grid over the play area: nearest fetched place < distance to the edge of the
   │               fetched box? If not, widen the margin (×2, or to 1.25 × the farthest nearest) and
   │               refetch, up to 150 km. "Nearest McDonald's" is only right if the true one was fetched.
   ├─ 6 rate       expected information of matching / measuring / tentacles over the hiding area,
   │               from ~14 spread-out station spots (see "Ratings")
   └─ 7 freeze     sorted, rounded features + provenance + coverage + ratings
                   → maps/{map}.layers.json (beside the frozen map; merged in on load)
   ▼
 Catalog: matching.{key}, measuring.{key}, tentacles.{key} (per-layer toggles, per-game "In play")
```

## Sources (USA)

| Source | What it's best at | License | How it's reached |
| --- | --- | --- | --- |
| Name Suggestion Index | The brand list itself: 4,500 US chains with Wikidata ids and OSM tags | BSD-3 | Shipped in `hideseek/data/brands_us.json` (`tools/make_brand_catalog.py`) |
| OpenStreetMap | Categories everywhere; most chains | ODbL, attribute OSM | Overpass API |
| All the Places | Chains, straight from each brand's store locator | CC0 | Download a weekly `output.zip`, set `HIDESEEK_ATP_ZIP` |
| Overture Maps places | Broad coverage, brand Wikidata ids, `basic_category` | CDLA-Permissive-2.0 / Apache-2.0 | DuckDB over the public S3 GeoParquet (`OVERTURE_RELEASE` in `sources.py`) |
| IMLS Public Libraries Survey | Every US public library outlet | Public domain | Attach the outlet CSV |
| Your file | Anything else (boba shops, council offices, the HIFLD archive) | Yours | Upload GeoJSON or CSV |

Using two sources for a brand (All the Places + OSM) is the recommended setup: each fills the
other's gaps, and the layer reports how many places were confirmed by both.

## Question logic

**The canonical "nearest".** Answers and carving use one rule, so they can never disagree:

* standing inside an area place (a park, a campus) → that place (lowest index if areas overlap);
* otherwise the place with the nearest *sample*: a point place is its own sample, an area is
  sampled every 25 m along its outline, so its distance is within 12.5 m of the true edge.

`Snapshot.cells(layer, subset)` builds the exact region where each place is the canonical nearest
(Voronoi of the samples, dissolved per place, with area interiors given to their owner). The cells
partition the world, which the tests check, so carving can never rule out the hider.

| Card | Answer | Carve |
| --- | --- | --- |
| Matching: "Is your nearest X the same as mine?" | canonical nearest of hider vs seekers | yes → keep the seekers' place's cell; no → remove it |
| Measuring: "closer to or further from an X?" | exact distance to the nearest X (0 inside an area) | keep / remove the buffer at the seekers' distance, padded by d/150 to stay sound. If the seekers stand at or inside one, "closer" is impossible and "further" rules nothing out |
| Tentacles: "Of all the X within R of me, which are you closest to?" | out of reach, or the hider's canonical nearest among the X within R of the seekers | that place's cell (among the in-reach places only) ∩ the circle |

**Coverage.** A layer is marked complete when, for every sampled spot, the nearest fetched place is
nearer than the edge of the fetched box. Incomplete layers are flagged and still usable.

**Ratings.** For a question asked from a seeker spot, each answer keeps a share p_i of the hiding
area; the answer is worth H = −Σ p_i log2 p_i bits (1 bit halves it, whichever way it goes).
Averaged over spread-out stations: ≥ 0.6 great, ≥ 0.3 OK, ≥ 0.1 weak, else useless (tentacles
scaled by 1.6). A layer with one place inside the map makes matching useless (always "yes"), so
that card starts switched off; tentacles start on only if most stations have 2+ within reach.

**Question advisor.** In a game, Ask → *Best questions from here* runs the same calculation on
the team's own carved map from their position, ranks every question by expected bits, and shows
the split. It uses only public information, never the hider's position.

**Games are pinned.** A game copies the map when it starts, so adding, refreshing or deleting a
layer never changes a game in progress.

## Ideas not built yet

* Casting costs that use layers ("cast only within ¼ mi of a library"), checked from GPS.
* Scheduled refresh: re-run a layer's sources weekly and show what changed.
* Isochrone and street-network distance (OSRM/Valhalla) for "closer by walking" house rules.
