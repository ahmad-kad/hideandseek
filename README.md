<p align="center"><img src="docs/images/banner.webp" alt="Hide X Hunt" width="100%"></p>

# Hide X Hunt

A Jet Lag–style hide-and-seek game service for up to 16 players in 4 teams: a Python rules engine and server, a React web app in an autumn retro travel/cartography theme, simulated teams for solo testing, and Discord webhooks for team feeds. Local playtest build, v0.7.

> Unofficial fan project. Not affiliated with or endorsed by Jet Lag: The Game or its creators; card text is paraphrased.

Project page: https://ahmad-kad.github.io/hideandseek/

<table>
  <tr>
    <td width="50%"><img src="docs/images/screen-ask.webp" alt="Ask panel with the question menu beside the carved map"><br><sub><b>Ask.</b> The question menu beside the live map; the outline is everywhere the hider can still be.</sub></td>
    <td width="50%"><img src="docs/images/screen-board.webp" alt="Corkboard with the carved map, answers as sticky notes and a case file"><br><sub><b>Board.</b> The carved map, every answer as a sticky note, and the case file.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/screen-answer.webp" alt="Hider answer panel with the frozen map's suggested answer"><br><sub><b>Answer.</b> The hider sees what the frozen map says and confirms or overrides it.</sub></td>
    <td><img src="docs/images/screen-cards.webp" alt="Draw 3, keep 1 reward dialog with time bonus cards"><br><sub><b>Cards.</b> Answering pays a draw: time bonuses, powerups and curses.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/screen-home.webp" alt="Home page for opening or joining a lobby"><br><sub><b>Lobbies.</b> Open a game or board one with a code; sandbox mode adds bots and a fast clock.</sub></td>
    <td><img src="docs/images/screen-leaderboard.webp" alt="Leaderboard ranking teams by time hidden"><br><sub><b>Leaderboard.</b> Teams ranked by time hidden, with each round's result.</sub></td>
  </tr>
</table>

## A simulated game

One sandbox round on the San José map: four bot teams, car travel, clock at 30×. The possible area starts at the whole map and shrinks as the seekers ask, then a seeker reaches the hiding zone.

[![Simulated game on the San José map](docs/images/sim-poster.jpg)](docs/media/sim.mp4)

[Watch the clip](docs/media/sim.mp4) (25 seconds).

## Quick start

One computer runs the game. Everyone else just opens a link on their phone: nothing to install.

