from datetime import date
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
