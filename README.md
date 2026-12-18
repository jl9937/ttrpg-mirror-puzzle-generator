# TTRPG mirror puzzle generator

Generates laser-and-mirror room puzzles for tabletop RPGs such as D&D, on a
standard 5 ft battle-map grid (about 22×14 squares), and checks that each one
can be solved.

**Try it in your browser:** https://jl9937.github.io/ttrpg-mirror-puzzle-generator/
Pick the options, press Generate, and download the maps and GM notes as a PDF.
Nothing is installed: the generator runs in the page.

## The idea

A statue fires a continuous beam of acid (or fire, or radiance: whatever fits
your dungeon) across a room. Somewhere in the room is a target crystal. Light
it, and a door opens.

The players have a few heavy triangular pillars, each with a mirror on one face.
They push the pillars (and turn the few that turn) to bend the beam around obstacles and into the
crystal. Mistakes are dangerous:

- Creatures that pass through the beam take damage.
- Trap crystals on the walls do something bad if the beam hits them; the GM chooses what.
- The target only works when the beam hits it from the right side.

The beam never switches off, so each push changes its path while the party
works. Push the mirrors in the wrong order and the beam can sweep through the
party or set off a trap halfway to the solution.

This works well as a standalone puzzle, and better during a fight: pushing a
mirror while enemies close in, or luring them into the beam's path.

## What the generator does

For each puzzle it produces:

- a **starting map** and a **solution map**, as black-and-white SVG files and ASCII text, with a lettered and numbered grid and a key to the symbols;
- **GM notes**: the move list ("Mirror C: push east 1, then north 4; rotate to face SE"), a safe order for the moves, warnings about orders that set off traps, the squares the beam covers at the start, and an estimate of combat rounds;
- a **JSON file** of the puzzle, so you can reload it or tweak it.

Every puzzle is checked by a solver. It finds the cheapest solution from the
starting layout (fewest pushes and turns) and checks that the pushes can
really be made. Puzzles are generated from a seed, so the same seed always
gives the same puzzle. Many puzzles have more than one solution, and that's
intended: players often find a route the GM didn't expect.

With one beam and one target, the generator builds the solution on purpose: it
lays a beam route that bends round the room's walls, puts a mirror at each bend
and the target where the route ends, then scrambles the mirrors. It rejects a
room when:

- a shortcut exists: the target can be lit with fewer than `min_bends` mirrors (default 4), wherever they are placed;
- the cheapest solution pushes or turns fewer than `min_moved_mirrors` mirrors (default 3);
- the solved beam crosses less than `min_spread` of the room's rows, or of its columns (default 0.5);
- a pit, glass wall or pillar plays no part: it is not on or beside a beam the party sees, not beside a square a mirror is pushed through, and (pillars) doesn't block a shortcut. Pits and glass are placed beside the solved beam, and idle pillars are moved there.

Pressure plates are numbered on the map, and the key and the GM notes say what each one does.

A gate needs part of the room that the party can only reach through it. If the
room has none, the generator closes other openings: with wall, or with a glass
window where the beam passes.

## Puzzle elements

| Element | What it does |
|---|---|
| Mirror pillar | One-sided: turns the beam 90° off its mirror face, and blocks it from behind. Pushed, never carried. By default it **can't be turned**: it keeps its facing |
| Turning mirror (↻) | A mirror pillar that can also be turned, a quarter turn at a time |
| Pivot mirror (↻ with a pin) | Can't be pushed, but turns where it stands |
| Static mirror | Can't be moved. Some can be turned by a pressure plate |
| Mirror on a track | Can only be pushed along a set of squares |
| Beam splitter | Half-silvered glass: the beam goes straight on *and* reflects |
| Colour filter | Stained glass that recolours the beam. The target then needs that colour, which makes the exit a coloured door |
| Target crystal | Lit only when the beam hits it from its accepting side |
| Decoy crystal | Lights up when a beam of its colour hits it. The GM chooses what it does: something bad, or a side goal |
| Trap crystal | Something bad happens when it is hit; the GM chooses what |
| Pillar | Blocks the beam and people. Drawn as a black square, like a wall |
| Pit | The beam passes over it. People can't cross it. A mirror pushed in falls and is lost for good |
| Glass window | 2–4 squares of a wall. The beam passes through; people and mirrors can't. The answer may or may not use it |
| Pressure plate | Works only while someone, or a mirror pillar, stands on it: turns a mirror, lowers a platform or opens a gate |
| Platform | Raised, it blocks the beam and people. A pressure plate lowers it |
| Gate | A door inside the room, shut until its pressure plate is held. It always blocks the beam |
| Second emitter | Two beams, optionally forbidden to cross |

