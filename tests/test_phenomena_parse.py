import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from bs4 import BeautifulSoup

from models import Film
from scrapers.phenomena import _apply_detail, _parse_experience_cartelera, _parse_shows_from_block


def test_parse_shows_from_block_snippet():
    html = """
    <div class="cartelera bloque50">
      <div class="lista-sesiones">
        <div class="fch-format">21/03/2026</div>
        <div class="sesiones-dia">
          <div class="grupo cont-ses"><div>18:30h</div></div>
          <div class="grupo cont-ses"><div>22:00h</div></div>
        </div>
      </div>
    </div>
    """
    soup = BeautifulSoup(html, "lxml")
    block = soup.select_one("div.cartelera")
    shows = _parse_shows_from_block(block)
    assert len(shows) == 2
    assert shows[0].datetime == "20260321 18:30"
    assert shows[1].datetime == "20260321 22:00"


def test_parse_experience_cartelera_minimal():
    html = """
    <div class="cartelera bloque50">
      <div class="cartelera-titulo"><b><div>TEST FILM</div></b></div>
      <div class="cartelera-imagen"><p><a href="https://phenomena-experience.com/index?pag=ficha&evento=1">x</a></p></div>
      <div class="lista-sesiones">
        <div class="fch-format">22/03/2026</div>
        <div class="sesiones-dia">
          <div class="grupo cont-ses"><div>20:00h</div></div>
        </div>
      </div>
    </div>
    """
    soup = BeautifulSoup(html, "lxml")
    films = _parse_experience_cartelera(soup, "https://phenomena-experience.com/index?pag=cartelera")
    assert len(films) == 1
    assert films[0].title == "TEST FILM"
    assert films[0].shows[0].datetime == "20260322 20:00"


def test_new_year_headers_reset_the_previous_date():
    soup = BeautifulSoup("""
    <div class="lista-sesiones">
      <div class="fch-format">31/12/2026</div>
      <div class="sesiones-dia"><div class="grupo cont-ses"><div>22:00h</div></div></div>
      <div class="fch-format">Fecha por confirmar</div>
      <div class="sesiones-dia"><div class="grupo cont-ses"><div>23:00h</div></div></div>
      <div class="fch-format">1/1/2027</div>
      <div class="sesiones-dia"><div class="grupo cont-ses"><div>00:30h</div></div></div>
    </div>
    """, "lxml")
    assert [show.datetime for show in _parse_shows_from_block(soup)] == [
        "20261231 22:00", "20270101 00:30",
    ]


def test_keeps_original_title_and_screening_metadata_separate():
    soup = BeautifulSoup("""
    <div class="cartelera bloque50">
      <div class="cartelera-titulo">
        <div class="ver-ficha">DUNE: PARTE TRES (Proyección en Dolby Atmos, 4K y VOSE)</div>
        <div class="ver-ficha">Dune: Part Three</div>
      </div>
      <div class="lista-sesiones">
        <div class="fch-format">1/1/2027</div>
        <div class="sesiones-dia"><div class="grupo cont-ses"><div>00:30h</div></div></div>
      </div>
    </div>
    """, "lxml")
    film, = _parse_experience_cartelera(soup, "https://phenomena-experience.com/")
    assert film.title == "DUNE: PARTE TRES"
    assert film.labels == ["Dune: Part Three"]
    assert film.shows[0].language == "VOSE"
    assert film.shows[0].projection_format == "Dolby Atmos, 4K"


def test_ficha_reads_only_labeled_year_and_runtime():
    detail = BeautifulSoup("""
    <div class="ficha-informacion-etiqueta"><b>Año</b><span>2010</span></div>
    <div class="ficha-informacion-etiqueta"><b>Duración</b><span>150'</span></div>
    <div class="ficha-informacion-etiqueta"><b>Director</b><span>Christopher Nolan</span></div>
    """, "lxml")
    film = Film("Phenomena", "Origen", "", "cartelera")
    _apply_detail(film, detail)
    assert film.release_year == 2010 and film.runtime_minutes == 150
