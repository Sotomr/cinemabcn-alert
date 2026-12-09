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
        return soup('<meta http-equiv="refresh" content="0;/.well-known/sgcaptcha/?r=%2Fcartellera">')

    monkeypatch.setattr("utils.fetch_soup", fetch)
    with pytest.raises(RuntimeError, match="verificació"):
        VerdiScraper().fetch()
    assert len(attempted) == 1
