"""GM notes in Markdown: rules, setup, the move list in a safe order, and warnings."""

from __future__ import annotations

from mirrorgen.board import Terrain
from mirrorgen.geometry import Dir, pos_to_label
from mirrorgen.puzzle import Puzzle
from mirrorgen.render_svg import plate_numbers

L = pos_to_label
WALL_NAME = {Dir.E: "west", Dir.W: "east", Dir.S: "north", Dir.N: "south"}  # emitter fires away from its wall
TURN = {"cw": "clockwise", "ccw": "anticlockwise"}
WORD = {Dir.N: "north", Dir.E: "east", Dir.S: "south", Dir.W: "west"}


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _runs(plan):
    """Group consecutive identical actions on one mirror: (first action, count)."""
    out = []
    for a in plan:
        if out and out[-1][0].mirror_id == a.mirror_id and out[-1][0].kind == a.kind and out[-1][0].dir_or_turn == a.dir_or_turn:
            out[-1][1] += 1
        else:
            out.append([a, 1])
    return out


def _move_line(a, n: int) -> str:
    times = f" ×{n}" if n > 1 else ""
    if a.kind == "rotate":
        return f"Mirror {a.mirror_id}: rotate {TURN[a.dir_or_turn]}{times} (stand on {L(a.pusher_from)})"
    return f"Mirror {a.mirror_id}: {a.kind} {WORD[a.dir_or_turn]}{times} (start from {L(a.pusher_from)})"


def _beam_ranges(beam) -> str:
    parts = [f"{L(s.start)}–{L(s.end)}" for s in beam.segments]
    ends = ", ".join(f"{why} at {L(pos)}" for pos, why in beam.ends)
    return f"{' → '.join(parts) or 'nowhere'}; it stops at the {ends}"


def _effects(b, plate) -> str:
    parts = []
    for e in plate.effects:
        if e.kind == "rotate_mirror" and e.target in b.mirrors:
            m = b.mirrors[e.target]
            after = m.facing
            for _ in range(e.steps % 4):
                after = after.cw
            times = f" ×{e.steps}" if e.steps > 1 else ""
            parts.append(f"fixed mirror {m.id} turns clockwise{times} (from {m.facing.name} to {after.name})")
        elif e.kind == "open_door":
            parts.append(f"the {e.target} opens" if e.target.startswith("gate") else f"the {e.target} door opens")
        elif e.kind == "raise_platform":
            parts.append(f"the platform at {e.target} rises")
        elif e.kind == "lower_platform":
            parts.append(f"the platform at {e.target} sinks")
    return " and ".join(parts) or "nothing happens"


def _rounds_line(p) -> str:
    est = p.rounds()
    work = ", ".join(f"{mid} {_count(n, 'turn', 'turns')}" for mid, n in est.turns.items())
    plate = f" One of them stays on the pressure plate." if est.plate_holders == 1 else (
        f" {est.plate_holders} of them stay on pressure plates." if est.plate_holders else "")
    return (f"In combat, {est.party_size} PCs who know the answer need about {_count(est.rounds, 'round', 'rounds')}, "
            f"starting from the entry and working on different mirrors at once (PC turns per mirror: {work}).{plate} "
            "Working out the answer, fighting, and waiting for the safe order all add to that.")


def _goal_lines(targets) -> list[str]:
    doors = sorted({t.opens for t in targets if t.opens})
    if doors:
        return [f"- Lighting the target crystal opens the {' and '.join(doors)} door{'s' if len(doors) > 1 else ''}."]
    return ["- The doors are open. Lighting the target crystal is the goal: decide what it does "
            "(a hidden vault opens, a ward falls, the statue gives up its treasure)."]


def _turning_line(movable) -> str:
    """Which pillars can be pushed and which can be turned (PLAN section 2: by default a
    pillar can be pushed but not turned)."""
    turners = [m.id for m in movable if m.turnable and m.kind != "pivot"]
    pivots = [m.id for m in movable if m.kind == "pivot"]
    line = "- Each mirror pillar weighs 300 lb and is pushed, never carried: one square per push."
    if not turners and not pivots:
        return line + " The pillars are set in their bases: none of them can be turned."
    if turners:
        names = " and ".join(turners) if len(turners) <= 2 else ", ".join(turners[:-1]) + " and " + turners[-1]
        line += f" Only {names} {'turns' if len(turners) == 1 else 'turn'} on {'its' if len(turners) == 1 else 'their'} base (marked ↻): a quarter turn at a time from a neighbouring square."
    if pivots:
        names = " and ".join(pivots)
        line += f" {names} {'is' if len(pivots) == 1 else 'are'} bolted to the floor and can't be pushed, but {'turns' if len(pivots) == 1 else 'turn'} the same way."
    if not turners:
        line += " The others can't be turned."
    else:
        line += " The rest can't be turned."
    return line


