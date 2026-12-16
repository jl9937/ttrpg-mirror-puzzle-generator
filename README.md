# TTRPG mirror puzzle generator

Generates laser-and-mirror room puzzles for tabletop RPGs such as D&D, on a
standard 5 ft battle-map grid (about 22×14 squares), and checks that each one
can be solved.

## The idea

A statue fires a continuous beam of acid (or fire, or radiance: whatever fits
your dungeon) across a room. Somewhere in the room is a target crystal. Light
it, and a door opens.

The players have a few heavy triangular pillars, each with a mirror on one face.
They push and turn the pillars to bend the beam around obstacles and into the
crystal. Mistakes are dangerous:

- Creatures that pass through the beam take damage.
- Trap crystals on the walls explode if the beam hits them.
- The target only works when the beam hits it from the right side.

The beam never switches off, so each push changes its path while the party
works. Push the mirrors in the wrong order and the beam can sweep through the
party or set off a trap halfway to the solution.

This works well as a standalone puzzle, and better during a fight: pushing a
mirror while enemies close in, or luring them into the beam's path.

## What the generator does

For each puzzle it produces:

- a **starting map** and a **solution map**, as black-and-white SVG files and ASCII text, with a lettered and numbered grid;
- **GM notes**: the move list ("Mirror C: push east 1, then north 4; rotate to face SE"), a safe order for the moves, warnings about orders that set off traps, the squares the beam covers at the start, and an estimate of combat rounds;
- a **JSON file** of the puzzle, so you can reload it or tweak it.

Every puzzle is checked by a solver. It finds the cheapest solution from the
starting layout (fewest pushes and turns) and checks that the pushes can
really be made. Puzzles are generated from a seed, so the same seed always
gives the same puzzle. Many puzzles have more than one solution, and that's
intended: players often find a route the GM didn't expect.

## Puzzle elements

| Element | What it does |
|---|---|
| Mirror pillar | One-sided: turns the beam 90° off its mirror face, and blocks it from behind. Pushed, never carried |
| Static mirror | Can't be moved. Some can be turned by a pressure plate |
| Mirror on a track | Can only be pushed along a set of squares |
| Reflective wall | A section of wall that acts as a mirror |
| Beam splitter | Half-silvered glass: the beam goes straight on *and* reflects |
| Colour filter | Stained glass that recolours the beam. Coloured doors need a beam of their colour |
| Target crystal | Lit only when the beam hits it from its accepting side |
| Trap crystal | Explodes when hit |
| Pillar | Blocks the beam and people |
| Pit | The beam passes over it. People and mirrors can't go there |
| Glass wall | The beam passes through it. People and mirrors can't |
| Pressure plate | Works only while someone stands on it: turns a mirror, raises a platform or opens a door |
| Second emitter | Two beams, optionally forbidden to cross |
| Enemies | Placed near the beam's path for the GM to run |

## Status

Work in progress. Built so far:

- [x] Grid, coordinates and an ASCII map format
- [x] Beam tracing for every element above (mirrors, splitters, filters, crystals, plates, two emitters)
- [x] A solver that finds which mirror layouts solve a room
- [x] Push planner: proves the mirrors can actually be pushed into place, and finds the cheapest sequence
- [x] Safety check for each step and the safest order
- [x] SVG and ASCII maps, JSON, GM notes, and an HTML page to review a batch
- [x] The random generator, its room shapes (rectangle, octagon, Hall-style partition, L-shape, cross, notched walls, two rooms joined by gaps) and config files
- [x] Interior wall segments, and an exit door that is either locked until the target crystal is lit or open from the start
- [x] Every element as a generator option: static and track mirrors, reflective walls, splitters, colour filters, pressure plates, two beam sources, enemies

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
`configs/rectangle.toml`. `configs/mixed.toml` picks a different shape for each puzzle (`template` can be a list). `configs/features.toml`, `configs/two-beams.toml` and `configs/splitter.toml` show the extra elements. Change the settings in a copy of a config file:
room size, interior walls, number of mirrors, pillars, pits, glass and trap crystals, and the
difficulty range.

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
