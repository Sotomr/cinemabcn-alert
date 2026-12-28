"""Regression tests for the owner-private publisher. Fixtures contain synthetic sessions."""
import base64
import gzip
import importlib.util
import json
import subprocess
import sys
import zlib
from copy import deepcopy
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1] / "scripts" / "snapshot_resilience.py"
SPEC = importlib.util.spec_from_file_location("snapshot_resilience", MODULE)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)

NOW = "2026-12-18T19:00:00+01:00"
PREVIOUS = "2026-12-18T08:00:00+01:00"


def sample(cinema, url, **extras):
    return {"cinema": cinema, "at": "2026-12-19T13:00:00+01:00",
            "source": "official-listing", "url": url, **extras}


@pytest.fixture
def guide():
    return dict(as_of=NOW, start="2026-12-18T00:00:00+01:00", before="2026-12-25T00:00:00+01:00",
                cinemas={"Mooby Balmes": 1, "Verdi": 0}, unavailable={},
                films=[{"title": "Synthetic film", "sessions": [
                    sample("Mooby Balmes", "https://moobycinemas-balmes.admit-one.eu/seats/123")
                ]}])


def test_failed_venue_keeps_verified_future_only(guide):
    verdi = sample("Verdi", "https://barcelona.cines-verdi.com/movie")
    previous = {"as_of": PREVIOUS, "films": [{"title": "Another synthetic film", "sessions": [
        verdi, {**verdi, "at": "2026-12-18T10:00:00+01:00"},
        {**verdi, "source": "RE:CINE"}, {**verdi, "url": "https://example.com"},
        {**verdi, "last_verified_at": "2026-12-16T08:00:00+01:00"},
        guide["films"][0]["sessions"][0],
    ]}]}
    result = MOD.restore(MOD.summarize(deepcopy(guide)), previous)
    assert result["cinemas"] == {"Mooby Balmes": 1, "Verdi": 1}
    assert result["films"][-1]["sessions"] == [{**verdi, "last_verified_at": PREVIOUS, "stale": True}]
    assert "Verdi" in result["unavailable"]
    assert result["future_coverage"]["Mooby Balmes"] == {"2026-12-19": 1}
    assert not result["future_coverage"]["Verdi"]


def test_outdated_snapshot_is_not_kept(guide):
    assert MOD.restore(deepcopy(guide), {"as_of": "2026-12-15T08:00:00+01:00"}) == guide


def test_no_fresh_future_sessions_does_not_replace_release(guide):
    with pytest.raises(ValueError):
        MOD.summarize({**guide, "films": []})


def test_partial_fetch_restores_only_failed_days(guide):
    verdi = sample("Verdi", "https://barcelona.cines-verdi.com/movie")
    one_fresh = guide["films"][0]
    one_fresh["sessions"].append(verdi)
    guide["cinemas"]["Verdi"] = 1
    guide["coverage"] = {"Verdi": {
        "status": "partial", "last_published_day": "2026-12-20", "verified_at": NOW,
    }}
    verified = "2026-12-18T09:00:00+01:00"
    prior_sessions = [{**verdi, "at": f"2026-12-{day}T15:00:00+01:00"} for day in (19, 20, 21)]
    previous = {"as_of": PREVIOUS, "films": [{"title": "Synthetic", "sessions": prior_sessions}],
                "coverage": {"Verdi": {"verified_at": verified}}}

    result = MOD.restore(MOD.summarize(guide), previous)

    days = result["coverage_by_day"]["Verdi"]
    assert (days["2026-12-19"], days["2026-12-20"], days["2026-12-21"]) == (
        "verified", "failed", "unpublished")
    assert result["future_coverage"]["Verdi"] == {"2026-12-19": 1}
    assert result["films"][-1]["sessions"] == [
        {**prior_sessions[1], "last_verified_at": verified, "stale": True},
    ]
    assert result["cinemas"]["Verdi"] == 2
    assert "Verdi" in result["unavailable"]


def test_published_horizon_allows_closed_days_and_unpublished_tail(guide):
    guide["coverage"] = {"Mooby Balmes": {
        "status": "verified", "last_published_day": "2026-12-19", "verified_at": NOW,
    }, "Verdi": {"status": "unverified", "last_published_day": None, "verified_at": None}}
    result = MOD.summarize(guide)
    assert result["coverage_by_day"]["Mooby Balmes"]["2026-12-18"] == "verified"
    assert result["coverage_by_day"]["Mooby Balmes"]["2026-12-20"] == "unpublished"
    assert set(result["coverage_by_day"]["Verdi"].values()) == {"failed"}
    assert "Mooby Balmes" not in result["unavailable"]