## Status

On hold since December 2026. Everything below works. Hard rooms are slow to generate (usually 1–5 minutes in the browser, and about 1 Generate in 6 finds no room; press it again). Ideas tried for speeding them up, and why they were dropped, are in [PLAN.md](PLAN.md).

Built:

- [x] Grid, coordinates and an ASCII map format
- [x] Beam tracing for every element above (mirrors, splitters, filters, crystals, plates, two emitters)
- [x] A solver that finds which mirror layouts solve a room
- [x] Push planner: proves the mirrors can actually be pushed into place, and finds the cheapest sequence
- [x] Safety check for each step and the safest order
- [x] SVG and ASCII maps, JSON, GM notes, and an HTML page to review a batch
- [x] The random generator, its room shapes (rectangle, octagon, Hall-style partition, L-shape, cross, notched walls, two rooms joined by gaps) and config files
- [x] Interior wall segments, and an exit door that is either locked until the target crystal is lit or open from the start
- [x] Every element as a generator option: static and track mirrors, splitters, colour filters, pressure plates, two beam sources
- [x] Coloured exit doors and decoy crystals, platforms and gates with their pressure plates; mirrors can hold plates down and fall into pits
- [x] A key on every map, and a web page that generates puzzles in the browser and saves them as a PDF

The full rules, design and build order are in [PLAN.md](PLAN.md).

## Usage

