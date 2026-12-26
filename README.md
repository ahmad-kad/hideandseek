<p align="center"><img src="docs/images/banner.png" alt="Hide X Hunt" width="100%"></p>

# Hide X Hunt

A Jet Lag–style hide-and-seek game service for up to 16 players in 4 teams: a Python rules engine and server, a React web app in an autumn retro travel/cartography theme, simulated teams for solo testing, and Discord webhooks for team feeds. Local playtest build, v0.7.

> Unofficial fan project. Not affiliated with or endorsed by Jet Lag: The Game or its creators; card text is paraphrased.

Project page: https://ahmad-kad.github.io/hideandseek/

<table>
  <tr>
    <td width="50%"><img src="docs/images/screen-ask.png" alt="Ask panel with the question menu beside the carved map"><br><sub><b>Ask.</b> The question menu beside the live map; the outline is everywhere the hider can still be.</sub></td>
    <td width="50%"><img src="docs/images/screen-board.png" alt="Corkboard with the carved map, answers as sticky notes and a case file"><br><sub><b>Board.</b> The carved map, every answer as a sticky note, and the case file.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/screen-answer.png" alt="Hider answer panel with the frozen map's suggested answer"><br><sub><b>Answer.</b> The hider sees what the frozen map says and confirms or overrides it.</sub></td>
    <td><img src="docs/images/screen-cards.png" alt="Draw 3, keep 1 reward dialog with time bonus cards"><br><sub><b>Cards.</b> Answering pays a draw: time bonuses, powerups and curses.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/screen-home.png" alt="Home page for opening or joining a lobby"><br><sub><b>Lobbies.</b> Open a game or board one with a code; sandbox mode adds bots and a fast clock.</sub></td>
    <td><img src="docs/images/screen-leaderboard.png" alt="Leaderboard ranking teams by time hidden"><br><sub><b>Leaderboard.</b> Teams ranked by time hidden, with each round's result.</sub></td>
  </tr>
</table>

## A simulated game

One sandbox round on the San José map: four bot teams, car travel, clock at 30×. The possible area starts at the whole map and shrinks as the seekers ask, then a seeker reaches the hiding zone.

[![Simulated game on the San José map](docs/images/sim-poster.jpg)](docs/media/sim.mp4)

[Watch the clip](docs/media/sim.mp4) (25 seconds).

## Quick start

You need Python 3.11+ (Node is only needed if you change the web app; a built copy is included).

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m hideseek                   # serves http://localhost:8000
```

Open http://localhost:8000, enter your name, tick **Sandbox**, and **Open a lobby**.

### Run it in Docker

Docker keeps the game process off the rest of this computer. The container runs as an unprivileged user, its root filesystem is read-only, and the only writable places are the game database and the map volume.

```bash
python -m tools.docker_up
```

That copies `hideseek.db` and `.vapid.pem` into `.docker-data` the first time, then builds and starts the container. Guests open `http://<your-computer's-IP>:8000`. Map rebuilds, boundary uploads, and card-layer edits stay on this computer at http://127.0.0.1:8001. Port 8001 is published on localhost only.

Docker hides each caller's address, so the usual localhost check cannot tell the host from a guest. The host port is what replaces that check. Do not publish 8001 on the network, and do not point a tunnel at it. A tunnel should target port 8000.

Stop it with `docker compose down`. The database stays in `.docker-data`. `docker compose down -v` also deletes rebuilt maps.

### Maps included

| Map | What it is |
| --- | --- |
| **San José (real data)** · default | San José and the 9 cities around it (775 km²). 68 rail stations on VTA light rail, Caltrain and BART plus ~1,900 VTA bus stops, all with real timetables (official VTA and BART feeds, Caltrain mirror). US Census boundaries: 10 cities, 46 ZIP codes, 21 elementary and 9 high school districts, 371 census tracts, 2026 congressional and state districts. Bay shoreline, 41 lakes and reservoirs, named creeks and rivers, a 60 m elevation grid, and 3 airports. |
| **Caltrain corridor (real data)** | San Francisco to Gilroy. 30 real Caltrain stations with the real timetable (Caltrain GTFS, service to Jan 2027), real track shapes, 3 counties, 54 SF and San José neighbourhoods, and SFO/SJC/OAK. No elevation yet: rebuild it online with `--elevation` (below). |
| **Testville (demo)** | Fictional coastal city with synthetic terrain, so every feature (including the sea-level question) works offline. |
| **Silicon Valley** | Built on your machine (next section): VTA, Caltrain, BART, OSM places and boundaries, Census districts, elevation. |

