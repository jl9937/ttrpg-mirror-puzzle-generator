# Mirror Puzzle Generator: build plan

A command-line Python program that generates laser-and-mirror room puzzles for a
**tabletop RPG** (D&D 5e-style battle map, 5 ft squares, about 22×14). For each
puzzle it writes a starting map, a solution map and GM notes, and it proves that
the solution works.

The model is `Hall of Mirrors.pdf` in this folder: a statue fires an acid beam,
players push heavy one-sided mirror pillars, the beam must hit a crystal from the
correct side, and green crystals on the walls explode if the beam hits them.

**Status (2026-12-18): on hold.** Everything in the README works and is published. Open ends, if work restarts: Hard rooms take 1–5 minutes and about 1 Generate in 6 finds no room (see 8a″ for what was tried); spare *track* mirrors need the near-miss count to understand tracks; the pre-generated library for Hard was considered and declined.

Section 2 (the rules) is the source of truth. Build test-first (TDD), milestone
by milestone, in the order of section 8.

---

## 1. Scope

In scope:
- Generate random puzzles from a config file, with a fixed seed so they can be reproduced.
- Prove each puzzle has at least one solution. Many solutions are fine and expected.
- Find the cheapest solution from the starting layout (fewest pushes and rotations)
  and a real push sequence that reaches it.
- Check each step of that sequence: which squares the beam crosses, and whether a
  wrong order sets off a trap crystal.
- Output: ASCII maps, black-and-white SVG maps, a JSON puzzle file, GM notes in Markdown.

Out of scope:
- Simulating combat or enemy AI. The GM runs enemies; the generator only places them.
- Colour or graphical maps like the PDF. Black-and-white line drawings are enough.

---

## 2. Game rules (source of truth)

### 2.1 Grid and coordinates
- The grid is `width × height` cells. `(x, y)` is zero-based, with `(0, 0)` in the top-left corner and y increasing downward.
- Labels follow the battle-map convention: column letter + row number, `A1` = `(0, 0)`.
  Columns are `A..Z, AA, AB, …`, rows start at 1. `I8` = `(8, 7)`.
- Directions: `N, E, S, W` (beam travel and pushes). Diagonals: `NE, NW, SE, SW` (mirror facings).
- In screen coordinates: N = (0, -1), E = (1, 0), S = (0, 1), W = (-1, 0).

### 2.2 Terrain

| Terrain | ASCII | Beam | People | Mirror can stand / be pushed onto |
|---|---|---|---|---|
| Floor | `.` | passes | walk | yes |
| Wall | `#` | absorbed | no | no |
| Pillar (round) | `o` | absorbed | no | no |
| Pit | `_` | passes over | no | a mirror pushed in **falls in and is lost** (one per pit square) |
| Glass wall (a window: 2–4 squares of a one-square-thick wall; user, 2026-12-17) | `=` | passes | no | no |
| Colour filter (stained glass) | `$` | passes, **takes the filter's colour** | no | no |
| Pressure plate | `+` | passes | walk | yes, and the mirror **holds the plate down** |
| Platform | `&` | passes when lowered, absorbed when raised | walk when lowered, blocked when raised | no |
| Door | `%` | absorbed (always) | blocked while closed | no |
| Party entry | `@` | passes (is floor) | walk | yes |

