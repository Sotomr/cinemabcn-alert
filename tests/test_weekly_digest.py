from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from models import Film, Show
from weekly_digest import build_guide, film_links, telegram_guide, window

MADRID = ZoneInfo("Europe/Madrid")


def at(day, hour=8):
    return datetime(2026, 12, day, hour, tzinfo=MADRID)


def make(title, *times, cinema="Verdi", rating=None, url="https://example.com/film"):
    return Film(cinema, title, url, "official", [Show(t) for t in times], rating=rating)


def test_rolling_seven_days_do_not_reset_on_monday():
    assert window(at(7))[1] == at(14, 0)
    assert window(at(10))[1] == at(17, 0)
    assert window(at(13))[1] == at(20, 0)


def test_keeps_future_unrated_and_filters_past_and_other_period():
    film = make("Pel·lícula & més", "20261207 07:59", "20261209 20:30", "20261214 00:00", "bad")
    guide = build_guide([film], {"Balmes": "timeout"}, ["Verdi", "Balmes"], at(7))
    assert guide["cinemas"] == {"Verdi": 1, "Balmes": 0}
    assert [s["at"][:16] for s in guide["films"][0]["sessions"]] == ["2026-12-09T20:30"]
    msg = "\n".join(telegram_guide(guide))
    assert "20:30" in msg and "07:59" not in msg and "&amp;" in msg
    assert "Sense nota verificada" in msg and "Sense verificar:" in msg


def test_legacy_tmdb_vote_with_imdb_link_is_not_used_to_rank():
    rating = '★ 7.8 TMDb <a href="https://www.imdb.com/title/tt1234567/">fitxa IMDb</a>'
    guide = build_guide([make("A", "20261210 18:00", rating=rating)], {}, ["Verdi"], at(10))
    assert guide["films"][0]["scores"] == {}
    assert guide["films"][0]["score"] is None
    assert guide["films"][0]["links"]["imdb"]["exact"]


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


def test_web_keeps_today_and_next_six_dates_even_across_two_weeks():
    now = at(10)
    film = make("Mostra", "20261209 18:00", "20261213 20:30", "20261216 23:59", "20261217 00:00")
    guide = build_guide([film], {}, ["Verdi"], now, complete_week=True)
    assert guide["start"].startswith("2026-12-10")
    assert guide["before"].startswith("2026-12-17")
    assert [s["at"][:10] for s in guide["films"][0]["sessions"]] == ["2026-12-13", "2026-12-16"]


def test_provider_timezone_iso_is_accepted():
    t = make("Prova", "2026-12-10T18:00:00+01:00", "2026-12-10T18:00:00")
    g = build_guide([t], {}, ["Verdi"], at(10), complete_week=True)
    assert [s["at"] for s in g["films"][0]["sessions"]] == ["2026-12-10T18:00:00+01:00"]



def test_rating_links_use_exact_ids_or_explicitly_labeled_searches():
    links = film_links("Una / altra & més", "tt1234567")
    assert set(links) == {"imdb", "filmaffinity", "letterboxd"}
    assert links["imdb"]["exact"] and links["imdb"]["url"].endswith("/tt1234567/")
    assert links["letterboxd"]["url"].endswith("/imdb/tt1234567")
    bogus = film_links("Una", "https://example.com/")
    assert not bogus["imdb"]["exact"] and "example.com" not in bogus["imdb"]["url"]


def test_groups_title_across_venues_without_combining_known_remakes():
    a = make("La ciutat", "20261210 18:00")
    b = make("LA CIUTAT (VOSE)", "20261210 20:00", cinema="Balmes")
    guide = build_guide([a,b], {}, ["Verdi","Balmes"], at(10))
    assert len(guide["films"]) == 1
    assert len(guide["films"][0]["sessions"]) == 2
    new = make("La ciutat (2026)", "20261212 16:00", cinema="Balmes")
    old = make("La ciutat (1991)", "20261212 17:00")
    new.imdb_id, old.imdb_id = "tt1234567","tt7654321"
    guide = build_guide([a,new,old], {}, ["Verdi","Balmes"], at(10))
    assert len(guide["films"]) == 3
    assert {film["imdb_id"] for film in guide["films"]} == {None,"tt1234567","tt7654321"}


def test_session_cap_keeps_a_cinema_with_only_late_sessions():
    rating = '★ 8.0 TMDb <a href="https://www.imdb.com/title/tt1234567/">fitxa IMDb</a>'
    a = make("Mostra", *(f"20261210 18:{minute:02}" for minute in range(13)), rating=rating)
    b = make("Mostra", "20261212 20:00", cinema="Balmes", rating=rating, url="https://example.com/balmes")
    guide = build_guide([a, b], {}, ["Verdi", "Balmes"], at(10))
    for cap, omitted in [(12, 2), (1, 12)]:
        message = "\n".join(telegram_guide(guide, max_sessions_per_film=cap))
        assert f"+{omitted} sessions" in message
        assert '<a href="https://example.com/balmes">Balmes</a>' in message
        assert "20:00" in message and "18:00" in message


class MessageHTML(HTMLParser):
    def __init__(self, value):
        super().__init__()
        self.tags = []
        self.links = []
        self.feed(value)
        assert not self.tags

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "a":
            self.links.append(dict(attrs)["href"])

    def handle_endtag(self, tag):
        assert self.tags.pop() == tag


def test_oversized_rows_keep_bounded_balanced_chunks_with_content():
    title = '<"&🎬' * 300
    huge_url = "https://oversized.example/" + "&" * 4100
    a = make(title, "20261210 18:00", cinema="<Zur & Co>", url=huge_url)
    films = [a] + [
        make(f"{index} {title}", "20261210 20:00", url="https://example.com/" + "a" * 850)
        for index in range(6)
    ]
    parts = telegram_guide(build_guide(films, {}, ["<Zur & Co>", "Verdi"], at(10)), top=7)
    assert len(parts) > 1
    for part in parts:
        assert len(part.encode("utf-16-le")) // 2 <= 4096
        assert part.partition("\n\n")[2].strip()
        assert all("oversized.example" not in link for link in MessageHTML(part).links)
    assert "&lt;Zur &amp; Co&gt; · 18:00" in "".join(parts)


def test_telegram_film_title_links_to_first_session_day_when_configured():
    guide = build_guide([make("Una / altra & més", "20261211 21:00")], {}, ["Verdi"], at(10))
    base = "https://guide.example/cinema?view=week&q=old#films"
    links = MessageHTML(telegram_guide(guide, web_guide_url=base)[0]).links
    deep_link = urlsplit(links[0])
    assert parse_qs(deep_link.query) == {"view": ["week"], "dia": ["2026-12-11"], "q": ["Una / altra & més"]}
    assert deep_link.fragment == "films"
    assert MessageHTML(telegram_guide(guide)[0]).links == ["https://example.com/film"]
