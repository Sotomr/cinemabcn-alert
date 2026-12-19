"""Tests for validation and shell versioning in the static package."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "package_web.py"


def run_package(script, guide, output):
    return subprocess.run(
        [sys.executable, str(script), "--guide", str(guide), "--output", str(output)],
        capture_output=True, text=True,
    )


@pytest.fixture
def guide():
    return {
        "as_of": "2026-12-19T10:00:00+01:00",
        "before": "2026-12-26T00:00:00+01:00",
        "cinemas": {"Verdi": 1},
        "unavailable": {"Mooby Balmes": "Sense resposta"},
        "films": [{"title": "Òrbita", "sessions": [{
            "at": "2026-12-20T13:00:00+01:00", "cinema": "Verdi", "language": "VOSE",
            "ticket_url": "https://example.test/entrades", "room": None,
        }]}],
    }


def test_worker_version_changes_with_shell_content_but_not_guide(tmp_path, guide):
    script = tmp_path / "scripts" / SCRIPT.name
    script.parent.mkdir()
    shutil.copyfile(SCRIPT, script)
    source = tmp_path / "web"
    shutil.copytree(ROOT / "web", source)
    input_file = tmp_path / "input.json"
    output = tmp_path / "site"

    def run(data):
        input_file.write_text(json.dumps(data), encoding="utf-8")
        result = run_package(script, input_file, output)
        assert result.returncode == 0, result.stderr
        assert (output / "guide.json").read_bytes() == input_file.read_bytes()
        worker = (output / "sw.js").read_text(encoding="utf-8")
        return re.search(r"const shellVersion = '([0-9a-f]{16})';", worker).group(1)

    first = run(guide)
    assert (output / "guide.js").is_file()
    assert run({**guide, "films": []}) == first
    with (source / "app.mjs").open("a", encoding="utf-8") as app:
        app.write("\n// New shell content\n")
    assert run(guide) != first
    assert "const shellVersion = 'dev';" in (source / "sw.js").read_text(encoding="utf-8")


@pytest.mark.parametrize("films", [
    None,
    [None],
    [{"title": "", "sessions": []}],
    [{"title": "Òrbita", "sessions": {}}],
    [{"title": "Òrbita", "sessions": [{"at": "2026-12-20T13:00:00+01:00"}]}],
    [{"title": "Òrbita", "sessions": [{"at": "2026-02-30T13:00:00+01:00", "cinema": "Verdi"}]}],
    [{"title": "Òrbita", "sessions": [{"at": "2026-12-20T13:00:00", "cinema": "Verdi"}]}],
    [{"title": "Òrbita", "sessions": [{"at": "2026-12-20T13:00:00+01:00", "cinema": "Verdi",
                                     "ticket_url": []}]}],
])
def test_invalid_guide_leaves_previous_output_intact(tmp_path, guide, films):
    input_file = tmp_path / "input.json"
    output = tmp_path / "site"
    input_file.write_text(json.dumps(guide), encoding="utf-8")
    initial = run_package(SCRIPT, input_file, output)
    assert initial.returncode == 0, initial.stderr
    previous = {path.name: path.read_bytes() for path in output.iterdir()}

    input_file.write_text(json.dumps({**guide, "films": films}), encoding="utf-8")
    result = run_package(SCRIPT, input_file, output)
    assert result.returncode != 0
    assert "Format de la cartellera incorrecte" in result.stderr
    assert {path.name: path.read_bytes() for path in output.iterdir()} == previous
