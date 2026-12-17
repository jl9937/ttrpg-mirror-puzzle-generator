"""Puzzle <-> JSON. Cells are written as labels (`S8`), directions and facings by name."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from mirrorgen.board import Board, Crystal, Effect, Emitter, Enemy, Mirror, Plate, Splitter, Terrain
from mirrorgen.geometry import Diag, Dir, label_to_pos, pos_to_label
from mirrorgen.pushing import Action
from mirrorgen.puzzle import Puzzle
from mirrorgen.rules import Rules
from mirrorgen.solver import GoalConfig

VERSION = 1
L = pos_to_label
P = label_to_pos


def _dirs(ds) -> list[str]:
    return sorted(d.name for d in ds)


def board_to_dict(b: Board) -> dict[str, Any]:
    return {
        "width": b.width,
        "height": b.height,
        "terrain": ["".join(t.value for t in row) for row in b.terrain],
        "entry": L(b.entry),
        "emitters": [{"id": e.id, "pos": L(e.pos), "dir": e.dir.name, "colour": e.colour} for e in b.emitters],
        "mirrors": [
            {"id": m.id, "pos": L(m.pos), "facing": m.facing.name, "kind": m.kind,
             "track": sorted(L(p) for p in m.track) if m.track is not None else None, "turnable": m.turnable}
            for m in sorted(b.mirrors.values(), key=lambda m: m.id)
        ],
        "splitters": [{"id": s.id, "pos": L(s.pos), "orient": s.orient} for s in b.splitters],
        "crystals": [
            {"id": c.id, "pos": L(c.pos), "role": c.role, "faces": _dirs(c.faces), "colour": c.colour, "opens": c.opens}
            for c in b.crystals
        ],
        "filters": {L(p): colour for p, colour in sorted(b.filters.items(), key=lambda kv: (kv[0][1], kv[0][0]))},
        "plates": [
            {"id": p.id, "pos": L(p.pos), "effects": [asdict(e) for e in p.effects]} for p in b.plates
        ],
        "doors": {d: sorted(L(p) for p in cells) for d, cells in sorted(b.doors.items())},
        "enemies": [{"id": e.id, "pos": L(e.pos), "kind": e.kind} for e in b.enemies],
        "raised_platforms": sorted(L(p) for p in b.raised_platforms),
        "open_doors": sorted(b.open_doors),
    }


def board_from_dict(d: dict[str, Any]) -> Board:
    by_char = {t.value: t for t in Terrain}
    return Board(
        width=d["width"],
        height=d["height"],
        terrain=tuple(tuple(by_char[ch] for ch in row) for row in d["terrain"]),
        entry=P(d["entry"]),
        emitters=tuple(Emitter(e["id"], P(e["pos"]), Dir[e["dir"]], e["colour"]) for e in d["emitters"]),
        mirrors={
            m["id"]: Mirror(m["id"], P(m["pos"]), Diag[m["facing"]], m["kind"],
                            frozenset(P(x) for x in m["track"]) if m["track"] is not None else None,
                            m.get("turnable", True))  # files from before the turning rule: turnable
            for m in d["mirrors"]
        },
        splitters=tuple(Splitter(s["id"], P(s["pos"]), s["orient"]) for s in d["splitters"]),
        crystals=tuple(
            Crystal(c["id"], P(c["pos"]), c["role"], frozenset(Dir[x] for x in c["faces"]), c["colour"], c["opens"])
            for c in d["crystals"]
        ),
        filters={P(k): v for k, v in d["filters"].items()},
        plates=tuple(Plate(p["id"], P(p["pos"]), tuple(Effect(**e) for e in p["effects"])) for p in d["plates"]),
        doors={k: frozenset(P(x) for x in v) for k, v in d["doors"].items()},
        enemies=tuple(Enemy(e["id"], P(e["pos"]), e["kind"]) for e in d["enemies"]),
        raised_platforms=frozenset(P(x) for x in d["raised_platforms"]),
        open_doors=frozenset(d["open_doors"]),
    )


def _action_to_dict(a: Action) -> dict[str, Any]:
    move = a.dir_or_turn if a.kind == "rotate" else a.dir_or_turn.name
    return {"kind": a.kind, "mirror": a.mirror_id, "move": move, "from": L(a.pusher_from)}


def _action_from_dict(d: dict[str, Any]) -> Action:
    move = d["move"] if d["kind"] == "rotate" else Dir[d["move"]]
    return Action(d["kind"], d["mirror"], move, P(d["from"]))


def to_json(p: Puzzle) -> str:
    goal = None
    if p.goal is not None:
        goal = {
            "placements": {mid: [L(pos), facing.name] for mid, (pos, facing) in sorted(p.goal.placements.items())},
            "plates_held": sorted(p.goal.plates_held),
            "lower_bound_cost": p.goal.lower_bound_cost,
        }
    data = {
        "version": VERSION,
        "name": p.name,
        "seed": p.seed,
        "proven_cheapest": p.proven_cheapest,
        "cost": p.cost,
        "party_size": p.party_size,
        "speed": p.speed,
        "rounds": p.rounds().rounds,  # informational: recomputed from the plan when needed
        "rules": asdict(p.rules),
        "board": board_to_dict(p.board),
        "goal": goal,
        "plan": [_action_to_dict(a) for a in p.plan],
    }
    return json.dumps(data, indent=2) + "\n"


def from_json(text: str) -> Puzzle:
    d = json.loads(text)
    if d.get("version") != VERSION:
        raise ValueError(f"unsupported puzzle file version {d.get('version')!r}")
    goal = None
    if d["goal"] is not None:
        g = d["goal"]
        goal = GoalConfig(
            {mid: (P(pos), Diag[f]) for mid, (pos, f) in g["placements"].items()},
            frozenset(g["plates_held"]),
            g["lower_bound_cost"],
        )
    return Puzzle(
        name=d["name"],
        board=board_from_dict(d["board"]),
        goal=goal,
        plan=tuple(_action_from_dict(a) for a in d["plan"]),
        rules=Rules(**d["rules"]),
        seed=d["seed"],
        proven_cheapest=d["proven_cheapest"],
        party_size=d.get("party_size", 4),
        speed=d.get("speed", 6),
    )
