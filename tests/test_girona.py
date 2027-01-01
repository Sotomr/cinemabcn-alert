from datetime import date
from types import SimpleNamespace
import pytest
from scrapers.girona import GironaScraper


def test_filters_dates_and_preserves_known_versions():
    body = """<main class="prerender-seo"><h1>Cartelera de Cinemes Girona</h1>
    <h3>jueves, 31 de diciembre</h3><ul>
    <li>20:00 · <a href="/barcelona/pelicula/test">Test</a> (vo)</li>
    <li>20:00 · <a href="/barcelona/pelicula/test">Test</a> (vo)</li>
    <li>25:00 · <a href="/barcelona/pelicula/test">Test</a> (vo)</li></ul>
    <h3>viernes, 1 de enero</h3><ul>
    <li>18:30 · <a href="/barcelona/pelicula/test">Test</a></li></ul>
    <h3>sábado, 9 de enero</h3><ul>
    <li>18:30 · <a href="/barcelona/pelicula/test">Test</a></li></ul></main>"""
    film, = GironaScraper().parse(body, date(2026, 12, 31), date(2027, 1, 6))
    assert film.cinema == "Cinemes Girona"
    assert [(s.datetime, s.language) for s in film.shows] == [
        ("2026-12-31T20:00:00+01:00", "VO"), ("2027-01-01T18:30:00+01:00", None)]


def test_rejects_mismatched_cinema():
    with pytest.raises(ValueError):
        GironaScraper().parse('<main class="prerender-seo"><h1>Cartelera de otro cine</h1></main>',
                             date(2026, 12, 31), date(2027, 1, 6))


def test_fetch_adds_movie_metadata_for_the_linked_title(monkeypatch):
    def get(url, **kwargs):
        if "/cines/" in url:
            body = """<main class="prerender-seo"><h1>Cartelera de Cinemes Girona</h1>
            <h3>viernes, 1 de enero</h3><ul>
            <li>18:30 · <a href="/barcelona/pelicula/coward">Coward</a></li></ul></main>"""
        else:
            assert url == "https://recine.es/barcelona/pelicula/coward"
            body = """<script type="application/ld+json">{"@graph": [
            {"@type": "Movie", "name": "Coward", "dateCreated": "2017", "url": "https://recine.es/other"},
            {"@type": "Movie", "name": "Coward", "dateCreated": "2026", "duration": "PT125M",
             "url": "https://recine.es/barcelona/pelicula/coward"}
            ]}</script>"""
        return SimpleNamespace(status_code=200, content=body.encode())

    monkeypatch.setattr("scrapers.girona.requests.get", get)
    film, = GironaScraper(start=date(2027, 1, 1)).fetch()
    assert film.title == "Coward" and film.release_year == 2026 and film.runtime_minutes == 125