Rebuild San José (needs gtfs.vta.org, bart.gov, tigerweb.geo.census.gov and s3.amazonaws.com):

```bash
python -m tools.make_san_jose --caltrain <caltrain-gtfs-dir> --vta vta.zip --bart bart.zip --airports airports.json
```

**Add the places (parks, libraries, hospitals, museums, peaks, landmarks, neighbourhoods…)** with one command. It keeps the transit, Census boundaries, water and elevation, and adds every place layer the questions and curses use. Parks, golf courses, campuses, zoos, hospitals and stadiums keep their outlines. It also checks that the true nearest place is always in the data:

```bash
python -m tools.add_osm_places san_jose
# if overpass-api.de doesn't answer from your network, name a mirror:
HIDESEEK_OVERPASS=https://overpass.kumi.systems/api/interpreter python -m tools.add_osm_places san_jose
```

It takes a few minutes (about 20 Overpass queries) and keeps the previous map as `san_jose.json.xz.bak`. It sticks to whichever mirror answers, backs off from ones that refuse, and splits a query the server finds too heavy into tiles. Then run `pytest tests/test_san_jose.py` to re-check carving with the new places.

Rebuild the Caltrain map from its source files (all public; see the top of `tools/make_caltrain.py` for where each comes from):

```bash
python -m tools.make_caltrain --gtfs <caltrain-gtfs-dir> --counties california-counties.geojson \
  --hoods san-francisco.geojson san-jose.geojson --airports airports.json [--elevation]
```

### Elevation and the sea-level question

Maps can carry a frozen elevation grid (`hideseek/maps/<id>.elev.npz`, ~60 m spacing) baked from AWS Terrain Tiles (open data). With it you get:

- **Measuring: Sea level**: "Compared to me, are you closer to or further from sea level?" Answered from the frozen grid; carving keeps the area at or below (or above) the seekers' height, widened by one grid cell so rounding can never rule out the hider. A ¼-mile zone that straddles the contour stays in play for either answer.
- **Elevation layer** (Layers menu): colour bands with hillshade from the grid, a legend and a live height readout under the cursor. On real maps it also shows live shaded relief from the terrain tiles when you are online.
- The seekers' own height in the question preview.

The Silicon Valley build bakes elevation automatically. If the terrain tiles can't be reached, the build still finishes, just without the sea-level question.

### Card maker: questions from any chain or kind of place

Lobby → **Card maker**. Pick a US chain (4,500 brands from the Name Suggestion Index, searchable offline), a kind of place (library, park, hospital, gas station, beach… 28 presets), or upload your own GeoJSON/CSV. Choose sources (OpenStreetMap, All the Places, Overture Maps, the IMLS library survey, your file) and press **Fetch, freeze and rate**. The app:

- merges the same place seen by several sources,
- widens the search until the true nearest one is in the data for every spot on the map,
- rates the matching, measuring and tentacles cards it would make (in bits of information, with a warning when a card would be useless),
- freezes the places beside the map, so they become question cards in the Ask menu.

Parks, campuses and other areas keep their outline: distance is to the edge, and standing inside counts as 0. During a game, **Ask → Best questions from here** ranks every question by how much it would narrow your map. Full design: [docs/PLACES.md](docs/PLACES.md).

All the Places is used from a downloaded weekly run: download `output.zip` from alltheplaces.xyz and start the server with `HIDESEEK_ATP_ZIP=/path/to/output.zip`. Overture needs `pip install duckdb`.

### Build the Silicon Valley map (once, needs internet)

In the lobby, open **Map** and press **Build map** on *Silicon Valley (VTA, Caltrain, BART)*, or run `python -m tools.build_map silicon_valley`. It takes a few minutes and pulls:

| Data | Source |
| --- | --- |
| Stations, lines, track shapes, timetables (rail and bus) | Official GTFS feeds: VTA `gtfs.vta.org/gtfs_vta.zip`, Caltrain (Trillium), BART `bart.gov/dev/schedules/google_transit.zip` |
| Counties, cities, neighbourhoods | OpenStreetMap (Overpass) |
| Congressional, state senate, state assembly districts | US Census TIGERweb (119th Congress, 2024 legislative) |
| Places: airports, parks, museums, libraries, hospitals, cinemas, zoos, golf, consulates, peaks, landmarks, bridges, restaurants by cuisine, stadiums, universities, places of worship | OpenStreetMap |
| Water and coastline | OpenStreetMap |
| Elevation grid | AWS Terrain Tiles (`s3.amazonaws.com/elevation-tiles-prod`, Terrarium) |

