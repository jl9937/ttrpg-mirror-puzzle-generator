"""Build the browser page into _site/ (GitHub Pages serves it; see .github/workflows/pages.yml).

    uv run python build_site.py            # writes _site/
    uv run python -m http.server -d _site  # try it at http://localhost:8000

_site/ holds the page from web/, the mirrorgen package as mirrorgen.zip (the page
runs it in the browser with Pyodide), and the configs/*.toml presets as JSON.
"""

from __future__ import annotations

import json
import shutil
import sys
import tomllib
import zipfile
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from mirrorgen.config import GenConfig, parse_config  # noqa: E402


def _complete(raw: dict) -> dict:
    """A preset with every setting filled in from the defaults, so the page's form has a value for each."""
    full = json.loads(json.dumps(asdict(GenConfig())))
    for key, value in raw.items():
        if isinstance(value, dict):
            full[key].update(value)
        else:
            full[key] = value
    parse_config(full)  # a preset the page offers must be valid
    return full


def build(out: Path | str = ROOT / "_site") -> Path:
    out = Path(out)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    for f in sorted((ROOT / "web").iterdir()):
        if f.suffix in (".html", ".js", ".css"):
            shutil.copy(f, out / f.name)
    with zipfile.ZipFile(out / "mirrorgen.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for py in sorted((ROOT / "mirrorgen").glob("*.py")):
            z.write(py, f"mirrorgen/{py.name}")
    presets = {p.stem: _complete(tomllib.loads(p.read_text())) for p in sorted((ROOT / "configs").glob("*.toml"))}
    (out / "presets.json").write_text(json.dumps(presets, indent=1))
    (out / ".nojekyll").write_text("")
    return out


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else ROOT / "_site"))