Needs Python 3.13 and [uv](https://docs.astral.sh/uv/).

```bash
uv run python -m mirrorgen generate --config configs/default.toml --seed 1 --count 5 --out out
```

Each puzzle gets a folder (`out/hall-1/`, …) with `initial.svg`, `solution.svg`,
ASCII versions, `gm_notes.md` and `puzzle.json`. `out/index.html` shows the
whole batch on one page. Other room shapes: `configs/partition.toml`
(a middle wall with a statue, like the original Hall of Mirrors) and
`configs/rectangle.toml`. `configs/mixed.toml` picks a different shape for each puzzle (`template` can be a list). `configs/features.toml`, `configs/doors.toml`, `configs/two-beams.toml` and `configs/splitter.toml` show the extra elements. Change the settings in a copy of a config file:
room size, interior walls, number of mirrors, pillars, pits, glass and trap crystals, and the
difficulty range.

### Mirror types

`[pieces]` counts mirrors by type: `movable_mirrors` (pushed), `track_mirrors`
(slide on a track), `pivot_mirrors` (turn in place, never pushed) and
`static_mirrors` (fixed). `turnable_mirrors` says how many of the movable and
track mirrors the party can also turn (default 0); the rest keep their facing.
The presets use push-only and turn-only mirrors, never push-and-turn.
`decoy_mirrors` adds fixed mirrors the answer doesn't use, placed where a wrong
idea sends the beam.
Instead of the counts you can give named types:

```toml
[pieces]
mirror_types = [
  { name = "Mirror pillar", push = true, turn = false, count = 3 },
  { name = "Swivel", push = true, turn = true, count = 1 },
  { name = "Pivot", push = false, turn = true, count = 1 },
]
```

On the web page the **Mirror types** fold does the same: copy a type, change it,
or add a new one. A fixed type can have `plate = true`: a pressure plate turns it.

The page opens with three choices: **Difficulty** (Easy, Medium, Hard),
**Length** (Short, Normal or Long, in combat rounds) and **Party size**. Each
**Generate** makes a new room with random settings that suit the difficulty
(`mirrorgen/levels.py`): room shape and size, 1–3 features (stained glass, a
platform, a gate, a window, pits, a track mirror; more at Hard), and trap
crystals. If a draw finds no room in 200 attempts, a new draw replaces it.
**Custom settings** then shows every setting that made the room, seed included:
change any and press **Generate with these settings**, or start from a preset.

In Custom settings the page checks the settings as you change them and marks the one that can't
work. While it generates it shows the attempt count and the most common reason
rooms are rejected; if it gives up, it says what to loosen. The settings live
in the page address, so a reload or a bookmark keeps them.

### Difficulty levels

Difficulty is how much working out a room takes, not how many pushes it needs.

| Level | What the party faces |
|---|---|
| Easy | 2–3 routes look right until a few mirrors are in place |
| Medium | 3 or more such routes, and the first idea from the light source is one of them |
| Hard | 3 or more that hold up for 3 mirrors, and building the right answer in a wrong order sets off a trap |

(Until 2026-12-17 there were four: the old Easy, solvable one mirror at a time
from the light source, was dropped as too easy, and the rest moved down one.
`step_by_step = "works"` still asks for it.)

The settings behind them are `step_by_step` (`works`, `fails` or `any`),
`min_near_misses`, `max_near_misses` and `near_miss_depth` (count only near
misses that fail after this many mirrors). How long the encounter takes is
separate: `min_rounds`/`max_rounds` and `min_actions`/`max_actions`, which the
web page sets with its **Length** menu (Short, Normal, Long).
On the page, picking a level also suggests pieces: more trap crystals, stained
glass, decoys, pits and glass as the level rises; at Hard, a platform, a
fixed mirror the answer uses and a decoy fixed mirror it doesn't.

Pieces are placed to make the party think (from a review of a Hard room,
2026-12-17):

- Trap crystals sit only where the beam ends in a tempting layout: part of the
  answer built in any order, plus one wrong push or turn.
- Stained glass is on the solved beam, never the starting one.
- A platform's plate is in the beam, while someone stands on it, in some order
  of work: step on it too soon and get hit.
- Glass is a window of 2–4 squares in an inside wall.
- The target crystal lights from any open side. It is usually set into a wall
  (an inside wall too) and sometimes stands free mid-room, solid like a pillar.
- At Hard (designed rooms, a prototype): working back from the target must
  mislead as well; routes that miss the stained glass count as near misses (wrong
  colour); glass goes where wrong routes leave the answer; a gate's plate goes
  where some order of work sends the beam; a decoy fixed mirror goes only where
  wrong routes go; and two part-built orders set off traps.
- At Hard, near misses hold up for 3 mirrors before they fail, the decoy fixed
  mirror goes where the most wrong routes lean on it, and building the right
  answer in a wrong order sets off a trap (`order_traps`).
- At Hard, every mirror in the answer starts out of place, and one extra pivot
  mirror stands beside the solved beam that the answer leaves alone: one more
  option to rule out. Wrong routes are closed off one idea at a time with pits,
  so each fails late.
- Mirrors the answer doesn't use stand near the solved beam, where they look
  useful, rather than off in a corner.
- At Hard, stained glass goes in a one-square passage the answer runs through
  when there is one, so the beam can't be steered around it.
- Hard rooms are slow: usually 1–5 minutes in the browser, which races up to 8
  searches at once. You can change them; the level's checks still decide how hard the
room is to work out. The
presets are Hard and Long, except `mixed` and `doors`, which ask for fewer near
misses so they generate in reasonable time.

When a room with custom settings keeps failing, the web page removes optional elements, one every
100 failed attempts: inside walls, stone pillars, track mirrors, pits, glass,
platforms. It never lowers the difficulty or the encounter length; with
nothing optional left, it fails. It says what it removed. The command line
never does this.

### The web page

The page lives in `web/`. `build_site.py` puts it together with the `mirrorgen`
package and the configs, and the page runs the package in the browser with
[Pyodide](https://pyodide.org). GitHub Actions publishes it to GitHub Pages on
every push to `main` (`.github/workflows/pages.yml`). To try it locally:

```bash
uv run python build_site.py
```

```bash
python3 -m http.server 8000 -d _site
```

Then open http://localhost:8000.

### Difficulty in combat rounds

In combat, each PC gets one free action a turn to move with a mirror or to turn
one to any facing. Walking and pushing share their movement, and pushing costs
double, so at 30 ft a PC next to a mirror can push it 3 squares. The generator
estimates how many rounds a party (`party_size`, default 4) needs to carry out
the cheapest solution. The estimate starts everyone at the entry and has them
work on different mirrors at once. It keeps puzzles between `min_rounds` and
`max_rounds` (default 3–5). Working out the answer and fighting take longer, so
treat the estimate as a floor. `min_actions` and `max_actions` still bound the
total pushes and quarter turns.

## Development

```bash
uv run pytest -q -m "not slow"
```

`uv run pytest -q` also runs the slow test, which checks 30 generated puzzles
(about 3 minutes).

The code is written test-first. The runtime uses only the Python standard
library. Tests describe rooms as small ASCII maps, for example:

```
#############%%########
####.........@.....####
##!.................!##
##.......a........B..##
#....o..#...o...o.....#
#.......#.............#
#..C....#.............#
#.......*.........A..<#
#..D....#.............#
```

`<` is the beam's source, `A`–`D` are mirror pillars, `*` is the target crystal,
`!` are trap crystals, `o` are pillars and `@` is where the party enters.
