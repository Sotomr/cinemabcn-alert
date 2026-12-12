from datetime import date

import pytest
from bs4 import BeautifulSoup
from scrapers.filmoteca import FilmotecaScraper, window_months


def page(prev, nxt, day, *rows):
    return BeautifulSoup(f'''<div class="arrow-left"><a href="?m={prev}"></a></div>
        <div class="arrow-right"><a href="?m={nxt}"></a></div>
        <div class="content-agenda-mes"><div class="day">
        <div class="column-day"><h2>{day}</h2></div>
        <div class="column-list"><ul>{''.join(rows)}</ul></div></div></div>''', "html.parser")


def test_matching_december_and_january_without_out_of_window_listings():
    start, end = date(2026, 12, 31), date(2027, 1, 6)
    dec, jan = window_months(start, end)
    assert (dec, jan) == (date(2026, 12, 1), date(2027, 1, 1))
    row = '<li>20:00 <a href="/web/ca/film/example">Example</a></li>'
    data = FilmotecaScraper().parse(page("2026-11", "2027-01", "Dijous 31", row, row), dec, start, end)
    assert [s.datetime for f in data for s in f.shows] == ["2026-12-31T20:00:00+01:00"]
    data = FilmotecaScraper().parse(page("2026-12", "2027-02", "Divendres 1", row), jan, start, end)
    assert [s.datetime for f in data for s in f.shows] == ["2027-01-01T20:00:00+01:00"]
    assert FilmotecaScraper().parse(page("2026-12", "2027-02", "Dijous 7", row), jan, start, end) == []
    with pytest.raises(ValueError):
        FilmotecaScraper().parse(page("2026-11", "2027-01", "Divendres 1", row), jan, start, end)


def test_excludes_school_and_non_screening_events_but_keeps_double_bill():
    d = date(2026, 12, 16)
    html = page("2026-11", "2027-01", "Dimecres 16",
        '<li>10:30 <a href="/web/ca/film/class">Class</a><span><a href="/web/ca/cicle/programa-centres-educatius-2026-2027">Centres educatius</a></span></li>',
        '<li>17:00 <a href="/web/ca/film/talk">Talk</a><button onclick="Xerrada">Details</button></li>',
        '<li>20:00 <a href="/web/ca/film/double">One | Two</a><button onclick="Presentació">Details</button></li>')
    assert [x.title for x in FilmotecaScraper().parse(html, d.replace(day=1), d, d)] == ["One | Two"]