Everything is frozen into `hideseek/maps/silicon_valley.json.xz` (+ `.gtfs.sqlite` for timetables) and becomes the default map. Add any other boundary set, such as city council districts, from a GeoJSON file on the lobby's Map page.

### Play

1. **Teams**: board a line, press **Fill empty lines with bots**, then **Depart**.
2. **Sandbox** menu (top right): set the clock to 60×, **Skip hiding**, and **Play as** any player, or turn on God view.
3. The left rail holds every category: **Ask** / **Answer**, **Cards**, **Team/Hide**, **Draw**, **Curses**, **Journal**, **Results**. On phones it becomes a bottom bar.

Bots drive any team made up only of bots. A team with a human on it waits for the human.

### Who can host and who can join

The host computer has to stay on, with the game server listening on port 8000. Each player needs a browser, the address the host shares, a name, and the lobby code.

An SJSU account is not required. Anyone on the same Wi-Fi can open `http://<your-computer's-IP>:8000`. The Tailscale address only works for devices already on this SJSU tailnet, so it is the remote path for people who can sign in to that network. It is not a public internet address.

To let people outside SJSU play when they are not on the same Wi-Fi, use one of these:

- Invite them to a Tailscale network you control, then share that Tailscale address.
- Start an HTTPS tunnel, for example `cloudflared tunnel --url http://localhost:8000`, and share the `https://` link it prints. That link works for anyone who has it, and phones can use live GPS. Map rebuilds stay blocked for tunnel guests. A quick tunnel allows 200 requests in flight; 16 players fit, including one live connection each. Reload the game after a server update so the seat token is sent in the connection instead of the address.

Do not port-forward port 8000, and do not turn on Tailscale Funnel, unless you mean to publish the game.

### Playing with friends on the same network

Others open `http://<your-computer's-IP>:8000` and join with the lobby code. Phones can drop pins by tapping the map (honor system).

Share the lobby code yourself. The departures board does not publish codes, and a lobby id in the address bar cannot be used to join. Map rebuilds, boundary uploads, and card-layer edits only work from this computer (`http://127.0.0.1:8000`). Guests can create a lobby, join with a code, and play. Do not port-forward port 8000 to the public internet, and do not turn on Tailscale Funnel for this server. A Tailscale or same-Wi-Fi address is enough for friends. `/api/lobbies/<code>/export` needs the host's player token: `?token=...`.

**Live GPS needs HTTPS on phones** (browsers only allow location on secure pages). The easiest route is a tunnel such as `cloudflared tunnel --url http://localhost:8000`, then share the https link it prints. Keep the app open on one phone per team: phones throttle location when the screen locks.

### Playing from a phone over Tailscale

The game server listens on port 8000. A phone on the same Tailscale network can open the computer's Tailscale address. Start or reuse the server and print that address with:

```bash
python -m tools.host_game
```

Then, on the phone, connect Tailscale and open the printed `http://100.x.x.x:8000` address. The desktop window does the same thing:

```bash
cd desktop && npm install && npm start
```

Use **Phone** in the menu to copy the address. Electron runs on this computer. The phone uses Safari or Chrome.

This SJSU tailnet has MagicDNS and Tailscale Serve turned off, so the phone address is plain HTTP. Pins and the rest of the game work. Live GPS and lock-screen alerts still need HTTPS, which the tailnet admin has to enable before `tailscale serve` can publish an `https://….ts.net` address.

### Alerts and lock-screen notifications

With the app in front, new questions, answers, curses and deadlines play a tone and vibrate (Game menu, **Sound and alerts**). When it is in the background, the tab title counts what you missed. **Lock-screen alerts** (Game menu) adds Web Push for when the app is closed or the phone is locked. It needs HTTPS (the tunnel above). On iPhone and iPad (iOS 16.4 or later) it only works after **Share, Add to Home Screen**, opening the game from that icon. The server never pushes to a player whose app is in front. The signing key is created on first start as `.vapid.pem` next to the database. Keep it: a new key invalidates every subscription. Set `HIDESEEK_VAPID_KEY` to move it, and `HIDESEEK_VAPID_SUBJECT` to a `mailto:` contact.

