import sys
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from scrapers.verdi import VerdiScraper, _parse_cartelera, _parse_detail_shows


def soup(html):
    return BeautifulSoup(html, "html.parser")


def test_catalogue_links_are_official_and_film_specific():
    doc = soup("""
        <nav><h2>Cartellera</h2><a href="/cartellera">Veure</a></nav>
        <main>
          <article><a href="/club-kid">Compra</a><div>
            <h2>Club Kid</h2><a href="/club-kid">+Info</a>
          </div></article>
          <article><h2>La invitación</h2><a href="https://elsewhere.test/film">+Info</a></article>
        </main>
    """)
    assert _parse_cartelera(doc) == [("Club Kid", "https://barcelona.cines-verdi.com/club-kid")]


def test_short_catalan_month_with_ticket_anchors_and_no_duplicate():
    doc = soup("""
        <main><section class="performances-vert">
          <div><time>dimecres <strong>09 DE DES</strong><small>2026</small></time></div>
          <div><a href="https://verdibcn.admit-one.eu/session/A"><time>20:05</time><small>V.O. SUB. CASTELLÀ</small></a></div>
          <div><a href="https://verdibcn.admit-one.eu/session/A"><time>20:05</time><small>V.O. SUB. CASTELLÀ</small></a></div>
          <h4>dijous 10 DE DES<small>2026</small></h4>
          <a href="https://verdibcn.admit-one.eu/session/B">22:30 V.O. SUB. CATALÀ</a>
          <a href="/bad">11:00</a>
        </section></main>
    """)
    shows, _ = _parse_detail_shows(doc)
    assert [(s.datetime, s.language) for s in shows] == [
        ("20261209 20:05", "VOSE"), ("20261210 22:30", "VOSC")
    ]


def test_access_challenge_does_not_try_second_route(monkeypatch):
    attempted = []

    def fetch(url, **kwargs):
        attempted.append(url)
        return '<meta http-equiv="refresh" content="0;/.well-known/sgcaptcha/?r=%2Fcartellera">'

    monkeypatch.setattr("scrapers.verdi.fetch_public_html", fetch)
    with pytest.raises(RuntimeError, match="verificació"):
        VerdiScraper().fetch()
    assert len(attempted) == 1


def test_real_verdi_detail_preserves_weekend_tickets_and_runtime(monkeypatch):
    detail = (Path(__file__).parent / "fixtures/verdi_puedes_verlo_todo.html").read_text()
    listing = '<main><a href="/puedes-verlo-todo"><h2>Puedes verlo todo</h2></a></main>'
    monkeypatch.setattr("scrapers.verdi.fetch_public_html",
                        lambda url, **kwargs: listing if url.endswith("/cartellera") else detail)
    film, = VerdiScraper().fetch()
    assert film.runtime_minutes == 174
    assert [show.datetime for show in film.shows] == ["20261225 18:35", "20261226 18:35", "20261227 18:35"]
    assert all(show.language == "VOSE" for show in film.shows)
    assert film.shows[0].ticket_url == "https://verdibcn.admit-one.eu/seats/223122/"


def test_real_verdi_special_is_included_from_the_official_listing(monkeypatch):
    detail = (Path(__file__).parent / "fixtures/verdi_special.html").read_text()
    listing = '<main><a href="/sessio-teta-fatherland"><h2>Sessió Teta: Fatherland</h2></a></main>'
    monkeypatch.setattr("scrapers.verdi.fetch_public_html",
                        lambda url, **kwargs: listing if url.endswith("/cartellera") else detail)
    film, = VerdiScraper().fetch()
    assert film.title == "Sessió Teta: Fatherland"
    show, = film.shows
    assert (show.datetime, show.language) == ("20261227 11:30", "VOSE")
    assert show.ticket_url == "https://verdibcn.admit-one.eu/seats/223109/"
