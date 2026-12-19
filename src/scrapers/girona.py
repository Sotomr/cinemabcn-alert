from __future__ import annotations

import logging
import re
from typing import List

from models import Film, Show
from utils import screening_language, split_screening_version

from .base import BaseScraper

logger = logging.getLogger(__name__)

CARTELERA_URL = "https://www.cinemesgirona.cat/cartelera"


class GironaScraper(BaseScraper):
    cinema_name = "Cinemes Girona"

    def fetch(self) -> List[Film]:
        from utils import fetch_soup

        soup = fetch_soup(CARTELERA_URL)
        films: List[Film] = []
        seen_titles: dict[str, Film] = {}

        for article in soup.select("article.article-cartelera"):
            h2 = article.select_one("h2 a[data-titulo]") or article.select_one("h2 a")
            if not h2:
                continue
            title = (
                h2.get("data-titulo", "").strip() or h2.get_text(strip=True)
            )
            title, title_language = split_screening_version(title)
            if not title or len(title) < 2:
                continue

            href = h2.get("href", "")
            url = f"https://www.cinemesgirona.cat{href}" if href and not href.startswith("http") else href

            shows: List[Show] = []
            seen_dt: set[tuple[str, str | None]] = set()
            for group in article.select(".pelicula"):
                versions = set()
                for span in group.select("span"):
                    raw = span.get_text(" ", strip=True)
                    version = screening_language(raw)
                    if raw.upper() in {"CASTELLÀ", "CATALÀ"}:
                        version = raw.upper()
                    if version:
                        versions.add(version)
                language = next(iter(versions)) if len(versions) == 1 else title_language
                for a in group.select("a[title]"):
                    raw = a.get("title", "").strip()
                    m = re.fullmatch(r"(\d{8})\s+(\d{2}:\d{2})", raw)
                    if m:
                        dt_str = f"{m[1]} {m[2]}"
                        if (dt_str, language) not in seen_dt:
                            seen_dt.add((dt_str, language))
                            shows.append(Show(datetime=dt_str, language=language))

            norm_key = title.strip().lower()
            if norm_key in seen_titles:
                existing = seen_titles[norm_key]
                existing_dts = {(s.datetime, s.language) for s in existing.shows}
                for s in shows:
                    if (s.datetime, s.language) not in existing_dts:
                        existing.shows.append(s)
                continue

            film = Film(
                cinema=self.cinema_name,
                title=title,
                url=url,
                source_section="cartelera",
                shows=shows,
                labels=[],
            )
            films.append(film)
            seen_titles[norm_key] = film

        logger.info("Cinemes Girona: %s películas", len(films))
        return films