## What's in the box

| Area | Status |
| --- | --- |
| Lobbies | Multiple concurrent lobbies, join codes, team draft, host settings, per-team approval of a settings+map+deck hash, ready check |
| Presets | Coalition (shared hunt), Shared pressure (one hider hand vs rival hunts), Three hunts (separate decks per seeker team) |
| Units | US or metric value sets (¼ mi vs 500 m radars and zones), per lobby |
| Map | Frozen snapshot is the only authority. Silicon Valley preset (OpenStreetMap, built on first run), demo city "Testville", any city via `tools/build_map.py` |
| Questions | Matching, measuring, radar (incl. custom), thermometer, tentacles, photo, by game size; repeat pricing; one open question per lock scope; overdue pause |
| Auto-answers | Computed from the frozen map and the hider's position; hider confirms or overrides (overrides are logged for audit) |
| Travel modes | Rail transit (the show), rail + bus (bus stops are stations), car and on foot (zone centred anywhere, station questions dropped) |
| Timetables | Separate page (lobby and in-game "Times"): departure board per station, stop list with first/last/frequency per line, any date |
| Boundary sets | County, city, neighbourhood, congressional, state senate, state assembly, plus uploaded GeoJSON; preview each on the map and choose which are in play (each adds matching + border-measuring questions) |
| Base maps | Atlas streets (recoloured vector tiles), standard OpenStreetMap tiles, or plain paper; each player picks |
| Previews | Pick any question and preview it from your spot or any point you tap: the map shows what each answer would leave, with zone counts |
| Drawing | Pin (with label), route, area, circle, sketch, measure, erase; shared with your team; any drawn area can be ruled out of your search |
| Carving | Radar, thermometer, matching (Voronoi / districts / lines), measuring, tentacles; hatched "terra incognita" on the map |
| Deck | 55 time bonuses, 21 powerups, 24 curses; profiles (budget, accessible, no tracking, urban core, winter); partial Expansion 1; curses the map can't support (Bridge Troll with no bridges, Water Weight with no water) are removed automatically |
| Powerups | Veto, randomize, duplicate, discard/draw, draw/expand, move |
| Curses | Casting costs enforced (discards, dice rolls, seeker distance in live mode, honor confirmation), blocking rule, timers, proof and accept |
| Location | Honor (pins) or live (browser GPS); live mode auto-detects the end game |
| Commit-reveal | Hider's station is hashed at the end of hiding and revealed after the round |
| Persistence | SQLite command log; lobbies are rebuilt by replay on restart; position updates that change nothing else keep one row per player (the log is ~20x smaller, and older logs compact on the next start); `/api/lobbies/<code>/export?token=<host token>` for bug reports |
| Notifications | In-app tones, vibration and an unread count; installable app (manifest + service worker) with Web Push for asks, curses and deadlines, sent only to players whose app is not in front |
| Discord | Webhooks: public announcements + one private feed per team (set in lobby → Discord webhooks) |
| Testing | Sandbox clock (1–120×), seat switching, god view, simulated teams, headless balance runs, 16 tests |

## Commands

```bash
pytest                                                   # 71 tests: engine, carving, replay, real maps (San José, Caltrain), elevation, card maker
python -m tools.simulate --preset three_hunts --games 20 # balance run, all bots
python -m tools.make_testville                           # regenerate the demo map
python -m tools.render_brand                             # README art from docs/brand/*.svg (needs rsvg-convert, fonttools, web/node_modules)
python -m tools.check_data                               # data freshness: snapshot age, when each timetable runs out
ruff check hideseek tools tests                          # lint (config in ruff.toml; `pre-commit install` runs it on commit)

# Build maps from OpenStreetMap (needs internet; review the output)
python -m tools.build_map silicon_valley
python -m tools.build_map --id lowerman --name "Lower Manhattan" \
  --bbox 40.700,-74.020,40.735,-73.970 --modes subway --networks "NYC Subway" --admin-levels 10 --admin-label neighbourhood
```

Web app development (hot reload, proxies to the Python server on :8000):

```bash
cd web && npm install && npm run dev      # http://localhost:5173
npm run build                             # writes web/dist, served by python -m hideseek
```

## Layout