def test_a_slot_needs_fresh_future_sessions_for_each_priority_cinema(guide):
    now = MOD.as_datetime("2026-12-18T20:00:00+01:00")
    guide["cinemas"]["Verdi"] = 1
    verdi = sample("Verdi", "https://barcelona.cines-verdi.com/movie")
    guide["films"][0]["sessions"].append(verdi)
    assert MOD.slot_status(guide, now) == (
        "2026-12-18T15:35+01:00", "publicació vigent amb cobertura prioritària", False,
    )
    guide["unavailable"]["Verdi"] = "consulta fallida"
    assert MOD.slot_status(guide, now)[-1]
    guide["unavailable"].clear()
    verdi["stale"] = True
    assert MOD.slot_status(guide, now)[-1]
    verdi.pop("stale")
    verdi["at"] = NOW
    assert MOD.slot_status(guide, now)[-1]
    verdi["at"] = "2026-12-19T13:00:00+01:00"
    guide["coverage"] = {"Verdi": {"status": "verified", "verified_at": PREVIOUS}}
    assert MOD.slot_status(guide, now)[1] == "cobertura incompleta: Verdi"
    guide["as_of"] = PREVIOUS
    assert MOD.slot_status(guide, now)[1] == "cap publicació de la franja"


def test_corrupt_previous_gzip_does_not_block_publication(guide, tmp_path):
    gzip_header = gzip.compress(b"synthetic")[:10]
    corrupt = gzip_header + b"\x07"  # Reserved DEFLATE block type inside a valid header.
    with pytest.raises(zlib.error):
        gzip.decompress(corrupt)
    previous = tmp_path / "previous"
    previous.write_bytes(b"BUTACA_PRIVATE_GUIDE_V1\n" + base64.b64encode(corrupt))
    assert MOD.read_previous(previous) is None
    current = tmp_path / "guide.json"
    current.write_text(json.dumps(guide))
    result = subprocess.run([sys.executable, str(MODULE), "--guide", str(current),
                             "--previous-release", str(previous)], capture_output=True, text=True, check=True)
    assert "Guia anterior malmesa" in result.stdout
    assert json.loads(current.read_text())["films"] == guide["films"]


def test_generator_contract_reports_missing_argument(tmp_path):
    generator = tmp_path / "generator.py"
    generator.write_text("print('usage: generator --output OUTPUT --ratings-data-backup BACKUP')\n")
    result = subprocess.run([sys.executable, str(MODULE), "--check-generator", str(generator)],
                            capture_output=True, text=True)
    assert result.returncode == 1
    assert "Generador incompatible" in result.stderr


def test_generator_diagnostics_only_emit_fixed_messages(tmp_path, monkeypatch, capsys):
    log = tmp_path / "private.log"
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    log.write_text("WARNING cinema_alert: Verdi: Timeout\n"
                   "WARNING tmdb_ratings: Secret film title — GET ?api_key=SECRET\n"
                   "WARNING scrapers.filmoteca: private source context\n"
                   "WARNING ratings: private CSV value\n"
                   "<b>Private rating 9.9</b>\n")
    MOD.generator_diagnostics(log)
    messages = [
        "Consulta de cartellera fallida: Verdi.",
        "Incidències de consulta de metadades TMDb: 1.",
        "Incidències de dades d’IMDb i notes: 1.",
        "Incidències de fonts de cartellera: 1.",
    ]
    assert capsys.readouterr().out.splitlines() == messages
    assert summary.read_text().splitlines() == [f"- {message}" for message in messages]

def test_balmes_aggregator_only_day_remains_partial_and_retains_ticket(guide):
    film = guide["films"][0]
    film["links"] = {"imdb": {"exact": True, "url": "https://www.imdb.com/title/tt37304295/"}}
    original = film["sessions"][0]
    film["sessions"] = [{**original, "url": "https://www.moobycinemas.com/balmes",
                         "source": "CarteleraCines.es", "room": None, "language": "V.O.S.E."}]
    guide["coverage"] = {"Mooby Balmes": {"status": "partial", "last_published_day": "2026-12-19", "verified_at": None}}
    official = {**original, "room": "SALA 06", "language": "VOSE"}
    previous = {"as_of": PREVIOUS, "films": [{**film, "sessions": [official]}]}
    result = MOD.restore(MOD.summarize(guide), previous)
    assert result["coverage_by_day"]["Mooby Balmes"]["2026-12-19"] == "failed"
    assert result["films"][0]["sessions"] == [{**official, "last_verified_at": PREVIOUS, "stale": True}]
    assert result["cinemas"]["Mooby Balmes"] == 1
    assert "Mooby Balmes" in result["unavailable"]
