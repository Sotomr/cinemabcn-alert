"""Regression tests for the owner-private publisher. Fixtures contain synthetic sessions."""
import importlib.util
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
    return dict(as_of=NOW, before="2026-12-25T00:00:00+01:00",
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