```
hideseek/engine.py        rules engine: Game (setup, command dispatch, shared helpers), built from hideseek/rules/
hideseek/rules/           Game's parts: rounds and tick, positions, questions, powerups, curses, carving, previews; model.py holds settings and records
hideseek/geo.py           frozen snapshot, auto-answers, carving geometry, previews (shapely)
hideseek/osm_build.py     map builder: GTFS + OpenStreetMap + TIGERweb → frozen snapshot (presets incl. silicon_valley)
hideseek/gtfs.py          GTFS import and timetable queries
hideseek/views.py         what each player is allowed to see
hideseek/sim.py           simulated teams
hideseek/hub.py           lobbies in memory: virtual clock, replay at start, the game loop, per-player view pushes
hideseek/server.py        FastAPI routes + WebSocket endpoint
hideseek/discord_notify.py  Discord webhooks
hideseek/webpush.py       Web Push: VAPID signing, payload encryption, who gets notified
hideseek/data/            question catalog, card definitions, deck builder
hideseek/maps/            frozen map snapshots (<id>.json.xz), timetables (<id>.gtfs.sqlite), elevation (<id>.elev.npz)
tools/                  map builders, balance runner, artwork renderer
web/                    React + MapLibre app (theme in web/src/styles.css; game screen in Game.tsx + src/game/, its navigation state in src/screen.ts)
docs/brand/             artwork sources (SVG); rendered PNGs and screenshots live in docs/images/
```

## Automation

- **CI** (`.github/workflows/ci.yml`, every push and pull request): lint, the fast tests, the real-map carving tests, a server smoke test against `/api/health`, and a web type-check and build that fails if the committed `web/dist` is stale.
- **Data freshness** (`.github/workflows/data.yml`, Mondays): `tools/check_data.py` fails when a map's timetable ends within 21 days, so an expiring GTFS feed shows up before departure boards go empty.
- **Updates**: Dependabot opens grouped weekly pull requests for Python and web dependencies.
- **Storage**: map snapshots are xz-compressed JSON (the San José snapshot is 0.5 MB instead of 13 MB); timetables store each trip once (6 MB instead of 36 MB, upgraded in place on first open); the server ticks unwatched games every 15 s instead of every second and saves all clocks in one transaction.

## How carving is tested

`tests/test_real_map.py` checks every question on the real Caltrain map, in US and metric units:

- **Soundness**: for random hider spots inside station zones and seekers at real stations, the area kept for the true answer always contains the hider (6,160 checks per unit system, 0 failures).
- **Exclusivity**: for two-way questions, the hider is not inside the other answer's area. Matching, radar and thermometer: 0 overlaps. Measuring carves are padded by distance ÷ 150 so simplified lines and polygon circles stay on the safe side; that leaves a hider in both answers' areas in about 1% of cases, only right on the dividing line.
- **Full games** with bots on the real map (all three presets, and car mode) re-check that the hider is inside the carved area after every answer.
- Boundary sets that cover only part of the map (neighbourhoods exist only in SF and San José) treat "outside any" as its own area, so "same neighbourhood?" stays truthful in Palo Alto.

## Known gaps

- **Card text and costs** are paraphrased; casting costs follow a community adaptation and are marked `cost_verified: False` in `hideseek/data/cards.py`. Replace them with your physical cards. The time-bonus tiers, US radar/thermometer values, Move time limit and some deck counts also need checking.
- **Expansion 1** is only partly in (3 curses, 2 powerups); the rest need card text.
- **Discord** is webhook notifications only. Slash commands, buttons and Discord sign-in are the next step (the server API is ready for a discord.py adapter).
- Restaurants-by-cuisine and bridges are stored for card rulings, but Distant Cuisine and Bridge Troll still rely on players confirming the cost.
- Bus mode on Silicon Valley adds ~3,000 stops; expect slower previews.
- **Seeker race** preset, game hours/rest periods, the photo upload itself, and the seeker challenge deck are not built yet.
- **County lines on the Caltrain map are about 200 m precise** (LA Times boundaries via Code for America). Fine for "same county?" except right at a border; the Silicon Valley build uses precise OSM boundaries. The Caltrain map has no places beyond airports and no districts, because those sources weren't reachable from my build environment.
- **The Silicon Valley builder has only been tested against synthetic GTFS, OpenStreetMap and TIGERweb data** (my build environment couldn't reach Overpass). If a build fails or a line looks wrong, send me the build log from the Map page. Street tiles need internet; offline, real maps show only the frozen layers.
- Bot seekers "search" in the end game using the true hider spot, so simulated end games run short.
