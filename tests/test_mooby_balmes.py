import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from models import Film

from scrapers.mooby_balmes import (
    _extract_shops_json,
    _find_balmes_shop,
    _film_url_for_event,
    _perf_to_show,
)


def test_extract_shops_json():
    html = """<script>
window.shops = {"29":{"id":29,"slug":"/balmes","events":[]}};
</script>"""
    shops = _extract_shops_json(html)
    assert shops is not None
    assert "29" in shops


def test_find_balmes_shop():
    shops = {
        "24": {"slug": "/arenas", "events": []},
        "29": {"slug": "/balmes", "events": []},
    }
    s = _find_balmes_shop(shops)
    assert s["slug"] == "/balmes"


def test_perf_to_show():
    s = _perf_to_show(
        {
            "time": "20260328222000",
            "hall_name": "SALA 08",
        }
    )
    assert s is not None
    assert s.datetime == "20260328 22:20"
    assert s.room == "SALA 08"


def test_film_url_for_event():
    assert _film_url_for_event({"imdbid": "tt1234567"}, "https://x") == (
        "https://www.imdb.com/title/tt1234567/"
    )
    assert _film_url_for_event({}, "https://www.moobycinemas.com/balmes") == (
        "https://www.moobycinemas.com/balmes"
    )


def test_parse_minimal_embedded_shop():
    html = """<script>
window.shops = {"29":{"id":29,"slug":"/balmes","events":[
  {"locale_title":"Test (VOSE)","imdbid":"tt1234567","performances":[
    {"time":"20260328180000","hall_name":"SALA 01"}
  ]}
]}};
</script>"""
    shops = _extract_shops_json(html)
    shop = _find_balmes_shop(shops or {})
    ev = shop["events"][0]
    shows = [_perf_to_show(p) for p in ev["performances"]]
    f = Film(
        cinema="Mooby Balmes",
        title=ev["locale_title"],
        url=_film_url_for_event(ev, "https://www.moobycinemas.com/balmes"),
        source_section="t",
        shows=[s for s in shows if s],
    )
    assert f.shows[0].datetime == "20260328 18:00"


def test_extract_shops_json_handles_spacing_and_braces_in_strings():
    shops = _extract_shops_json(
        '<script>window . shops=\n {"29": {"slug":"/balmes", "label":"sesión } especial"}};</script>'
    )
    assert shops and shops["29"]["label"] == "sesión } especial"


def test_full_show_timestamp_is_validated():
    assert _perf_to_show({"time": "20260230080000"}) is None
    assert _perf_to_show({"time": "20260101249900"}) is None


def test_structured_fallback_excludes_wrong_venue_and_date_only():
    from scrapers.mooby_balmes import _parse_screening_json_ld
    found = _parse_screening_json_ld("""
      <script type="application/ld+json">
      {"@graph": [
        {"@type":"ScreeningEvent","name":"Club Kid","startDate":"2026-03-28T17:00:00Z",
         "location":{"name":"MOOBY BALMES"},"url":"/club-kid"},
        {"@type":"ScreeningEvent","name":"Another","startDate":"2026-03-28T18:00:00Z",
         "location":{"name":"MOOBY ARIBAU"}},
        {"@type":"ScreeningEvent","name":"Not a session","startDate":"2026-03-28",
         "location":{"name":"MOOBY BALMES"}}
      ]}
      </script>
    """, "https://www.moobycinemas.com/balmes")
    assert len(found) == 1
    assert found[0].url == "https://www.moobycinemas.com/club-kid"
    assert found[0].shows[0].datetime == "20260328 18:00"


def test_unavailable_source_raises_instead_of_silently_returning_empty(monkeypatch):
    import pytest
    from scrapers.mooby_balmes import MoobyBalmesScraper

    monkeypatch.setattr("scrapers.mooby_balmes.fetch_public_html", lambda *args, **kwargs:
                        '<meta http-equiv="refresh" content="0;/.well-known/sgcaptcha/">')
    with pytest.raises(RuntimeError, match="verificació"):
        MoobyBalmesScraper().fetch()


def test_official_weekend_presales_use_the_venue_and_booking_template():
    from collections import Counter

    from scrapers.mooby_balmes import MoobyBalmesScraper

    html = (Path(__file__).parent / "fixtures/mooby_balmes.html").read_text()
    film, = MoobyBalmesScraper().parse(html)
    assert film.title == "Puedes verlo todo"
    assert film.imdb_id == "tt45368240"
    assert film.runtime_minutes == 174
    assert film.url == "https://www.moobycinemas.com/puedes-verlo-todo"
    assert Counter(show.datetime[:8] for show in film.shows) == {"20261225": 2, "20261226": 3, "20261227": 4}
    assert all(show.language == "VOSE" for show in film.shows)
    assert film.shows[0].ticket_url == "https://moobycinemas-balmes.admit-one.eu/?p=tickets&perfCode=190210&language=cat&theatre=29"


def test_supplement_fills_gaps_without_replacing_official_details():
    from models import Show
    from scrapers.merged import merge_venue_films

    official = Film("Mooby Balmes", "Puedes verlo todo", "", "official", [
        Show("20261225 18:00", room="SALA 05", language="VOSE", ticket_url="https://official.test/session"),
    ])
    official._source_titles = ("You Can See Everything",)
    fallback = Film("Mooby Balmes", "You Can See Everything", "", "CarteleraCines.es", [
        Show("2026-12-25T18:00:00+01:00", language="V.O.S.E.", ticket_url="https://fallback.test/session"),
        Show("2026-12-25T18:00:00+01:00", language="Doblada"),
        Show("2026-12-25T21:00:00+01:00"),
    ])
    merged = merge_venue_films([official], [fallback])
    assert len(merged) == 2
    assert merged[0].shows[0].ticket_url == "https://official.test/session"
    assert merged[0].shows[0].language == "VOSE"
    assert len(merged[1].shows) == 2
    assert len(fallback.shows) == 3

def test_balmes_first_party_day_wins_over_conflicting_aggregator():
    from models import Show
    from scrapers.merged import merge_venue_films
    primary = Film("Mooby Balmes", "Fatherland", "", "official", [Show("20261228 18:20")])
    fallback = Film("Mooby Balmes", "Fatherland", "", "CarteleraCines.es", [
        Show("20261228 18:20"), Show("20261228 20:30"), Show("20261229 18:20")])
    actual = merge_venue_films([primary], [fallback], authoritative_venues=frozenset({"Mooby Balmes"}))
    assert [s.datetime for f in actual for s in f.shows] == ["20261228 18:20", "20261229 18:20"]
