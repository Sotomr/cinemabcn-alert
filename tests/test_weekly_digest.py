from datetime import datetime
from zoneinfo import ZoneInfo

from models import Film, Show
from weekly_digest import build_guide, telegram_guide, window

MADRID = ZoneInfo("Europe/Madrid")


def at(day, hour=8):
    return datetime(2026, 12, day, hour, tzinfo=MADRID)


def make(title, *times, cinema="Verdi", rating=None, url="https://example.com/film"):
    return Film(cinema, title, url, "official", [Show(t) for t in times], rating=rating)


def test_half_week_windows_in_local_time():
    assert window(at(7))[1] == at(10, 0)
    assert window(at(10))[1] == at(14, 0)
    assert window(at(13))[1] == at(14, 0)


def test_keeps_future_unrated_and_filters_past_and_other_period():
    film = make("Pel·lícula & més", "20261207 07:59", "20261209 20:30", "20261210 00:00", "bad")
    guide = build_guide([film], {"Balmes": "timeout"}, ["Verdi", "Balmes"], at(7))
    assert guide["cinemas"] == {"Verdi": 1, "Balmes": 0}
    assert [s["at"][:16] for s in guide["films"][0]["sessions"]] == ["2026-12-09T20:30"]
    msg = "\n".join(telegram_guide(guide))
    assert "20:30" in msg and "07:59" not in msg and "&amp;" in msg
    assert "Sense nota verificada" in msg and "Sense verificar:" in msg


def test_tmdb_rating_with_imdb_link_is_not_called_imdb_score():
    rating = '★ 7.8 TMDb <a href="https://www.imdb.com/title/tt1234567/">fitxa IMDb</a>'
    guide = build_guide([make("A", "20261210 18:00", rating=rating)], {}, ["Verdi"], at(10))
    assert guide["films"][0]["scores"] == {"tmdb": 7.8}


def test_groups_exact_imdb_id_and_permits_only_safe_links():
    rating = '★ 8.0 TMDb <a href="https://www.imdb.com/title/tt1234567/">fitxa IMDb</a>'
    a = make("A", "20261210 18:00", rating=rating, url="javascript:alert(1)")
    b = make("Other title", "20261210 20:00", cinema="Balmes", rating=rating)
    guide = build_guide([a, b], {}, ["Verdi", "Balmes"], at(10))
    assert len(guide["films"]) == 1
    assert len(guide["films"][0]["sessions"]) == 2
    assert "javascript:" not in "\n".join(telegram_guide(guide))


def test_echoes_no_verified_sessions_without_claiming_cinema_closed():
    guide = build_guide([], {"Verdi": "timeout"}, ["Verdi"], at(10))
    assert "No he pogut confirmar" in telegram_guide(guide)[0]


def test_web_keeps_seven_days_and_does_not_make_up_missing_past_dates():
    now = at(10)
    film = make("Mostra", "20261207 18:00", "20261213 20:30", "20261214 01:00")
    guide = build_guide([film], {}, ["Verdi"], now, complete_week=True)
    assert guide["start"].startswith("2026-12-07")
    assert guide["before"].startswith("2026-12-14")
    assert [s["at"][:10] for s in guide["films"][0]["sessions"]] == ["2026-12-07", "2026-12-13"]


def test_provider_timezone_iso_is_accepted():
    t = make("Prova", "2026-12-10T18:00:00+01:00", "2026-12-10T18:00:00")
    g = build_guide([t], {}, ["Verdi"], at(10), complete_week=True)
    assert [s["at"] for s in g["films"][0]["sessions"]] == ["2026-12-10T18:00:00+01:00"]
