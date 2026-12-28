from datetime import date
import json

import pytest

from models import Show
from scrapers.cartelera_cines import CarteleraCinesScraper, MCP_URL


def row(when, **extra):
    return {"fecha_hora": when, "version": "V.O.S.E.", **extra}


def payload(rows, ident=16750120, slug="verdi"):
    body = {"ok": True, "data": {"peliculas": [{"titulo": "Example", "cines": {
        str(ident): {"id": ident, "slug": slug, "sesiones": rows},
    }}]}}
    return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(body)}]}}


def parse(body, name="Verdi"):
    return CarteleraCinesScraper(name).parse(body, date(2026, 12, 9), date(2026, 12, 15))


def test_dated_local_shows_preserve_room_and_language_and_deduplicate():
    valid = row("2026-12-10 21:00:00", sala="3", urlticket="https://example.com/booking")
    film, = parse(payload([
        valid, row("2026-12-10 21:00:00", sala="3", urlticket="http://example.com/invalid"),
        row("2026-12-11 20:00:00", urlticket="https://example.com/other"),
        row("2026-12-16 20:00:00"), row("bad"),
    ]))
    assert film.url == "https://barcelona.cines-verdi.com/cartellera"
    assert film.source_section == "CarteleraCines.es"
    assert [(s.datetime, s.room, s.language) for s in film.shows] == [
        ("2026-12-10T21:00:00+01:00", "3", "V.O.S.E."),
        ("2026-12-11T20:00:00+01:00", None, "V.O.S.E."),
    ]
    assert [s.ticket_url for s in film.shows] == [
        "https://example.com/booking", "https://example.com/other",
    ]


def test_allows_exact_balmes_and_distinct_ticket_link():
    film, = parse(payload([
        row("2026-12-10 21:00:00"),
        row("2026-12-10 21:00:00", urlticket="https://example.com/booking"),
    ], 16750134, "balmes-multicines"), "Mooby Balmes")
    assert film.cinema == "Mooby Balmes"
    assert film.url == "https://example.com/booking"
    show, = film.shows
    assert Show.from_dict(show.to_dict()).ticket_url == film.url
    assert Show.from_dict({"datetime": show.datetime}).ticket_url is None


@pytest.mark.parametrize("ident,slug", [(16988770, "cines-verdi-madrid"), (16750126, "cinemes-girona"), (16750120, "verdi-park")])
def test_rejects_bad_fuzzy_matches(ident, slug):
    with pytest.raises(ValueError, match="no dated sessions"):
        parse(payload([row("2026-12-10 21:00:00")], ident, slug))


def test_no_sessions_or_provider_error_fails_closed():
    with pytest.raises(ValueError, match="no dated sessions"):
        parse(payload([]))
    with pytest.raises(ValueError, match="request failed"):
        parse({"id": 1, "result": {"isError": True}})


def test_fetch_handles_non_success_no_retry_or_redirect(monkeypatch):
    def fake_post(url, **kwargs):
        assert url == MCP_URL
        assert kwargs["allow_redirects"] is False
        assert kwargs["json"]["params"]["arguments"]["cine"] == "Verdi Barcelona"
        return type("Response", (), {"status_code": 429})()
    monkeypatch.setattr("scrapers.cartelera_cines.requests.post", fake_post)
    with pytest.raises(RuntimeError, match="HTTP 429"):
        CarteleraCinesScraper("Verdi").fetch()

def test_keeps_metadata_for_safe_identity_resolution():
    item = payload([row("2026-12-10 21:00:00")], 16750134, "balmes-multicines")
    body = json.loads(item["result"]["content"][0]["text"])
    body["data"]["peliculas"][0].update(titulo="Fatherland", duracion=82,
        fecha_estreno="2026-12-02", directores_texto="Paweł Pawlikowski")
    item["result"]["content"][0]["text"] = json.dumps(body)
    film, = parse(item, "Mooby Balmes")
    assert film.runtime_minutes == 82
    assert film._source_release_year == 2026
    assert film._source_directors == ("Paweł Pawlikowski",)