1. **[Download the game](https://github.com/ahmad-kad/hideandseek/archive/refs/heads/main.zip)** and open the ZIP. On Windows, right-click it and choose **Extract All** first.
2. In the folder, double-click **Start on Mac** or **Start on Windows**. The first time takes a few minutes. If Python is missing, it shows you how to get it (free).
3. The game opens in your browser. Type your name, then:
   - **Practice alone** drops you into a short game that tells you what to do at each step. Start here.
   - **With friends** gives you a link and a square code to scan. Friends type a name and they're in.

Keep the small black window open while you play. Your games are saved, so you can close it and carry on another day.

**If your computer blocks it the first time**, that's because the file came from the internet, not from an app store:

- **Mac**: click **Done**, open **System Settings → Privacy & Security**, scroll down and click **Open Anyway**.
- **Windows**: click **More info**, then **Run anyway**. If a firewall box appears, click **Allow** so friends on your Wi-Fi can join.

On Linux, or if you prefer a terminal (needs Python 3.11+):

```bash
python3 start.py                   # Windows: py start.py
python3 start.py --share           # also make the link that works from anywhere
```

### Finding your way around

A blue strip on the game screen says what to do next; **Menu → How to play** has the rules. The left rail (a bottom bar on phones) holds **Ask** / **Answer**, **Cards**, **Team/Hide**, **Curses**, **Journal** and **Results**.

To set up your own practice, choose **Practice alone → Set up my own practice**: join a team, press **Fill empty teams with bots**, then **Start game**. The **Sandbox** menu (top right) changes the clock speed, skips the hiding period, and lets you play as anyone.

### Ready-made games

`hideseek/data/game_configs.json` holds the games on the home page: show rules, car day, Caltrain run, short walk and offline practice. To add your own, copy an entry and change its `settings`; any key from `default_settings` in `hideseek/rules/model.py` works, and `pytest tests/test_game_configs.py` checks that it opens and starts.

### Docker

```bash
python -m tools.docker_up            # stop with: docker compose down   (-v also deletes rebuilt maps)
```

The container runs as an unprivileged user on a read-only filesystem; only the database (`.docker-data`, seeded from your `hideseek.db` the first time) and the map volume are writable. Guests use port 8000. Map edits work only at http://127.0.0.1:8001, which is published on localhost only: never expose it or point a tunnel at it.

## Playing with friends

**Taking it outdoors?** Follow the [field-test guide](docs/FIELD_TEST.md) first: it has not been tried on real phones yet.

Keep the host computer plugged in, online, and a laptop's lid open; the game stops it from dozing off. **Invite friends** in the game shows the link and QR code for each way in:

| Where they are | What to do |
| --- | --- |
| Same Wi-Fi | Nothing extra |
| Anywhere | Press **Let friends join from anywhere**. It makes a free https link through [Cloudflare](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/), no account needed, and downloads their tool the first time. The link changes each time you restart, and allows 200 requests in flight, enough for 16 players |
| Your Tailscale network | Tailscale running on both devices |
| Your own domain or proxy | Set `HIDESEEK_PUBLIC_URL` to its address |

If friends on the same Wi-Fi can't connect, allow Python through this computer's firewall, or use the anywhere link. If another program uses port 8000, the next free one is picked; set `PORT` to choose it yourself.

- **Live GPS and lock-screen alerts need HTTPS**, so use the anywhere link (or `tailscale serve`, if your network allows it). Over plain HTTP, players drop pins on the map. Keep the app open on one phone per team: the game keeps that screen on, but phones stop sharing location once locked. It says so when your position is out of date.
- **Lock-screen alerts** (Game menu) work on iPhone and iPad (iOS 16.4+) only after **Share, Add to Home Screen**. The server never pushes to a player whose app is in front.
- **Desktop window**: `cd desktop && npm install && npm start`. Its **Phone** menu copies the phone address.
- Do not port-forward port 8000 or turn on Tailscale Funnel unless you mean to publish the game.

### What guests can and can't do

Guests can open a lobby, join with a code, and play. Only the host computer can rebuild maps, upload boundaries or edit card layers: tunnel guests and other websites open in the host's browser are refused. Creating and joining lobbies is rate-limited, guest uploads are capped at 256 KB, and Discord webhooks only accept Discord URLs. For bug reports, the lobby host can download the command log:

```bash
curl -H "X-Seat-Token: <host player token>" http://localhost:8000/api/lobbies/<code>/export
```

### Settings

All optional environment variables, read in `hideseek/config.py`:

| Variable | What it does |
| --- | --- |
| `HOST`, `PORT` | Listen address (default `0.0.0.0:8000`) |
| `HIDESEEK_PUBLIC_URL` | The address to put in invites, when you host behind your own domain |
| `HIDESEEK_DB` | Database file (default `hideseek.db`) |
| `HIDESEEK_ADMIN` | A secret that lets another computer edit maps, sent as `X-Hideseek-Admin` |
| `HIDESEEK_ADMIN_PORT` | A second, host-only port (Docker sets it) |
| `HIDESEEK_VAPID_KEY`, `HIDESEEK_VAPID_SUBJECT` | Web Push key file (default `.vapid.pem` beside the database; a new key invalidates every subscription) and `mailto:` contact |
| `HIDESEEK_OVERPASS` | An OpenStreetMap mirror to try first |
| `HIDESEEK_OSRM` | Road router for car and foot bots (empty turns it off) |
| `HIDESEEK_ATP_ZIP` | An All the Places `output.zip` for the card maker |

## Maps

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

## Commands

For development, install everything first: `pip install -r requirements.txt`.

```bash
python -m hideseek --help                                                # the server without the setup step
pytest                                                                   # engine, carving, replay, real maps, server
ruff check hideseek tools tests                                          # lint (`pre-commit install` runs it on commit)
python -m tools.playtest --help                                          # recorded bot games and balance runs
python -m tools.bench                                                    # how long previews and advice take
python -m tools.check_data                                               # when each timetable runs out
python -m tools.make_testville                                           # regenerate the demo map
python -m tools.render_brand                                             # README art (needs rsvg-convert, web/node_modules)
cd web && npm install && npm run dev                                     # hot reload on :5173, proxies to :8000
npm test && npm run build                                                # writes web/dist; commit it

# Any city from OpenStreetMap (needs internet; review the output)
python -m tools.build_map --id lowerman --name "Lower Manhattan" \
  --bbox 40.700,-74.020,40.735,-73.970 --modes subway --networks "NYC Subway" --admin-levels 10 --admin-label neighbourhood
```

CI runs the lint, tests and web build on every pull request, checks that `web/dist` is current, and starts the Docker sandbox. A weekly job warns 21 days before a map's timetable ends.

## Layout

A tap travels down these layers and the result comes back up:

| Layer | Where | Job |
|---|---|---|
| App | `web/src/` | Screens and map. Holds no rules; shows the view it is sent |
| Edge | `access.py`, `packed.py` | Host-only checks, rate limits, upload caps, page security policy, compressed cached files |
| Routes | `server.py`, `map_api.py` | HTTP and WebSocket. Checks the seat, passes the command on |
| Live | `hub.py`, `live.py` | One clock, lock and background task per lobby. Sends each phone only what changed |
| Rules | `engine.py`, `rules/` | Accepts a command or refuses it with nothing changed |
| Views | `views.py` | Hides what a player must not know |
| Map | `geo.py`, `maps/` | Frozen map, answers and carving |
| Storage | `store.py` | SQLite command log, replayed on restart. A save that can't be replayed is kept and skipped |
| Outside | `discord_notify.py`, `webpush.py`, `weather.py` | Optional. Failures are logged and never stop a game |

```
hideseek/config.py        every environment setting
hideseek/access.py        who may call what: host check, rate limits, upload caps
start.py                  one-command setup and start; the Start on Mac/Windows files run it
hideseek/hosting.py       invite addresses and the share tunnel
hideseek/server.py        lobby routes, WebSocket, web app
hideseek/map_api.py       map, timetable and card-layer routes
hideseek/hub.py           lobbies in memory: clock, replay at start, game loop
hideseek/live.py          what each connected player is sent: a whole view once, then only changes
hideseek/engine.py        the rules engine, built from the parts in hideseek/rules/
hideseek/views.py         what each player is allowed to see
hideseek/geo.py           frozen snapshot, auto-answers, carving geometry
hideseek/sim.py           simulated teams
hideseek/osm_build.py     map builder: GTFS + OpenStreetMap + TIGERweb (gtfs.py holds the timetables)
hideseek/poi/             card maker: place sources, merging, rating
hideseek/data/            questions, cards, ready-made games
hideseek/maps/            <id>.json.xz snapshot, <id>.gtfs.sqlite.xz timetables, <id>.elev.npz elevation
tools/                    map builders, playtests, hosting helpers
web/src/                  React + MapLibre app (game screen: Game.tsx and game/)
```

Games are a SQLite command log, replayed on restart. The frozen map is the only authority: answers are computed from it, and a hider's override is logged. The hider's station is hashed when hiding ends and revealed after the round.

## How carving is tested

`tests/test_real_map.py` checks every question on the real Caltrain map, in US and metric units:

- **Soundness**: for random hider spots inside station zones and seekers at real stations, the area kept for the true answer always contains the hider (6,160 checks per unit system, 0 failures).
- **Exclusivity**: for two-way questions, the hider is not inside the other answer's area. Matching, radar and thermometer: 0 overlaps. Measuring carves are padded by distance ÷ 150 so simplified lines and polygon circles stay on the safe side; that leaves a hider in both answers' areas in about 1% of cases, only right on the dividing line.
- **Full games** with bots on the real map (all three presets, and car mode) re-check that the hider is inside the carved area after every answer.
- Boundary sets that cover only part of the map (neighbourhoods exist only in SF and San José) treat "outside any" as its own area, so "same neighbourhood?" stays truthful in Palo Alto.

## Known gaps

- **Card wording** is ours; the base deck's counts, minutes, costs and effects follow the printed cards (`tests/test_printed_cards.py`). Rail games use a bigger hiding zone than the printed ¼ mi (½ mi in large games).
- **Questions with no map data** are missing: street or path, landmass, high-speed rail, international border, and metro lines within 15 miles.
- **Expansion 1** is only partly in (3 curses, 2 powerups), and their lengths haven't been checked against printed cards.
- **Discord** is webhook notifications only. Slash commands, buttons and Discord sign-in are the next step (the server API is ready for a discord.py adapter).
- Restaurants-by-cuisine and bridges are stored for card rulings, but Distant Cuisine and Bridge Troll still rely on players confirming the cost.
- Bus mode on Silicon Valley adds ~3,000 stops; expect slower previews.
- **Seeker race** preset, game hours/rest periods, the photo upload itself, and the seeker challenge deck are not built yet.
- **County lines on the Caltrain map are about 200 m precise** (LA Times boundaries via Code for America). Fine for "same county?" except right at a border; the Silicon Valley build uses precise OSM boundaries. The Caltrain map has no places beyond airports and no districts, because those sources weren't reachable when it was built.
- **The Silicon Valley builder has only been tested against synthetic GTFS, OpenStreetMap and TIGERweb data** (Overpass wasn't reachable when it was written). If a build fails or a line looks wrong, open an issue with the build log from the Map page. Street tiles need internet; offline, real maps show only the frozen layers.
- Bot seekers "search" in the end game using the true hider spot, so simulated end games run short.
