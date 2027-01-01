from datetime import date, datetime
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from models import Film, Show
from scrapers.filmoteca import FilmotecaScraper, _detail_language
from scrapers.girona import GironaScraper
from scrapers.malda import _parse_malda_sessions
from scrapers.renoir import RenoirScraper
from scrapers.zumzeig import _read_upcoming_details


def test_filmoteca_uses_header_month_and_scopes_the_subtitle():
    soup = BeautifulSoup("""
      <div class="arrow-left"><a href="?m=2026-12"></a></div>
      <div class="arrow-right"><a href="?m=2027-02"></a></div>
      <div class="content-agenda-mes">
        <div class="day">
          <div class="column-day"><h2>Divendres 1</h2></div>
          <div class="column-list"><ul>
            <li>17:00 <a href="/web/ca/film/billy-elliot">Billy Elliot</a>
              <span class="category">V.O.</span>
              <div class="more-info"><div class="description mini_text-1">Stephen Daldry, 2000</div></div>
            </li>
            <li>19:00 <a href="/web/ca/film/fragil">Frágil Como o Mundo</a> Frágil como el mundo
              <div class="more-info"><div class="description mini_text-1">Rita Azevedo Gomes, 2002</div></div>
            </li>
          </ul></div>
        </div>
      </div>
    """, "lxml")
    billy, fragil = FilmotecaScraper().parse(soup, date(2027, 1, 1), date(2026, 12, 31), date(2027, 1, 6))
    assert billy.title == "Billy Elliot"
    assert billy.labels == ["Stephen Daldry, 2000"]
    assert billy.shows[0].datetime == "2027-01-01T17:00:00+01:00"
    assert billy.shows[0].language == "VO"
    assert fragil.title == "Frágil Como o Mundo (Frágil como el mundo)"
    assert fragil.labels == ["Rita Azevedo Gomes, 2002"]


def test_filmoteca_reads_version_from_technical_metadata():
    detail = BeautifulSoup("""
        <div class="table-section">
          <span class="table-section-title">Versió</span>
          <span class="table-section-description">VOSC (Versió original amb subtítols en català)</span>
        </div>
    """, "lxml")
    assert _detail_language(detail) == "VOSC"


def test_renoir_dates_must_be_verified_in_the_requested_window():
    listing = """
        <div class="my-account-content">
          <a href="/pelicula/test/">Test Film</a>
          <small>Versión Original subtitulada a Castellano</small>
          <div class="pase-cartelera">20:15</div>
        </div>
    """
    start, end = date(2026, 12, 30), date(2027, 1, 5)
    scraper = RenoirScraper()
    assert scraper._parse_cartelera(BeautifulSoup(listing, "lxml"), start, end) == []
    assert scraper._parse_cartelera(
        BeautifulSoup("<h5>Pases de Renoir Floridablanca para el Sábado 9 enero</h5>" + listing, "lxml"),
        start, end,
    ) == []
    soup = BeautifulSoup("<h5>Pases de Renoir Floridablanca para el Viernes 1 enero</h5>" + listing, "lxml")
    film, = scraper._parse_cartelera(soup, start, end)
    assert film.shows[0].datetime == "20270101 20:15"
    assert film.shows[0].language == "VOSE"


def test_malda_weekday_dates_already_roll_over():
    shows = _parse_malda_sessions("SESIONES\nJu 31\n22:00h\nVi 1\n00:30h (VOE)", date(2026, 12, 31))
    assert [(show.datetime, show.language) for show in shows] == [
        ("20261231 22:00", None), ("20270101 00:30", "VOE"),
    ]


def test_girona_preserves_published_year_and_group_version():
    body = """
      <main class="prerender-seo"><h1>Cartelera de Cinemes Girona</h1>
        <h3>jueves, 31 de diciembre de 2026</h3><ul>
          <li>22:00 · <a href="/barcelona/pelicula/test">Test Film</a> (VOE)</li>
        </ul>
        <h3>viernes, 1 de enero de 2021</h3><ul>
          <li>20:00 · <a href="/barcelona/pelicula/test">Test Film</a> (VOSE)</li>
        </ul>
        <h3>viernes, 1 de enero de 2027</h3><ul>
          <li>00:30 · <a href="/barcelona/pelicula/test">Test Film</a> (Doblada)</li>
        </ul>
      </main>
    """
    film, = GironaScraper().parse(body, date(2026, 12, 31), date(2027, 1, 6))
    assert [(show.datetime, show.language) for show in film.shows] == [
        ("2026-12-31T22:00:00+01:00", "VOE"), ("2027-01-01T00:30:00+01:00", "Doblada"),
    ]


def test_zumzeig_reads_original_title_after_runtime(monkeypatch):
    detail = BeautifulSoup("""
    <div class="rowcontent">
      <p>Duración: 103 min</p>
      <p>Título original: Succederà questa notte</p>
    </div>
    """, "lxml")
    monkeypatch.setattr("scrapers.zumzeig.fetch_soup", lambda *args, **kwargs: detail)
    date_key = datetime.now(ZoneInfo("Europe/Madrid")).strftime("%Y%m%d")
    base = "https://zumzeigcine.coop/"
    film = Film("Zumzeig", "Sucederá esta noche", base + "es/cine/films/example", "calendari",
                [Show(f"{date_key} 20:30")])
    _read_upcoming_details([film], base)
    assert film.runtime_minutes == 103 and film.labels == ["Succederà questa notte"]