def gm_notes(p: Puzzle) -> str:
    b = p.board
    report = p.safety()
    final = p.final_board()
    rotations = p.cost - p.pushes
    targets = [c for c in b.crystals if c.role == "target"]
    traps = [c for c in b.crystals if c.role == "trap"]
    movable = sorted((m for m in b.mirrors.values() if m.kind in ("movable", "track", "pivot")), key=lambda m: m.id)
    fixed = sorted((m for m in b.mirrors.values() if m.kind in ("static", "reflective_wall")), key=lambda m: m.id)

    title = p.name + (f" (seed {p.seed})" if p.seed is not None else "")
    lines = [f"# {title}", ""]

    walls = sorted({WALL_NAME[e.dir] for e in b.emitters})
    lines += ["## Read-aloud", "",
              f"> This large, echoing room is lit by a beam of acidic green fire that blazes from the eye of a "
              f"horrific statue on the {' and '.join(walls)} wall. {len(movable)} triangular pillars stand about the "
              f"room, each with a mirror on one face. Somewhere a pale crystal glitters.", ""]

    lines += ["## Rules", "",
              "- The beam is always on. A creature that moves through the beam, or starts its turn in it, takes 2d10 acid damage.",
              "- If the beam hits a trap crystal, it explodes: creatures within 20 feet make a DC 14 Constitution saving throw, taking 3d10 acid damage on a failure.",
              *_goal_lines(targets),
              _turning_line(movable),
              "- In combat a creature gets one free action a turn to move with a pillar or to turn a mirror to any facing (not both). "
              "Walking and pushing share its movement, and pushing costs double: at 30 ft a creature next to a pillar can push it 3 squares, or walk 2 and push 2."]
    if b.plates:
        lines.append("- A pressure plate works only while a creature or a mirror pillar stands on it.")
    if any(t is Terrain.PIT for row in b.terrain for t in row):
        lines.append("- A mirror pillar pushed into a pit falls in and is lost for good. A pit square has room for only one.")
    if any(m.kind == "track" for m in b.mirrors.values()):
        lines.append("- A mirror on a track can only be pushed along its track (it can still be turned).")
    lines.append("")

    lines += ["## Setup", "",
              f"- The party enters at {L(b.entry)}."]
    exits = {t.opens: t.colour for t in targets if t.opens}

    def where(did: str) -> str:
        cells = sorted(b.doors.get(did, ()), key=lambda p: (p[1], p[0]))
        return f" ({L(cells[0])}–{L(cells[-1])})" if len(cells) > 1 else (f" ({L(cells[0])})" if cells else "")

    for did, colour in sorted(exits.items()):
        if colour:
            lines.append(f"- The {did} door{where(did)} is a {colour} door: it stays locked, and opens only when the target crystal is lit {colour}.")
        else:
            lines.append(f"- The {did} door{where(did)} stays locked until the target crystal is lit.")
    for did in sorted(d for d in b.doors if d.startswith("gate") and d not in exits):
        lines.append(f"- The {did}{where(did)} is shut. It blocks the beam and the way through.")
    for y in range(b.height):
        for x in range(b.width):
            if b.terrain[y][x] is Terrain.PLATFORM:
                state = "starts raised: it blocks the beam and the way" if (x, y) in b.raised_platforms else "starts lowered: the beam and creatures pass over it"
                lines.append(f"- Platform at {L((x, y))} {state}.")
    for e in b.emitters:
        lines.append(f"- The beam fires {WORD[e.dir]} from the statue at {L(e.pos)}" + (f" ({e.colour})." if e.colour != "green" else "."))
    for t in targets:
        sides = " or ".join(sorted(WORD[d.reverse] for d in t.faces))
        colour = f", needs a {t.colour} beam" if t.colour else ""
        lines.append(f"- Target crystal at {L(t.pos)}, lit only by a beam arriving from the {sides} side{colour}.")
    for dc in (c for c in b.crystals if c.role == "decoy"):
        sides = " or ".join(sorted(WORD[d.reverse] for d in dc.faces))
        lines.append(f"- Decoy crystal at {L(dc.pos)}: a {dc.colour} beam arriving from the {sides} side lights it, and nothing happens.")
    if traps:
        target_cells = {t.pos for t in targets}
        names = [L(t.pos) + (" (back of the target)" if t.pos in target_cells else "") for t in traps]
        lines.append(f"- Trap crystals at {', '.join(names)}.")
    for m in fixed:
        lines.append(f"- Fixed mirror {m.id} at {L(m.pos)}, facing {m.facing.name}" + (" (part of the wall)." if m.kind == "reflective_wall" else "."))
    numbers = plate_numbers(b)
    for pl in b.plates:
        lines.append(f"- Pressure plate {numbers[pl.id]} at {L(pl.pos)}: while a creature or a mirror pillar stands on it, {_effects(b, pl)}.")
    for pos, colour in sorted(b.filters.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        lines.append(f"- {colour.capitalize()} stained glass at {L(pos)}: a beam passing through it turns {colour}.")
    for sp in b.splitters:
        lines.append(f"- Beam splitter at {L(sp.pos)} ({sp.orient}): the beam carries straight on and a copy turns off it.")
    for en in b.enemies:
        lines.append(f"- Enemy {en.id}{' (' + en.kind + ')' if en.kind else ''} starts at {L(en.pos)}.")
    lines += ["", "| Mirror | Starts at | Facing | Ends at | Facing |", "|---|---|---|---|---|"]
    for m in movable:
        f = final.mirrors[m.id]
        name = m.id
        if m.kind == "track" and m.track:
            cells = sorted(m.track, key=lambda q: (q[1], q[0]))
            name += f" (track {L(cells[0])}–{L(cells[-1])})"
        end = L(f.pos) + (" (in the pit)" if m.id in final.fallen_mirrors else " (on the plate)" if f.pos in b.plate_at else "")
        lines.append(f"| {name} | {L(m.pos)} | {m.facing.name} | {end} | {f.facing.name} |")
    lines += ["", "Facing is the direction the mirror face looks; the beam turns 90° off the face and is blocked by the back.", ""]

    lines += ["## At the start", "", f"The beam runs {_beam_ranges(report.start)}.", ""]

    proof = "the proven cheapest" if p.proven_cheapest else "the best found (a cheaper one may exist)"
    lines += ["## Solution", "",
              f"Cheapest solution: {p.cost} actions ({_count(p.pushes, 'push', 'pushes')}, {_count(rotations, 'quarter turn', 'quarter turns')}), {proof}.", "",
              _rounds_line(p), ""]
    if p.plates_held:
        numbers = plate_numbers(b)
        cells = [f"plate {numbers[pl.id]} at {L(pl.pos)}" for pl in b.plates if pl.id in p.plates_held]
        if len(cells) == 1:
            lines += [f"One PC must stand on {cells[0]} for the solution to work.", ""]
        else:
            lines += [f"{len(cells)} PCs must stand on the plates, one each on {' and '.join(cells)}, for the solution to work.", ""]
    extras = []
    for m in movable:
        f = final.mirrors[m.id]
        if m.id in final.fallen_mirrors:
            extras.append(f"Mirror {m.id} falls into the pit at {L(f.pos)} and is lost: it was in the way.")
        elif f.pos in b.plate_at:
            extras.append(f"Mirror {m.id} ends on the pressure plate at {L(f.pos)} and holds it down, so nobody has to stand there.")
    if extras:
        lines += extras + [""]
    runs = _runs(p.plan)
    lines += ["### Moves, in a safe order", ""]
    lines += [f"{i}. {_move_line(a, n)}" for i, (a, n) in enumerate(runs, 1)]
    lines += ["", f"Afterwards the beam runs {_beam_ranges(report.final)}.", ""]
    move_of = [i for i, (_, n) in enumerate(runs, 1) for _ in range(n)]  # action index -> move number
    warnings = []
    for st in report.steps:
        if st.traps:
            warnings.append(f"Move {move_of[st.step - 1]}: the beam hits the trap at {', '.join(L(c) for c in st.trap_cells)}. No safer order exists.")
    burned = sorted({(move_of[st.step - 1], L(st.pusher)) for st in report.steps if st.pusher_in_beam})
    for move, cell in burned:
        warnings.append(f"Move {move}: whoever pushes ends up in the beam at {cell} (2d10 acid).")
    warnings += [w for w in report.warnings if not w.startswith("Step ")]  # pressure plates
    if warnings:
        lines += ["### Warnings", ""] + [f"- {w}" for w in warnings] + [""]
    if report.dangers:
        lines += ["### If the players get the order wrong", ""] + [f"- {d}" for d in report.dangers] + [""]
    return "\n".join(lines)
