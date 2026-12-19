from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from typing import List
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from models import Film, Show
from utils import screening_language, split_screening_version

from .base import BaseScraper

logger = logging.getLogger(__name__)

BASE_URL = "https://www.filmoteca.cat"
AGENDA_URL = f"{BASE_URL}/web/ca/view-agenda-setmanal"

_CATALAN_DAYS = {
    "dilluns": 0,
    "dimarts": 1,
    "dimecres": 2,
    "dijous": 3,
    "divendres": 4,
    "dissabte": 5,
    "diumenge": 6,
}

_CATALAN_MONTHS = {
    "gener": 1, "febrer": 2, "març": 3, "abril": 4,
    "maig": 5, "juny": 6, "juliol": 7, "agost": 8,
    "setembre": 9, "octubre": 10, "novembre": 11, "desembre": 12,
}


_AGENDA_DATE = re.compile(
    r"^(?:(?P<weekday>[^\W\d_]+)\s+)?(?P<day>\d{1,2})"
    r"(?:\s+(?:d[e’']\s*)?(?P<month>[^\W\d_]+))?"
    r"(?:\s+(?:de\s+)?(?P<year>\d{4}))?$",
    re.I,
)


def _resolve_day(header: str, reference: date) -> date | None:
    match = _AGENDA_DATE.fullmatch(header.casefold())
    if not match:
        return None
    day = int(match["day"])
    month = _CATALAN_MONTHS.get(match["month"] or "")
    weekday = _CATALAN_DAYS.get(match["weekday"] or "")
    if match["month"] and month is None:
        return None
    if month:
        years = [int(match["year"])] if match["year"] else range(reference.year - 1, reference.year + 2)
        candidates = []
        for year in years:
            try:
                candidates.append(date(year, month, day))
            except ValueError:
                continue
        return min(candidates, key=lambda value: abs(value - reference), default=None)

    # A weekly agenda can include days on either side of the reference date.
    candidates = (reference + timedelta(days=delta) for delta in range(-6, 7))
    return next(
        (value for value in candidates if value.day == day and (weekday is None or value.weekday() == weekday)),
        None,
    )


def _detail_language(soup) -> str | None:
    for row in soup.select(".table-section"):
        label = row.select_one(".table-section-title")
        value = row.select_one(".table-section-description")
        if label and value and label.get_text(strip=True).casefold() in {"versió", "versión"}:
            return screening_language(value.get_text(" ", strip=True))
    return None


class FilmotecaScraper(BaseScraper):
    cinema_name = "Filmoteca"

    def fetch(self) -> List[Film]:
        from utils import fetch_soup

        reference = datetime.now(ZoneInfo("Europe/Madrid")).date()
        soup = fetch_soup(AGENDA_URL)
        films = self._parse_agenda(soup, reference)
        versions: dict[str, str | None] = {}
        for film in films:
            missing = [show for show in film.shows if not show.language]
            if not missing or not film.url.startswith(f"{BASE_URL}/web/ca/film/"):
                continue
            if film.url not in versions:
                try:
                    detail = fetch_soup(film.url, timeout=5, retries=1)
                    versions[film.url] = _detail_language(detail)
                except Exception as exc:
                    logger.debug("Filmoteca: no se pudo leer la versión de %s: %s", film.url, exc)
                    versions[film.url] = None
            for show in missing:
                show.language = versions[film.url]
        logger.info("Filmoteca: %s películas", len(films))
        return films

    def _parse_agenda(self, soup, reference: date) -> List[Film]:
        films: List[Film] = []

        for block in soup.select(".block-day"):
            h2 = block.select_one("h2")
            if not h2:
                continue
            day = _resolve_day(h2.get_text(" ", strip=True), reference)
            if day is None:
                continue
            date_str = day.strftime("%Y%m%d")

            for card in block.select(".card"):
                hora_el = card.select_one(".hour, .hora")
                hora_text = hora_el.get_text(strip=True) if hora_el else ""
                time_m = re.search(r"(\d{1,2}):(\d{2})", hora_text)

                title_el = card.select_one(".titl a") or card.select_one(".titl")
                if not title_el:
                    continue
                title, language = split_screening_version(title_el.get_text(" ", strip=True))
                if not title or len(title) < 2:
                    continue

                href = ""
                if title_el.name == "a" and title_el.get("href"):
                    href = urljoin(BASE_URL, title_el["href"])

                subtitle_el = card.select_one(".content-card > .description.mini_text-1")
                original_title = subtitle_el.get_text(strip=True) if subtitle_el else ""

                director_year = ""
                more_info = card.select(".more-info .description.mini_text-1")
                if more_info:
                    director_year = more_info[0].get_text(strip=True)

                cycle_el = card.select_one(".text-alternative, .text-alternatius")
                cycle = cycle_el.get_text(strip=True) if cycle_el else ""

                display_title = title
                if original_title and original_title.lower() != title.lower():
                    display_title = f"{title} ({original_title})"

                labels: List[str] = []
                if cycle:
                    labels.append(cycle)
                if director_year:
                    labels.append(director_year)

                for element in card.select(".category, .version, .versio"):
                    if language:
                        break
                    language = screening_language(element.get_text(" ", strip=True))

                shows: List[Show] = []
                if time_m:
                    hh = time_m.group(1).zfill(2)
                    mm = time_m.group(2)
                    shows.append(Show(datetime=f"{date_str} {hh}:{mm}", language=language))

                films.append(
                    Film(
                        cinema=self.cinema_name,
                        title=display_title,
                        url=href,
                        source_section="agenda-setmanal",
                        shows=shows,
                        labels=labels,
                    )
                )

        return films