### 2.3 Pieces
- **Emitter** (`>` `<` `^` `v`, fires in that direction): has a colour (default `green`). A beam that comes back into the emitter's cell is absorbed. The emitter cell blocks people and mirrors.
- **One-sided mirror**: a triangular pillar with the mirror on its long face. `facing` is the diagonal the mirror face points to (`NE`, `NW`, `SE`, `SW`). The facing has two components: NE = {N, E}.
  - A beam travelling `d` **hits the face** if `reverse(d)` is a component of the facing.
    It leaves in the **other** component's direction.
  - Otherwise it hits the back and is **absorbed**.
  - Full table (test it in full, all 16 cases):

    | facing | travel N | travel E | travel S | travel W |
    |---|---|---|---|---|
    | NE | absorbed | absorbed | → E | → N |
    | NW | absorbed | → N | → W | absorbed |
    | SE | → E | absorbed | absorbed | → S |
    | SW | → W | → S | absorbed | absorbed |
  - Rotating clockwise: NE → SE → SW → NW → NE. A 180° turn costs 2 rotations.
  - Mirror kinds:
    - `movable`: pushable.
    - `track`: pushable only onto cells in its `track` list.
    - `pivot`: never pushed, but the party can turn it where it stands.
    - `static`: never moves. A held pressure plate can rotate it.
  - **Turning** (ruled by the user, 2026-12-17): a `movable` or `track` mirror can be turned by hand only if it is marked `turnable`; by default it can't, and keeps its facing however it is pushed. A `pivot` mirror is always turnable. In the pieces table: `"turnable": true`. Puzzle files written before this rule have no `turnable` key, and read as turnable (the old rule).
  - **Mirror types** (generator and web page): a named mix of these abilities: push or not, turn or not, on a track or not. Push + no turn = `movable`; push + turn = turnable `movable`; track = `track` (turnable or not); turn only = `pivot`; neither = `static`.
    - (`reflective_wall`, a static mirror drawn as part of a wall, was dropped by the user on 2026-12-18: it behaved exactly like `static`. The Hall's middle-wall ends are `static` now.)
  - Map letters: uppercase `A–Z` = movable or track mirror. Lowercase `a–z` = static. The facing and kind come from the pieces table (section 5).
- **Beam splitter** (`/` or `\`): a fixed, two-sided, half-silvered pane. The beam continues straight **and** a reflected copy leaves the pane.
  `/` reflects E→N, N→E, W→S, S→W. `\` reflects E→S, S→E, W→N, N→W.
- **Crystal** (`*` with entries in the pieces table, or `!` as shorthand for a trap hit from any side). A crystal has a `role` (`target`, `trap` or `decoy`), `faces` (the set of **travel directions** that hit it), an optional `colour` (targets only; `None` means any colour) and an optional `opens` door id.
  - One cell can hold several crystals with disjoint `faces`. Example: the angel statue has a target on its west face (`faces={E}`) and a trap on its east face (`faces={W}`).
  - A beam entering a crystal cell always stops there. If a crystal's `faces` contains the travel direction, that crystal is hit: a target is **lit** if the colour matches, and a trap is **triggered**: something bad happens, and the GM chooses what (user, 2026-12-18: the rules stay generic). If no crystal matches, the beam is simply absorbed.
- **Pressure plate** (`+`): it is **held** only while a creature or a mirror stands on it. While held, it applies its effects:
  `rotate_mirror(id, steps=1)`, `raise_platform(pos)` / `lower_platform(pos)`, or `open_door(id)`. The beam crossing a plate does **not** press it.
  A mirror pushed onto a plate holds it down for as long as it stays there (ruled by the user, 2026-12-16), so no player has to. It still reflects the beam as usual.
- **Pit and mirror**: a mirror pushed into a pit falls in and is lost (ruled by the user, 2026-12-16). The beam passes over it, and it can never be pushed or turned again. The pit stays a pit; a pit square holds only one fallen mirror.
- **Decoy crystal**: a crystal (`*`, `role = "decoy"`) with a colour. A beam of that colour lights it; the GM chooses what that does: something bad, or a side goal (user, 2026-12-18). It is there to look like the goal.
- **Enemies**: dropped by the user on 2026-12-18 (the GM's business). Old files with an `enemies` entry still load; it is ignored.

### 2.4 Beam tracing
- Every emitter fires at the same time. The beam is continuous and instant.
- Trace each beam head one cell at a time. A splitter adds a head.
- Stop a head when it is absorbed, hits a crystal, or leaves the grid.
- **Loop guard**: keep a visited set of `(pos, travel_dir, colour, emitter_id)`. If a head reaches a state it has already been in, stop it and set `looped = True`. Also set a hard step cap of `4 × width × height × 4` per trace as a safety net, and raise an error if it is reached.
- Record every cell each beam occupies, with its emitter id and colour. These are the squares where creatures take beam damage.
- **Crossing**: a cell occupied by beams from **two different emitters** is a crossing. A beam crossing itself (same emitter, for example after a splitter) is not.

### 2.5 Win condition (for one layout)
All of these must hold:
1. Every required target is lit with its required colour.
2. No trap is triggered.
3. If `beam_crossing = "forbidden"`, there are no crossings.
4. Pressure plates the solution relies on are held. Each held plate takes one player, up to `max_players_on_plates` (default 1).

The starting layout must **not** meet the win condition, must not trigger any trap, and must not light any target.

### 2.6 Moving mirrors (Sokoban rules)
- The party is modelled as **one pusher**. Any player can walk anywhere the pusher can reach.
- The pusher starts on the party-entry cell `@`.
- The pusher walks on cells where people can walk (section 2.2) that hold no mirror, emitter or crystal. The pusher **can** walk through the beam. That causes damage, which the safety report counts, but it is not blocked.
- **Push**: the pusher stands orthogonally next to a mirror and pushes it one cell directly away. The destination must be a cell a mirror can stand on (floor or a plate) or a pit, and must be empty. A track mirror's destination must be on its track. The pusher then moves into the mirror's old cell. Pushing does not change the mirror's facing.
- **Pull**: not allowed by default (`allow_pull = false`). If it is enabled, it is the reverse of a push: the pusher steps back and drags the mirror.
- **Rotate**: the pusher stands orthogonally next to the mirror and turns it 90° either way. Each 90° counts as one action.
- Static mirrors cannot be pushed or rotated by hand. Other mirrors can be rotated by hand only if they are turnable (see Mirror kinds).
- A pusher holding a plate is a *second* player: that plate cell counts as occupied while the plate is held.
- A plate a mirror stands on is held from the moment the mirror arrives until it leaves. If that opens a door or moves a platform, the party's paths change mid-plan; the planner follows this. Goal layouts list only the plates players stand on: `max_players_on_plates` limits players, not mirrors.
- **Cost** of a plan = pushes + rotations. Walking is free, but report it.
- **Combat pacing** (ruled by the user, 2026-12-16): on its turn a PC gets **one** free mirror interaction: either move with one mirror, or turn one mirror to **any** facing (a 180° turn costs the same as 90°). Walking and pushing share the turn's movement: at 30 ft (6 squares), walking costs 1 square and each push costs 2, so walking to the mirror and around it to push from another side uses up pushes. A PC holding a pressure plate does nothing else.
  - **Rounds estimate** (`rounds.py`): the party (default 4 PCs, all starting on the entry square) carries out the cheapest plan. PCs take different mirrors and work at the same time; a PC who finishes a mirror walks to the next unclaimed one. Rounds = the most turns any PC needs. It assumes the party knows the answer, and it ignores waiting for the safe order, so treat it as a floor.
  - **Benchmark**: a combat puzzle should take a party of 4 who know the answer about **3–5 rounds** (`min_rounds`, `max_rounds`, `party_size` in `[difficulty]`). It is a benchmark, not a rule of the game.
  - The solver still finds the plan with the fewest pushes and quarter turns; the rounds estimate measures that plan.

---

## 3. Settled decisions and open questions

Settled:
- Tabletop game. The GM runs enemies.
- Mirrors are one-sided (4 facings).
- Many solutions are allowed. Difficulty is measured by the cost of the **cheapest** solution from the starting layout, not by how many solutions there are.
- Mirrors are pushed, not carried.
- Features wanted: colour filters with coloured targets and doors, reflective walls, beam splitters, pits, glass walls, pressure plates (a player has to stand on them), static mirrors, track mirrors, trap crystals, two emitters, enemies placed for the GM.

Open questions. Implement the default and keep it configurable:

| # | Question | Default |
|---|---|---|
| Q1 | Do the octagon's angled **corner** walls reflect? (In the PDF, the beam turns at the angled ends of the **middle** wall.) | Corner diagonals absorb. Middle-wall ends are `reflective_wall`. Flag: `diagonal_walls_reflect` |
| Q2 | Can a mirror be pushed onto a pressure plate to hold it down? | **Yes** (ruled by the user, 2026-12-16: "legit and a clever way of solving the puzzle") |
| Q3 | Can a mirror be pushed into a pit (and lost)? | **Yes** (ruled by the user, 2026-12-16) |
| Q4 | Colour filters: replace the colour, or only let a matching colour through? | Replace |
| Q5 | Can pillars or crystals be added mid-room as statues (like the angel)? | Yes, a crystal can sit on any wall/solid cell |

---

## 4. Architecture

Python 3.13, managed with `uv`. **Runtime uses the standard library only.**
Dev dependencies: `pytest` and `hypothesis`. The config format is TOML, read with stdlib `tomllib`.

```
mirrorgen/
  __init__.py
  geometry.py      Dir, Diag, Pos helpers, label <-> (x, y), rotate, reverse
  board.py         Terrain enum, piece dataclasses, Board (immutable), parse_ascii, to_ascii
  beam.py          reflect(), trace() -> BeamResult, is_solved()
  rules.py         Rules dataclass (all flags from the config)
  solver.py        find_goal_configs(): which layouts solve the room
  pushing.py       reachability, legal pushes, plan_pushes(): A* push planner
  safety.py        replay() each step, safest_order()
  templates.py     room shapes: rectangle, octagon, partition (middle wall)
  generator.py     generate(config, seed) -> Puzzle
  render_ascii.py
  render_svg.py
  gm_notes.py
  puzzle_io.py     Puzzle <-> JSON
  config.py        load and validate TOML
  cli.py           `python -m mirrorgen generate --config x.toml --seed 42 --count 10 --out out/`
tests/
  fixtures/        ASCII maps (+ pieces tables as .py)
  snapshots/       expected ASCII/SVG output
```

### 4.1 Key types (sketch: names may change, behaviour may not)
```python
class Dir(Enum): N, E, S, W            # .dx, .dy, .reverse, .cw, .ccw
class Diag(Enum): NE, NW, SE, SW       # .components -> frozenset[Dir], .cw, .ccw

@dataclass(frozen=True) class Emitter:  id, pos, dir, colour="green"
@dataclass(frozen=True) class Mirror:   id, pos, facing: Diag, kind="movable", track: frozenset[Pos] | None = None
@dataclass(frozen=True) class Splitter: id, pos, orient: Literal["/", "\\"]
@dataclass(frozen=True) class Crystal:  id, pos, role: Literal["target", "trap"], faces: frozenset[Dir], colour=None, opens=None
@dataclass(frozen=True) class Plate:    id, pos, effects: tuple[Effect, ...]
@dataclass(frozen=True) class Enemy:    id, pos, kind=""

@dataclass(frozen=True) class Board:
    width, height, terrain, emitters, mirrors: Mapping[str, Mirror], splitters,
    crystals, filters: Mapping[Pos, str], plates, doors, entry: Pos, enemies
    def with_mirror(self, id, *, pos=None, facing=None) -> "Board"
    def apply_plates(self, held: frozenset[str]) -> "Board"
    def can_hold_mirror(self, pos) -> bool
    def is_walkable(self, pos) -> bool

@dataclass class BeamResult:
    cells: dict[Pos, set[tuple[str, str]]]     # pos -> {(emitter_id, colour)}
    segments: list[Segment]                    # straight runs, for drawing
    lit: dict[str, str]                        # target id -> colour that lit it
    wrong_colour: set[str]
    triggered: set[str]                        # trap ids
    crossings: set[Pos]
    looped: bool
    ends: list[tuple[Pos, str]]                # where each head stopped and why

@dataclass class GoalConfig:
    placements: dict[str, tuple[Pos, Diag]]    # every mirror's final pos+facing
    plates_held: frozenset[str]
    lower_bound_cost: int

@dataclass class Action: kind: Literal["push", "rotate"], mirror_id, dir_or_turn, pusher_from: Pos
PushPlan = list[Action];  PlanResult = Found(plan) | Infeasible() | Unknown(reason)
```

---

## 5. ASCII map format (used by the tests)

One character per cell (legend in section 2.2 and 2.3). The pieces table supplies
anything one character can't express. Keys are mirror letters or cell labels:

```python
board = parse_ascii(MAP, pieces={
    "A":  {"facing": "NE"},                                  # movable by default
    "E":  {"facing": "SW", "kind": "track", "track": ["E5", "F5", "G5"]},
    "a":  {"facing": "SE", "kind": "static"},
    "I8": {"crystals": [{"role": "target", "faces": "E", "colour": None, "opens": "north"},
                        {"role": "trap",   "faces": "W"}]},
    "K3": {"filter": "red"},
    "M9": {"plate": [{"rotate_mirror": "b"}]},
    "doors": {"north": ["N1", "O1"]},
})
```

Parser errors must name the cell label: unknown character, ragged rows, a mirror
letter with no facing, the same mirror letter used twice, `*` with no crystals
entry, a track that doesn't include the mirror's start cell, or a missing `@`.

`to_ascii(board)` must produce the same text back: `to_ascii(parse_ascii(m, p)) == m`.

### 5.1 Golden fixture: the PDF's Hall of Mirrors (approximate)
23×15 grid. A beholder statue at V8 fires west. The angel's target crystal is at I8,
with a trap on its back. Mirror pillars A–D. The middle wall's angled ends J4 and
J12 are reflective. There are trap crystals in the four cut corners.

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
#.......#.............#
#....o..#...o...o.....#
##.......b...........##
##!.................!##
####...............####
#############%%########
```
```python
HALL_PIECES = {
    "A": {"facing": "NE"}, "B": {"facing": "SW"},
    "C": {"facing": "NW"}, "D": {"facing": "SW"},
    "a": {"facing": "SE", "kind": "static"},
    "b": {"facing": "NE", "kind": "static"},
    "I8": {"crystals": [{"role": "target", "faces": "E"}, {"role": "trap", "faces": "W"}]},
    "doors": {"north": ["N1", "O1"], "south": ["N15", "O15"]},
}
```
Known facts about this fixture (each one becomes a test):
- **Starting beam**: V8 → west → S8 (A, turns N) → S4 (B, turns W) → J4 (reflects S) → J12 (reflects E) → stops at V12 (corner wall). No trap, no target. This matches the PDF's starting picture.
- **The PDF's solution is valid**: B → S3 (facing SW), C → E3 facing SE, D → E8 facing NE, A unchanged. The beam goes S8 → S3 → E3 → E8 → I8 from the west, and the target is lit.
- **That solution can be pushed**: C: E from C7, then N ×4 from E8. D: E from C9, then N ×1 from E10. B: N ×1 from S5. That is 8 pushes and 4 rotations, so 12 actions. The solver's cheapest plan must cost **≤ 12**.
- **Order matters**: moving B to S3 before C is at E3 sends the beam west along row 3 into the trap at C3. `safest_order` must put C before B.
- **Damage squares**: pushing B north from S5 puts the pusher in the beam (column S). The safety report must flag it.

---

## 6. Algorithms

### 6.1 `find_goal_configs(board, rules)`: which layouts solve the room
A depth-first search that follows the beam. Movable and track mirrors start "lifted":
removed from the board, with static pieces kept.
1. For each plate subset `held` (2^p subsets, p ≤ 3), run the search on `board.apply_plates(held)`.
2. Search state: a queue of beam heads, the placed slots `{pos: facing}`, the cells the beam has crossed so far, and how many mirrors are still unused (generic count + specific track mirrors).
3. Step the first head. When it enters cell `p`:
   - If `p` holds a placed slot or a fixed piece, apply it.
   - Else if `can_hold_mirror(p)`, `p` is not already crossed by any beam in this branch, and a mirror is still available, branch:
     (a) pass straight through;
     (b) place a mirror with each of the **two** facings whose face this travel direction hits;
     (c) only if `rules.allow_blocking_placements` (true when the room has splitters or more than one emitter): place one facing whose back blocks the beam.
     For a track mirror, branch only if `p` is on its track.
   - Else continue normally.
4. When every head has stopped: **assign real mirrors to slots**. Try each way of matching movable mirrors to the slots (≤ 6 mirrors, so at most 720 permutations). Unassigned mirrors stay at their start cell and facing. Re-trace the **full** board. Keep the assignment if the layout wins. If a mirror left in place gets in the way, try **parking** it on the nearest cell that is off the beam and reachable by pushing.
5. Lower-bound cost per mirror = shortest single-mirror push distance (BFS over pusher+mirror states, ignoring other mirrors) + rotation steps (0–2). Sum over mirrors.
6. Prune: node limit (default 200k), and a visited set over `(queue, slots)`. Remove duplicate layouts. Return them sorted by lower bound.

### 6.2 `plan_pushes(board, goal, rules)`: an actual push sequence
- A* over states `(mirror positions in id order, pusher region key)`. The region key is the smallest-labelled cell the pusher can reach (the usual Sokoban normalisation).
- Successors: every legal push (section 2.6). Each costs 1. Heuristic = sum of per-mirror push distances (admissible).
- Rotations happen after the pushes: put each needed rotation at the **first** state along the path where the pusher can reach a cell next to that mirror. If there is none, the plan is infeasible.
- Return `Found(plan)`, `Infeasible()` (search space exhausted) or `Unknown(reason)` (node limit hit). **Never report Infeasible when the limit was hit.**
- Overall cheapest: try goal configs in order of their lower bound. Stop when the best real cost found is ≤ the next config's lower bound.

### 6.3 `safety.replay` and `safest_order`
- `replay(board, plan)`: after every action, trace the beam and record the traps triggered, targets lit, beam cells, whether the pusher is standing in the beam, and plates held.
- `safest_order`: group actions by mirror (a mirror's pushes plus its rotations, with rotation before or after the pushes). Try every order of the groups (≤ 4! × 2^4). Keep only orders where every push is still legal. Pick the one with zero trap triggers, then the fewest pusher-in-beam steps. Report dangerous orders as GM warnings, e.g. *"If B is moved before C, the beam hits the trap at C3."*

### 6.4 Generator
Rejection sampling: cheap, simple and easy to test.
1. Build a room from a template (`rectangle`, `octagon`, `partition`, `l_shape`, `cross`, `notched`, `two_rooms`; a list picks one per puzzle) with doors and a party entry. Doors sit as near the middle of their side as the shape allows. A shape is retried until its floor is one connected area covering at least half the room. Then add `interior_walls` straight wall segments (spurs from the outer wall, or free-standing). Each segment keeps a one-square gap from every other wall except where a spur meets the outer wall, so no part of the room is ever sealed off.
2. Place the emitter(s) on walls, firing inward. Place target(s) with a required face, on a wall or on a statue mid-room.
3. Scatter obstacles by count: pillars, pits, glass, reflective walls, static mirrors, splitters, filters, plates. Use a seeded `random.Random(seed)` and nothing else random.
4. Run `find_goal_configs` with all movable mirrors available. Reject if there is no solution, or if the best solution uses fewer than `min_mirrors_in_solution`.
5. Pick a solution. Prefer more beam turns, then more varied segments.
6. **Scramble**: keep `keep_in_place` mirrors (like the PDF, where 2 of 4 stay put). Move the others 2–6 squares away and/or rotate them. Reject if the starting layout wins, hits a trap or lights a target.
7. **Trap crystals only where wrong ideas go** (review 2026-12-17): the tempting layouts are every part of the answer built in any order, and from each of those one push or turn of one mirror, with plates stood on or not. Put traps on the walls those beams end on, most frequent first; never on the starting or final beam's end. Too few such walls rejects the room (no random spares). Traps are fitted to the planner's cheapest answer: if it differs from the route the room was built around, place them again and check the answer is unchanged.
7a. **Stained glass takes effort**: it goes on the solved beam after the scramble, never on the starting beam.
7b. **Platform plates are risky**: a platform's plate is on a square the beam crosses, while it is held, in some order of work, and off the final beam.
7c. **Decoy fixed mirrors** (`decoy_mirrors`): fixed mirrors the answer doesn't use, on a tempting beam (else where they look usable), turned to send it across the room. Added last, to an otherwise accepted room; a spot is kept only if the planner proves the same cheapest cost, and the traps are placed again around it.
7e. **Glass windows** (user, 2026-12-17): `glass` counts windows, placed before the route: runs of 2–4 squares of a one-square-thick wall, wall at both ends, floor on both sides. The answer may pass through one or not, like a decoy; windows are exempt from the idle-terrain check.
7f. **Targets anywhere** (user, 2026-12-17): a target lights from every open side. It is usually set into a wall, inside walls included; sometimes (`FREE_TARGET_SHARE`) the route's last leg stops at a free-standing target mid-room, which blocks beams, people and mirrors like a pillar. A free target that gives a shortcut falls back to the wall target.
7g. **Brutal** (user, 2026-12-17: the review room took 30 seconds): near misses must hold up for 3 mirrors (`near_miss_depth = 3`, 3+ of them); the decoy fixed mirror goes where the most near misses use it; `order_traps`: at least this many part-built answers (some of the answer's mirrors in place, the rest where they start) set off a trap, and trap walls reached that way weigh 3× when placing traps.
7h. **Speed** (audit 2026-12-17): `_Layout.board` parses the room once per change and swaps mirrors in (falls back to a full parse when a mirror stands on a piece or two share a square; `CHECK_BOARDS` compares every board with a full parse, used by a test). Right after the scramble, a room `EARLY_MARGIN` (1) or more near misses short of `min_near_misses` is rejected before traps, glass and the rest are placed; later pieces raised the count by at most 1 without gates (measured), so rooms with gates skip this. Together about 2× faster at Brutal. Filters are kept off squares where mirrors start (one under a mirror was lost).
7i. **Routes steered away from shortcuts** (2026-12-17): most random routes ended where 1–2 mirrors could light the target. Per beam source, `_mirror_costs` finds how many mirrors reach each square (beam paths reverse, so from a statue too). The walk's last turn only goes where the route ends on a wall needing `min_bends`+; if none, it turns again (up to the room's mirrors). Every turn but the last looks one run ahead for a free square. Features went from about 1 room per 800 attempts to 4 of 4 seeds in 3–25 s.
7d. **Default mirrors are push-only or turn-only**: `turnable_mirrors` defaults to 0; presets use a `pivot` mirror for turning. Turn-only mirrors count toward the mirrors the party must move. The generator scrambles at least 12 actions deep (`SCRAMBLE_FLOOR`) even when `min_actions` is lower, because shallower scrambles leave too few near misses.
8. **Feature extras**: colour filters (put one on the solution path, give the target that colour, add a decoy target of another colour), plates (a static mirror on the path that needs a plate rotation, with the plate off the final beam), enemies (on floor cells within 2 squares of the beam in the starting, middle or final state).
8a. **Reasoning checks** (difficulty levels, agreed with the user 2026-12-17). Difficulty is how much working out the room takes, not how many pushes. A near miss's *depth* is how many mirrors go in before it visibly fails. `min_near_misses`/`max_near_misses` count near-miss ideas of depth `near_miss_depth` or more. `step_by_step`: the party works from the light source, trying at each square along the first ray whether a mirror there starts a route. `works` = the first promising square along the beam starts a real route, and building the real route from the source one mirror at a time (in beam order) never sets off a trap. `fails` = the first promising square is a near miss. Levels: Easy = works, no near misses of depth 2+; Medium = 2–3 of depth 2+; Hard = 3+ and fails; Brutal = 5+ and fails. How long the encounter takes (combat rounds, pushes) is a separate setting.
8a′. **Three levels** (user, 2026-12-17: "drop easy, and move everything down 1 difficulty label"). Easy = the old Medium, Medium = the old Hard, Hard = the old Brutal (7g). The page's main **Generate** draws random settings for the chosen difficulty, length and party size (`mirrorgen/levels.py`, `level_settings`): any room shape (a gap shape with a gate), 21–25 × 13–15, 1/2/3 features from stained glass, platform, gate, window, pits and track mirror, 2/3/4 trap crystals give or take one, at Hard a fixed mirror and a decoy fixed mirror. A draw gets 200 attempts and is never loosened; when it fails a new draw replaces it, up to 8. The settings come back complete (defaults spelt out) so the custom form remakes the same room.
8a″. **Designed deception** (prototype for Hard, `difficulty.design`; user, 2026-12-17: "find a smarter generation approach rather than brute forcing with more requirements"). Each piece is placed for a job, and the reasoning is checked from both ends:
   - Working back from the target: `near_miss.reversed_boards` runs the room backwards (the target fires out of each side it lights from; the source becomes the target). The first promising square back must not start the answer (`backward_idea`), and lures (pits) are planted in the reversed room too.
   - Near misses know colour: a route that reaches a lit side without the stained glass the target needs is a "wrong colour" near miss, not a real route.
   - Stained glass goes on the solved-beam square the most tempting layouts split from (they follow the answer part way, then leave it before the glass).
   - A gate's plate goes where a tempting layout's beam crosses (`_place_gates(risky=True)`).
   - Decoy fixed mirrors go only where a wrong route sends the beam; with none, the room is rejected.
   - Hard asks for 2 wrong-order traps.
   - Working back follows fixed and pivot mirrors (they decide the beam's way on; review of room 50240: a pivot beside the target gave the route away and the check had stopped at it). Designed glass stays more than 3 squares from the target.
   - Lures (pits on another route's last turn) are only planted on routes long enough to fail after `near_miss_depth` mirrors, so each counts at Hard.
   - Early rejects: rooms with gates are checked too (margin 3); without gates or glass, working back from the target is checked right after the scramble.
   - The page searches for a random room in up to 4 helper workers at once and shows the first found.
   - A spare pivot mirror beside the solved beam that the answer must leave as it starts (`spare_pivot_mirrors`; a spare on a track made rooms too rare, since the near-miss count treats a track mirror as free to stand anywhere).
   - False routes are closed off one idea at a time: up to 3 pits on that first bend's cheapest routes (latest turn the answer doesn't use) until none works; otherwise the pits are taken back. A route's last turn is nearly always the answer's own last mirror, so the old "pit on the last turn" never planted anything.
   - Near-miss searches are cached by board contents (the same room is searched many times while it is built).
   - Hard rooms without a gate get 4–6 inside walls: fewer routes to close off.
   Measured 2026-12-18: 6/6 Hard seeds, 6–297 s (about 112 s) on one CPU.
   - Rooms with too few near misses are rejected straight after the false routes are planted, before the scramble (mirrors free to stand anywhere; a margin as for the other early checks). Measured: 6/6 seeds, 9–155 s (about 80 s). Up to 5 pits per idea was slower (about 110 s).
   - Review of room 196 (2026-12-18): Hard keeps no answer mirror in place (`keep_in_place = 0`); mirrors the answer doesn't use stand within 2 squares of the solved beam (all levels, when there is room); designed rooms put the stained glass in a one-square passage the answer runs through when there is one. Measured on 12 seeds, 6 at a time: same pass rate as before (10/12) and a similar time.
   - Tried 2026-12-18 and dropped (6 Hard seeds each, against about 80 s): inside walls fitted after the answer route, scored against shortcuts and then against other working routes (slower, one seed failed); pillars cutting a false idea's other routes (no gain); a first beam straight of 6+ squares (seed 1 failed at 454 s); a repair loop of up to 60 small pit/pillar edits on the lines false routes use, on rooms short of near misses (all short rooms: about 260 s; only rooms with 1–2: about 139 s; it fixed 3 of 9 rooms with 1–2). Most rooms come out of planting with no near miss at all, so editing near-good rooms can't help them.
   Next: build the false routes first (choose 2–3, then place the piece that makes each fail) instead of finding them after the scramble.
8b. **Loosening** (web page only; ruled by the user 2026-12-17: "it's ok to drop things a little, but if I'm asking for Brutal and you give me Easy, I'd prefer a failure"). Every `relax_after` failed attempts (default 100), one optional element is removed: an inside wall, half the stone pillars, a track mirror (made a plain mirror pillar), a pit, a glass wall or a platform, or 0.1 of beam spread when spread is the problem; the most common rejection reason picks which goes first. The difficulty asked for is never lowered: level settings, encounter length, trap crystals, decoys and mirrors that turn stay as set. With nothing optional left, the attempts run out and generation fails. The page lists what was removed. The command line never loosens.
9. Compute the cheapest plan from the start (6.2) and the safety report (6.3). Accept if `min_actions ≤ cost ≤ max_actions`. Otherwise retry, up to `max_attempts`, then raise `GenerationFailed` with counts of why attempts were rejected.

### 6.5 Performance budgets (enforced by tests)
- `trace` on 23×15: < 2 ms.
- `find_goal_configs` with 4 movable mirrors on the Hall fixture: < 2 s.
- `plan_pushes` on the Hall fixture: < 2 s.
- `generate` for one default puzzle: < 15 s.

---

## 7. Output

For each puzzle, `out/<name>-<seed>/` holds:
- `puzzle.json`: the full Board plus the solution plan. Loading it back gives an identical board (round-trip test).
- `initial.txt`, `solution.txt`: ASCII maps with the beam drawn as `-` and `|`, and `+` where it turns.
- `initial.svg`, `solution.svg`: black-and-white, grid with A/1 labels.
  - Walls and stone pillars: solid black squares (ruled by the user, 2026-12-16; pillars have no key entry). Pits: cross-hatching. Glass: double line. Enemies are not drawn; the GM notes list them.
  - Movable mirror: triangle outline with a **thick** mirror face. Static mirror: filled triangle. Reflective wall: thick line on the wall. Track cells: dotted outline.
  - Emitter: eye with an arrow. Target: ★ with a tick on its accepting side. Trap: ◇. Plate: small square. Enemies: E1, E2…
  - Beam: thick line. Colours use dash patterns plus a legend, because the drawing is black and white.
  - The solution map also shows each moved mirror's starting cell as a dashed ghost, with an arrow to its new cell.
- `gm_notes.md`: the read-aloud text (template), the rules (damage, trap blast, pushes at half speed), the move list in labels (*"Mirror C: push E from C7 (1), then N from E8 ×4; rotate twice to face SE"*), the safe order, warnings about dangerous orders, squares the beam covers at the start, estimated combat rounds for the party, and enemy start squares.

Config (`configs/default.toml`):
```toml
name = "hall"
seed = 42
count = 5

[room]
template = "octagon"      # rectangle | octagon | partition
width = 23
height = 15
corner_cut = 3
doors = ["N", "S"]
entry = "N"
exit_door = "either"      # locked: the target opens an exit door | open | either: chosen per puzzle
interior_walls = 3        # straight wall segments inside the room
wall_length = [3, 6]      # shortest and longest segment

[pieces]
emitters = 1
targets = 1
movable_mirrors = 4
track_mirrors = 0
static_mirrors = 0
reflective_walls = 0
splitters = 0
filters = 0
plates = 0
pillars = 6
pits = 0
glass = 0
trap_crystals = 4
enemies = 0

[rules]
allow_pull = false
beam_crossing = "allowed"        # allowed | forbidden
diagonal_walls_reflect = false
max_players_on_plates = 1

[difficulty]
min_actions = 4
max_actions = 30
party_size = 4            # PCs, for the combat rounds estimate
speed = 6                 # squares a turn (30 ft)
min_rounds = 3            # combat rounds for the party to carry out the solution
max_rounds = 5
min_mirrors_in_solution = 3
keep_in_place = 1
max_attempts = 500
```

---

## 8. Milestones with test lists (write each test first)

Each milestone: write its tests → watch them fail → implement → all green → refactor.
`uv run pytest -q` must pass at the end of every milestone.

### M0: Project skeleton
- `uv init`, package `mirrorgen`, dev dependencies `pytest` and `hypothesis`, `python -m mirrorgen --help` works.
- Test: the package imports, and the CLI help exits 0.

### M1: Geometry and ASCII parsing
- `Dir.reverse`, `cw`, `ccw` for all 4 directions. `Diag.cw` cycles through all 4 and returns to the start.
- Labels: `A1 ↔ (0,0)`, `W15 ↔ (22,14)`, `Z1 ↔ (25,0)`, `AA1 ↔ (26,0)`. Lowercase input is accepted. `A0`, `1A` and `""` raise errors.
- Round trip: `to_ascii(parse_ascii(m, p)) == m` for every fixture.
- Errors name the cell: unknown char, ragged rows, missing facing, duplicate mirror letter, `*` without crystals, track not containing the start cell, crystals in one cell with overlapping faces, missing or duplicate `@`.
- The Hall fixture parses: 4 movable mirrors, 2 reflective walls, 5 crystals, emitter at V8 facing W.

### M2: Beam tracing
- **Reflection table**: all 16 facing × travel cases from section 2.3, parametrized.
- A straight beam stops at a wall, at a pillar, at a closed door, at a raised platform, and at the back of a mirror.
- A beam passes over a pit, through glass, over a plate (and does not press it), over a lowered platform, and through enemy cells.
- A filter changes the colour. Two filters in a row: the last one wins. The changed colour shows in `cells`.
- Target hit from its accepted side → lit. From another side → absorbed, not lit. Wrong colour → `wrong_colour`, not lit.
- Two crystals in one cell (Hall I8): from the west → target lit; from the east → trap triggered.
- `!` trap hit from each of the 4 directions → triggered.
- An emitter facing straight into a wall → zero-length beam, no crash.
- The beam re-enters its own emitter → absorbed.
- Splitters: both branches traced; both orientations, from all 4 sides; one branch lights a target while the other triggers a trap → not solved.
- **Loop**: a splitter feeding a ring of 4 mirrors → terminates, `looped = True`, finishes fast.
- A beam leaving the grid edge (a room with no wall) → ends with reason `"edge"`.
- Two emitters: crossing detected. The same emitter crossing itself is not a crossing. With `beam_crossing="forbidden"` a crossing means not solved.
- A plate held → its static mirror is rotated, and the trace changes accordingly.
- Reflective wall at J4 behaves like a static SE mirror.
- **Hall golden test**: the starting beam path is exactly U8…S8, S7…S4, R4…J4, J5…J12, K12…U12 (the emitter cell V8 is not included), and it ends at V12 (wall).
- Hall with the PDF solution applied → target lit, no traps.
- Property (hypothesis): on random small boards with random pieces, `trace` always terminates within the step cap.
- Property: with mirrors only (no splitters or filters), re-tracing from the end point in the reverse direction follows the same cells backwards.
- Speed: the Hall trace takes < 2 ms (average of 100 runs).

### M3: Goal search
- Emitter already aimed at the target → one solution needing 0 mirrors.
- An L-shaped room needing 1 mirror → finds it, with the correct facing.
- A target that only accepts from the west, with the beam arriving from the east → the solution goes round (≥ 2 mirrors).
- Target walled in by pillars → empty list, returned in < 1 s.
- Never uses more mirrors than exist. Never places on a pit, glass, plate, filter, door, emitter or occupied cell. Track mirrors only on their track.
- A mirror left in place that would block the final beam → the result parks it elsewhere, or the layout is rejected.
- One mirror whose face is hit from both of its accepting directions by two splitter branches → found.
- A plate needed to rotate a static mirror → the solution has `plates_held = {that plate}`.
- With `allow_blocking_placements`, blocking a splitter branch heading for a trap → found.
- Hall: at least one solution. Each solution, when applied and traced, wins (the check is independent: use `trace`, not the solver's own bookkeeping). The PDF solution's layout is in the results.
- Deterministic: same board → same ordered results.
- Speed: Hall < 2 s.

### M4: Push planner (needs judgement; see section 9)
- Push into a wall, pillar, pit, glass or another mirror → not a legal move.
- A mirror in a corner (walls on two sides) can't be pushed out → `Infeasible`.
- A mirror against a wall can only slide along it.
- The pusher can't reach the push side (mirror sealed in by pillars) → `Infeasible`.
- `allow_pull=true` solves a case that is `Infeasible` with pushes only.
- A track mirror never leaves its track.
- Rotation needs a reachable neighbour. A mirror boxed in with no free neighbour can't be rotated → `Infeasible`.
- Optimal: on 3 small hand-solved boards, the plan cost equals the known minimum.
- With the node limit set to 10 on a solvable board → `Unknown`, never `Infeasible`.
- Replaying the plan with an independent push simulator reaches the goal exactly, and every move is legal.
- Hall: there is a plan, and its cost is ≤ 12.

### M5: Safety and order
- Hall: the order "B, then C, then D" triggers the C3 trap at the step where B reaches S3. `safest_order` returns an order with C before B and no triggers.
- A constructed board where every order triggers a trap → returns the order with the fewest triggers, plus a warning naming the step and the trap.
- Pusher-in-beam steps are reported (Hall: pushing B north from S5).
- A held plate whose cell the beam crosses → warns that the player on the plate takes damage.
- The safety report never changes the end layout (it only reorders).

### M6: Renderers, JSON, GM notes
- ASCII render of the Hall start and solution matches stored snapshots.
- SVG is well-formed XML (parse it with `xml.etree`). It has the expected number of mirror, pillar and crystal groups. The same input always gives the same bytes.
- Solution SVG has one ghost and one arrow per moved mirror.
- `puzzle.json` round trip gives an identical Board and plan.
- GM notes contain each move with labels, the safe order, the warnings, and the rounds estimate (`ceil(pushes / 3)`).
- Snapshots are regenerated only with `--update-snapshots`.

### M7: Generator (needs judgement; see section 9)
- Config validation: `min_actions > max_actions`, negative counts, a room too small for its pieces, or an unknown template → clear errors.
- Same config and seed → identical `puzzle.json`. A different seed → a different puzzle.
- **Invariants over 30 seeds** (mark slow), for every generated puzzle:
  - solvable (re-checked by `find_goal_configs` and the plan replayed independently);
  - the start doesn't win, light a target or trigger a trap;
  - no trap lies on the final beam;
  - cost within `[min_actions, max_actions]`;
  - the requested number of each piece is present;
  - every mirror is reachable or pushable as the plan says.
- After `max_attempts` with impossible settings → `GenerationFailed` with rejection counts.
- Templates: octagon corners are cut by `corner_cut`; partition has a solid middle wall with reflective ends when `diagonal_walls_reflect` is set.

### M8: Features, one at a time (each has solver + generator + render tests)
0. Interior walls (added after reviewing the first samples: rooms looked too open, which also made puzzles easy). Tests: the requested number of straight segments, each within `wall_length`; every floor square reachable from the entry; segments never touch each other, the doors, the entry or the cut corners; spurs touch the outer wall at one end only; same seed, same walls.
1. Static mirrors and reflective walls.
2. Track mirrors.
3. Pits and glass walls.
4. Colour filters with coloured targets and doors (decoy target of another colour; red door opens only for a red beam).
5. Beam splitters with two targets.
6. Pressure plates (rotate a static mirror, raise or lower a platform, open a door). GM notes say "one PC must stand on M9".
7. Two emitters with `beam_crossing="forbidden"`.
8. Enemies placed near the beam's path at the start, middle and end, listed in GM notes.

How the generator places them (as built): static mirrors and reflective walls are mirrors the chosen solution uses, frozen in place (a reflective wall must have a wall behind it). A pressure plate starts its static mirror turned away; holding the plate turns it back. A filter goes on the solved beam and the first target takes its colour; further filters are decoys off the beam. A track mirror is scrambled along one line, which becomes its track. With two targets, the generator builds the solution directly (mirrors placed one at a time on the live beam) and puts the targets where the beams end, because random layouts almost never light two targets. The first splitter sits in the source's opening run. The cheapest plan must really use every fixed mirror, track mirror, plate and splitter, or the attempt is rejected. The generator also rejects a start beam that crosses the party's entry square.

Added 2026-12-16: a coloured target makes the exit a coloured door (the notes and the map say which colour opens it). A decoy crystal (`decoys`, needs `filters`) sits in a wall where a near miss sends a beam of another colour than the target needs. A platform (`platforms`) sits raised on the solved beam, with a plate off the beam that lowers it. A gate (`gates`) closes a 1–3 square gap in a wall so that the party cannot reach a mirror the solution moves, with a plate on the party's side that opens it. Every plate must be needed: held by a PC in the cheapest plan, or by a mirror the plan pushes onto it. Every map has a key to the symbols on it, and colours are two letters (Gr green, Go gold, Re red, Bl blue).

Added 2026-12-16, after reviewing generated puzzles ("the laser barely covers any vertical distance", "way too easy"): with one beam source, one target and no splitter, the generator builds the solution instead of searching random layouts. It walks a beam route from the source (or back from the statue, then puts the source where the route ends), with a mirror at each bend, and puts the target where it ends. Then it checks, besides everything above:
- `min_bends` (default 4): the fewest mirrors that could light the target, placed anywhere a mirror can stand, with all plates held, fixed mirrors counted as free turns and movable mirrors ignored. Fewer means a shortcut, and the room is redrawn.
- `min_moved_mirrors` (default 3): mirrors the cheapest plan pushes or turns.
- `min_spread` (default 0.5): the solved beam crosses at least this share of the room's rows, and of its columns.
A gate can also come from closing the room's other openings (wall, or a glass window where a beam passes) until the gate shuts off a mirror the plan moves; every square must be reachable once the gate opens. Mirrors can't cross door squares, so that mirror starts and ends on the gate's far side. The planner gives up on a room after 40 goal layouts, or after 3 that run out of nodes before any plan is found.

Added 2026-12-16, after a second review ("fun terrain but nothing done with it", "how do I know what the two pressure plates do?", "decoy crystal is pointless"):
- Every pit, glass wall and pillar plays a part (`idle_cells`): on or beside a beam the party sees (at the start or after any move of the cheapest plan), or beside a square a mirror stands on along the way, or (pillars) removing it would let fewer mirrors light the target. Pits and glass are placed beside the solved beam; idle pillars are moved beside a beam.
- Pressure plates are numbered on the map; the key has one entry per plate ("Plate 1: opens the gate"), and the GM notes use the same numbers.
- Presets: no decoys; each has stained glass or a mirror on a track; at least 8 actions. Random settings pick 1–2 features plus stained glass or a track mirror, never decoys, and allow up to 6 combat rounds (mixes with 4 mirrors to move, or 3 features, took minutes to find).
- The wrong-order warnings name the moves ("Push B N from G5 straight after ..."), not a step number from an order the notes don't show.

---

## 9. Notes for the implementing agent

- **Section 2 is the spec.** If a test and section 2 disagree, or a rule is unclear, stop and ask. Don't change a rule or weaken a test to get green. Add the question to section 3.
- Strict TDD: one test (or one parametrized group) at a time, red → green → refactor. No code without a failing test first.
- Tests check behaviour through public functions, not private helpers.
- Verify solutions **independently**: always re-apply the layout and call `trace`. Never trust the solver's own bookkeeping.
- Determinism: use only `random.Random(seed)` instances passed down explicitly. Iterate in sorted order over sets and dicts wherever the order affects output.
- Keep runtime stdlib-only.
- Mark slow tests `@pytest.mark.slow`. The default run (`uv run pytest -q -m "not slow"`) must stay under 30 s.
- Model choice: Sonnet can do M0–M3, M5, M6 and most of M8 straight from this plan. M4 (push planner) and M7 (generator) involve search design and tuning: run those with the default model, or have it review Sonnet's work at the end of each.
