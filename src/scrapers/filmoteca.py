"""Filmoteca's official monthly agenda, clipped to Butaca's rolling window."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, NavigableString

from models import Film, Show
from utils import screening_language, split_screening_version
from .base import BaseScraper, minutes_from_text

BASE_URL = "https://www.filmoteca.cat"
AGENDA_URL = f"{BASE_URL}/web/ca/view-agenda-mensual"
MADRID = ZoneInfo("Europe/Madrid")
DAY_NAMES = "dilluns dimarts dimecres dijous divendres dissabte diumenge".split()
DAY_NUMBER = re.compile(r"(\w+)\s+(\d{1,2})", re.I)
SHOWTIME = re.compile(r"\s*(\d{1,2}):(\d{2})\s*")
FILM_PATH = re.compile(r"/web/ca/film/[a-z0-9-]+")
SCHOOLS = "/web/ca/cicle/programa-centres-educatius"


def adjacent_month(month: date, offset: int) -> date:
    year, m = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, m + 1, 1)


def window_months(start: date, end: date) -> list[date]:
    if not 0 <= (end - start).days <= 6:
        raise ValueError("Expected one to seven days")
    first = start.replace(day=1)
    return [first] if end.month == first.month else [first, end.replace(day=1)]


def _detail_language(soup: BeautifulSoup) -> str | None:
    for row in soup.select(".table-section"):
        label = row.select_one(".table-section-title")
        value = row.select_one(".table-section-description")
        if label and value and label.get_text(strip=True).casefold() in {"versió", "versión"}:
            return screening_language(value.get_text(" ", strip=True))
    return None


class FilmotecaScraper(BaseScraper):
    cinema_name = "Filmoteca"

    def __init__(self, *, start: date | None = None, end: date | None = None):
        self.start, self.end = start, end

    def parse(self, soup: BeautifulSoup, month: date, start: date, end: date) -> list[Film]:
        agenda = soup.select_one(".content-agenda-mes")
        nav = [soup.select_one(f".arrow-{direction} a[href]") for direction in ("left", "right")]
        expected = [adjacent_month(month, offset).strftime("%Y-%m") for offset in (-1, 1)]
        if not agenda or any(not item or parse_qs(urlsplit(item["href"]).query).get("m") != [value]
                             for item, value in zip(nav, expected)):
            raise ValueError("Filmoteca: unexpected monthly agenda")
        films: dict[str, Film] = {}
        seen: set[tuple[str, str, str | None]] = set()
        for block in agenda.select(".day"):
            heading = block.select_one(".column-day h2")
            match = DAY_NUMBER.fullmatch(heading.get_text(" ", strip=True).lower()) if heading else None
            if not match:
                continue
            try:
                day = month.replace(day=int(match[2]))
            except ValueError:
                continue
            if DAY_NAMES[day.weekday()] != match[1] or not start <= day <= end:
                continue
            for row in block.select(".column-list > ul > li"):
                film = row.find("a", href=True, recursive=False)
                when = SHOWTIME.fullmatch(str(row.contents[0])) if row.contents else None
                if not film or not when or not FILM_PATH.fullmatch(film["href"]):
                    continue
                cycles = row.select('span a[href^="/web/ca/cicle/"]')
                if any(c["href"].startswith(SCHOOLS) for c in cycles):
                    continue
                if any(re.search(r"\b(?:xerrada|conferència)\b", b.get("onclick", ""), re.I) for b in row.select("button")):
                    continue
                title, language = split_screening_version(film.get_text(" ", strip=True))
                for version in row.select(".category, .version, .versio"):
                    language = language or screening_language(version.get_text(" ", strip=True))
                if not title:
                    continue
                subtitle = film.next_sibling
                if isinstance(subtitle, NavigableString) and (alternate := str(subtitle).strip()) and alternate.casefold() != title.casefold():
                    title += f" ({alternate})"
                try:
                    stamp = datetime(day.year, day.month, day.day, int(when[1]), int(when[2]), tzinfo=MADRID).isoformat()
                except ValueError:
                    continue
                url = urljoin(BASE_URL, film["href"])
                key = url, stamp, language
                if key in seen:
                    continue
                seen.add(key)
                entry = films.setdefault(url, Film(self.cinema_name, title, url, "agenda-mensual"))
                for credit in row.select(".more-info .description.mini_text-1"):
                    text = credit.get_text(" ", strip=True)
                    if text and text not in entry.labels:
                        entry.labels.append(text)
                for c in cycles:
                    label = c.get_text(" ", strip=True)
                    if label and label not in entry.labels:
                        entry.labels.append(label)
                entry.shows.append(Show(stamp, language=language))
        return list(films.values())

    def fetch(self) -> list[Film]:
        from utils import fetch_soup

        start = self.start or datetime.now(MADRID).date()
        end = self.end or start + timedelta(days=6)
        grouped: dict[str, Film] = {}
        for month in window_months(start, end):
            soup = fetch_soup(f"{AGENDA_URL}?m={month:%Y-%m}")
            for film in self.parse(soup, month, start, end):
                if film.url in grouped:
                    original = grouped[film.url]
                    original.shows.extend(film.shows)
                    original.labels = list(dict.fromkeys(original.labels + film.labels))
                else:
                    grouped[film.url] = film
        def fill_details(film: Film) -> None:
            try:
                detail = fetch_soup(film.url, timeout=5, retries=1)
            except Exception:
                # The monthly agenda already verified the screening.
                return
            language = _detail_language(detail)
            for show in film.shows:
                show.language = show.language or language
            for row in detail.select(".table-section"):
                label = row.select_one(".table-section-title")
                value = row.select_one(".table-section-description")
                if label and value and label.get_text(strip=True).casefold() in {"durada", "duración"}:
                    film.runtime_minutes = minutes_from_text(value.get_text(" ", strip=True))
                    break

        films = list(grouped.values())
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(fill_details, films))
        return films
