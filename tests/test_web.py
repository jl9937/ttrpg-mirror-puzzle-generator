"""The browser page's entry point (mirrorgen.web) and the site build (build_site.py)."""

from __future__ import annotations

import json
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from mirrorgen.web import generate_json
from build_site import build

ROOT = Path(__file__).resolve().parent.parent


def preset(name: str) -> dict:
    return tomllib.loads((ROOT / "configs" / f"{name}.toml").read_text())


def fast(raw: dict) -> dict:
    raw["room"]["interior_walls"] = 3
    raw["difficulty"].update(min_rounds=1, max_rounds=99, max_attempts=300)
    return raw


def test_generate_returns_maps_notes_and_numbers():
    out = json.loads(generate_json(json.dumps({**fast(preset("default")), "seed": 3})))
    assert "error" not in out, out.get("error")
    assert out["seed"] == 3
    for key in ("initial_svg", "solution_svg"):
        root = ET.fromstring(out[key])
        assert root.tag.endswith("svg")
        assert "Key" in out[key]  # every map carries its legend
    assert out["notes"].startswith("# ")
    assert out["cost"] >= 1 and out["rounds"] >= 1 and out["party_size"] == 4
    assert json.loads(out["puzzle"])["seed"] == 3


@pytest.mark.slow
def test_same_settings_and_seed_give_the_same_puzzle():
    settings = json.dumps({**fast(preset("default")), "seed": 5})
    assert generate_json(settings) == generate_json(settings)


def test_bad_settings_come_back_as_a_message():
    raw = preset("default")
    raw["pieces"]["emitters"] = 3
    out = json.loads(generate_json(json.dumps(raw)))
    assert set(out) == {"error"} and "emitters" in out["error"]
    out = json.loads(generate_json("{not json"))
    assert set(out) == {"error"}


def test_impossible_settings_say_why_generation_failed():
    raw = fast(preset("default"))
    raw["difficulty"].update(max_attempts=2, min_actions=29, max_actions=30)
    out = json.loads(generate_json(json.dumps(raw)))
    assert set(out) == {"error", "reasons", "relaxed"} and "attempts" in out["error"]  # reasons: so the page can say what to loosen


def test_site_build_has_the_page_the_package_and_the_presets(tmp_path):
    out = build(tmp_path / "_site")
    names = sorted(p.name for p in out.iterdir())
    for needed in ("index.html", "app.js", "worker.js", "style.css", "mirrorgen.zip", "presets.json"):
        assert needed in names
    with zipfile.ZipFile(out / "mirrorgen.zip") as z:
        files = set(z.namelist())
    assert "mirrorgen/web.py" in files and "mirrorgen/generator.py" in files
    assert not any(f.endswith(".pyc") for f in files)
    presets = json.loads((out / "presets.json").read_text())
    assert "default" in presets and presets["default"]["pieces"]["movable_mirrors"] >= 1
    assert presets["default"]["pieces"]["gates"] == 0  # filled in from the defaults for the form
    html = (out / "index.html").read_text()
    assert "app.js" in html


# ---- random rooms by difficulty (the Generate button) ------------------------------------

def test_generate_level_json_gives_the_room_and_the_settings_that_made_it():
    from mirrorgen.web import generate_level_json

    out = json.loads(generate_level_json("Easy", "Short", 3, 7))
    assert "error" not in out, out.get("error")
    assert out["party_size"] == 3 and out["initial_svg"].startswith("<svg")
    settings = out["settings"]
    assert settings["difficulty"]["party_size"] == 3
    # the settings make the same room again with the custom Generate
    again = json.loads(generate_json(json.dumps(settings)))
    assert again["puzzle"] == out["puzzle"]


def test_generate_level_json_reports_bad_choices():
    from mirrorgen.web import generate_level_json

    assert "error" in json.loads(generate_level_json("Brutal", "Normal", 4, 1))
    assert "error" in json.loads(generate_level_json("Easy", "Forever", 4, 1))
    assert "error" in json.loads(generate_level_json("Easy", "Normal", 0, 1))
    assert "error" in json.loads(generate_level_json("Hard", "Short", 4, 1))


# --- usability: live checks, progress, why it failed --------------------------------------

from mirrorgen.web import check_json


def test_check_names_the_field_with_the_problem():
    out = json.loads(check_json(json.dumps({"pieces": {"decoys": 1, "filters": 0}})))
    assert out["error"] and out["field"] == "pieces.decoys"
    assert json.loads(check_json(json.dumps({}))) == {"ok": True}


def test_generate_reports_progress_and_why_it_failed():
    seen = []
    settings = {"seed": 1, "difficulty": {"max_attempts": 3, "min_actions": 60, "max_actions": 60, "max_rounds": 99}}
    out = json.loads(generate_json(json.dumps(settings), lambda attempt, total, top: seen.append((attempt, total, top))))
    assert out["error"]
    assert sum(out["reasons"].values()) == 3
    assert [s[:2] for s in seen] == [(1, 3), (2, 3), (3, 3)]


def test_a_fixed_mirror_type_turned_by_a_plate_sets_the_plates():
    from mirrorgen.config import parse_config

    p = parse_config({"pieces": {"mirror_types": [
        {"name": "Pillar", "push": True, "count": 4},
        {"name": "Plate mirror", "push": False, "turn": False, "plate": True, "count": 1},
    ]}}).pieces
    assert (p.static_mirrors, p.plates) == (1, 1)
