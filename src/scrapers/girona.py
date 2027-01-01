"""Public, dated screenings for the Carrer de Girona cinema in Barcelona."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from imdb_identity import title_key
from models import Film, Show
from utils import screening_language, split_screening_version

from .base import BaseScraper

SOURCE_URL = "https://recine.es/cines/cinemes-girona"
OFFICIAL_URL = "https://cinemesgirona.cat/cartellera/"
MADRID = ZoneInfo("Europe/Madrid")
MONTHS = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
WEEKDAYS = "lunes martes miércoles jueves viernes sábado domingo".split()
DAY = re.compile(r"([a-záéíóú]+), (\d{1,2}) de ([a-z]+)(?: de (\d{4}))?", re.I)
ROW = re.compile(r"(\d{2}):(\d{2})\s*·\s*")


def _apply_movie_detail(film: Film, url: str, body: bytes) -> None:
    soup = BeautifulSoup(body, "html.parser")
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.get_text())
        except ValueError:
            continue
        graph = data.get("@graph") if isinstance(data, dict) else None
        if not isinstance(graph, list):
            continue
        for movie in graph:
            if not isinstance(movie, dict) or movie.get("@type") != "Movie" or movie.get("url") != url:
                continue
            name = movie.get("name")
            if not isinstance(name, str) or title_key(name) != title_key(film.title):
                continue
            year = movie.get("dateCreated")
            if isinstance(year, str) and re.fullmatch(r"(?:18|19|20)[0-9]{2}", year):
                film.release_year = int(year)
            duration = movie.get("duration")
            if isinstance(duration, str) and (minutes := re.fullmatch(r"PT([0-9]{1,3})M", duration)):
                film.set_runtime(minutes[1], source="cinema")
            return


class GironaScraper(BaseScraper):
    cinema_name = "Cinemes Girona"

    def __init__(self, *, start: date | None = None, end: date | None = None):
        self.start, self.end = start, end

    def fetch(self) -> list[Film]:
        start = self.start or datetime.now(MADRID).date()
        end = self.end or start + timedelta(days=6)
        response = requests.get(SOURCE_URL, timeout=(5, 10), allow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError(f"RE:CINE: HTTP {response.status_code}")
        movies = self._parse_listings(response.content, start, end)

        def fill_detail(item: tuple[str, Film]) -> None:
            href, film = item
            url = urljoin(SOURCE_URL, href)
            try:
                detail = requests.get(url, timeout=(3, 5), allow_redirects=False)
            except requests.RequestException:
                return
            if detail.status_code == 200:
                _apply_movie_detail(film, url, detail.content)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(fill_detail, movies.items()))
        return list(movies.values())

    def parse(self, body: bytes | str, start: date, end: date) -> list[Film]:
        return list(self._parse_listings(body, start, end).values())

    def _parse_listings(self, body: bytes | str, start: date, end: date) -> dict[str, Film]:
        if not 0 <= (end - start).days <= 6:
            raise ValueError("Expected a window of one to seven days")
        soup = BeautifulSoup(body, "html.parser")
        main = soup.select_one("main.prerender-seo")
        heading = main and main.select_one("h1")
        if not heading or heading.get_text(" ", strip=True).casefold() != "cartelera de cinemes girona":
            raise ValueError("RE:CINE: unexpected cinema")
        dates = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        movies: dict[str, Film] = {}
        seen: set[tuple[str, str, str | None]] = set()
        for heading in main.select("h3"):
            match = DAY.fullmatch(heading.get_text(" ", strip=True).casefold())
            if not match:
                continue
            weekday, number, month, year = match.groups()
            if month not in MONTHS or weekday not in WEEKDAYS:
                continue
            day = next((d for d in dates if d.day == int(number)
                        and d.month == MONTHS.index(month) + 1 and d.weekday() == WEEKDAYS.index(weekday)
                        and (not year or d.year == int(year))), None)
            group = heading.find_next_sibling()
            if day is None or group is None or group.name != "ul":
                continue
            for row in group.find_all("li", recursive=False):
                link = row.find("a", href=True)
                time_match = ROW.match(row.get_text(" ", strip=True))
                if not link or not time_match:
                    continue
                href = str(link["href"])
                title, title_language = split_screening_version(link.get_text(" ", strip=True))
                if not title or not re.fullmatch(r"/barcelona/pelicula/[a-z0-9-]+", href):
                    continue
                try:
                    hour, minute = map(int, time_match.groups())
                    stamp = datetime(day.year, day.month, day.day, hour, minute, tzinfo=MADRID).isoformat()
                except ValueError:
                    continue
                suffix = "".join(str(part) for part in link.next_siblings).strip()
                raw_version = suffix.strip("() ").upper()
                version = (raw_version if raw_version in {"CASTELLÀ", "CATALÀ"}
                           else screening_language(raw_version)) or title_language
                key = href, stamp, version
                if key not in seen:
                    seen.add(key)
                    movies.setdefault(href, Film(self.cinema_name, title, OFFICIAL_URL, "RE:CINE")).shows.append(
                        Show(stamp, language=version))
        if not movies:
            raise ValueError("RE:CINE: no dated Cinemes Girona screenings")
        for film in movies.values():
            film.shows.sort(key=lambda show: show.datetime)
        return movies
