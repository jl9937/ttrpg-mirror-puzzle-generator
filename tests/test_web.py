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
    assert set(out) == {"error"} and "attempts" in out["error"]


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
