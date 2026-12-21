import json
import sys
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import main
from models import Film, Show

MADRID = ZoneInfo("Europe/Madrid")


def at(day, hour=8):
    return datetime(2026, 12, day, hour, tzinfo=MADRID)


def test_scheduled_slot_survives_midnight_and_original_run_is_bounded():
    monday = "0 8 * * 1"
    thursday = "0 8 * * 4"
    daily = "0 8 * * 0,2,3,5,6"
    assert main.scheduled_delivery_id(at(7), at(8, 1), monday) == "2026-12-07-0800"
    assert main.scheduled_delivery_id(at(8, 1), at(8, 1), monday) == "2026-12-07-0800"
    assert main.scheduled_delivery_id(at(8, 1), at(8, 1), daily) is None
    assert main.scheduled_delivery_id(at(7), at(8, 21), monday) is None
    assert main.scheduled_delivery_id(at(7), at(14), monday) is None
    assert main.scheduled_delivery_id(at(10, 7), at(10, 7), thursday) is None
    assert main.scheduled_delivery_id(at(10), at(11, 4), thursday) == "2026-12-10-0800"


def test_coverage_uses_parsed_guide_dates_and_logs_partial_delivery(monkeypatch, tmp_path, capsys):
    now = at(7)
    films = {
        "Verdi": [Film("Verdi", "Sessió d’avui", "", "official", [Show("20261207 07:30")])],
        "Mooby Balmes": [],
        "Phenomena": [Film("Phenomena", "Pel·lícula disponible", "", "official", [
            Show("20261208 11:30"), Show("20261210 18:30"), Show("20261220 18:30"),
        ])],
        "Filmoteca": [],
        "Cinemes Girona": [],
        "Zumzeig": [Film("Zumzeig", "Cartellera antiga", "", "official", [Show("20261206 20:30"), Show("bad")])],
    }

    def scraper(name, **options):
        return SimpleNamespace(cinema_name=name, fetch=lambda: films[name])

    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz):
            return now.astimezone(tz)

    monkeypatch.setattr(main, "datetime", FrozenClock)
    monkeypatch.setattr(main, "CarteleraCinesScraper", scraper)
    monkeypatch.setattr(main, "MoobyBalmesScraper", lambda: scraper("Mooby Balmes"))
    monkeypatch.setattr(main, "VerdiScraper", lambda: scraper("Verdi"))
    monkeypatch.setattr(main, "PhenomenaScraper", lambda: scraper("Phenomena"))
    monkeypatch.setattr(main, "FilmotecaScraper", lambda **options: scraper("Filmoteca", **options))
    monkeypatch.setattr(main, "GironaScraper", lambda **options: scraper("Cinemes Girona", **options))
    monkeypatch.setattr(main, "ZumzeigScraper", lambda: scraper("Zumzeig"))
    monkeypatch.setattr(main, "enrich_films_with_ratings", Mock())
    monkeypatch.setattr(main, "enrich_films_with_external_ratings", Mock())
    settings = replace(main.load_settings(), dry_run=False, skip_telegram=False, timezone="Europe/Madrid",
                       telegram_bot_token="test-token", telegram_chat_id="test-chat")
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    monkeypatch.setattr(main, "require_private_chat", Mock())
    sender = Mock(side_effect=[RuntimeError("test delivery failure"), None])
    monkeypatch.setattr(main, "send_telegram_messages", sender)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(sys, "argv", ["main.py", "--output", str(tmp_path), "--delivery-id", "2026-12-07-0800"])

    record = tmp_path / "telegram-deliveries" / "2026-12-07-0800"
    assert main.main() == 1
    assert not record.exists()
    assert main.main() == 0
    assert record.is_file()
    assert main.main() == 0
    assert sender.call_count == 2
    assert main.require_private_chat.call_count == 2
    messages = "\n".join(sender.call_args.args[2])
    assert "Cobertura parcial" in messages and "Mooby Balmes" in messages
    assert "Pel·lícula disponible" in messages and "Sessió d’avui" not in messages
    assert "Fonts sense verificar: Mooby Balmes" in capsys.readouterr().err

    guide = json.loads((tmp_path / "guide.json").read_text())
    assert guide["cinemas"]["Zumzeig"] == 0
    assert set(guide["unavailable"]) == {"Mooby Balmes", "Zumzeig", "Filmoteca", "Cinemes Girona"}
    assert guide["coverage"]["Zumzeig"] == {
        "status": "unverified", "verified_at": None, "last_published_day": None,
        "fetched_at": "2026-12-07T07:00:00+00:00",
    }
    assert guide["coverage"]["Phenomena"]["last_published_day"] == "2026-12-10"
    assert guide["coverage"]["Verdi"]["verified_at"] == "2026-12-07T07:00:00+00:00"
    assert guide["coverage"]["Verdi"]["status"] == "verified"
