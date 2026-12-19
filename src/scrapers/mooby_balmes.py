from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urljoin, urlsplit
from typing import Any, Dict, List, Optional

from models import Film, Show
from utils import screening_language, split_screening_version

from .base import BaseScraper

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://www.moobycinemas.com/balmes"


def _extract_shops_json(html: str) -> Optional[Dict[str, Any]]:
    # raw_decode respects braces and escapes inside strings. A regex locates the
    # assignment only, never the end of the JSON object.
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\bwindow\s*\.\s*shops\s*=\s*", html):
        try:
            val, _ = decoder.raw_decode(html[match.end():])
        except json.JSONDecodeError:
            continue
        if isinstance(val, dict):
            return val
    return None


def _find_balmes_shop(shops: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    for _sid, shop in shops.items():
        if not isinstance(shop, dict):
            continue
        raw_slug = shop.get("slug")
        slug = raw_slug.strip().rstrip("/").lower() if isinstance(raw_slug, str) else ""
        if slug.split("/")[-1] == "balmes":
            return shop
    return None


def _perf_to_show(perf: Dict[str, Any], language: str | None = None) -> Optional[Show]:
    raw = (perf.get("time") or "").strip()
    if len(raw) < 14 or not raw.isdigit():
        return None
    try:
        dt = datetime.strptime(raw[:14], "%Y%m%d%H%M%S")
    except ValueError:
        return None
    version = screening_language(str(perf.get("version") or "")) or language
    return Show(datetime=dt.strftime("%Y%m%d %H:%M"), room=perf.get("hall_name"), language=version)


def _film_url_for_event(ev: Dict[str, Any], base: str) -> str:
    imdb = (ev.get("imdbid") or "").strip()
    if imdb.startswith("tt") and len(imdb) >= 9:
        return f"https://www.imdb.com/title/{imdb}/"
    return base


def _event_source_url(value: Any, base: str) -> str:
    if not isinstance(value, str) or not value.strip():
        return base
    url = urljoin(base, value)
    parsed = urlsplit(url)
    if parsed.scheme == "https" and parsed.hostname == urlsplit(base).hostname:
        return url
    return base


def _parse_screening_json_ld(html: str, base: str) -> list[Film]:
    """Accept an explicit Balmes location and timestamp; do not infer sessions
    from premiere dates or screenings at other Mooby cinemas."""
    from bs4 import BeautifulSoup
    films = []

    def walk(node, location=None, film_node=None):
        if isinstance(node, list):
            for entry in node:
                walk(entry, location, film_node)
        if not isinstance(node, dict):
            return
        loc = node.get("location") or location
        film_data = node.get("workPresented") or film_node
        kind = node.get("@type")
        kinds = [kind] if isinstance(kind, str) else kind if isinstance(kind, list) else []
        if any(isinstance(k, str) and k.rsplit("/", 1)[-1] == "ScreeningEvent" for k in kinds):
            venue = loc.get("name", "") if isinstance(loc, dict) else loc or ""
            start = str(node.get("startDate", ""))
            title = (film_data.get("name") if isinstance(film_data, dict) else None) or node.get("name")
            if isinstance(venue, str) and re.search(r"\b(?:mooby |cines )?balmes\b", venue, re.I) and title and "T" in start:
                try:
                    dt = datetime.fromisoformat(start)
                except ValueError:
                    pass
                else:
                    if dt.tzinfo:
                        dt = dt.astimezone(ZoneInfo("Europe/Madrid"))
                    _, language = split_screening_version(str(node.get("name") or title))
                    title, title_language = split_screening_version(str(title))
                    films.append(Film(
                        "Mooby Balmes", title,
                        _event_source_url(node.get("url"), base), "mooby-screening-jsonld",
                        [Show(dt.strftime("%Y%m%d %H:%M"), language=language or title_language)],
                    ))
        for key in ("@graph", "subEvent", "itemListElement", "item"):
            if key in node:
                walk(node[key], loc, film_data)

    for script in BeautifulSoup(html, "html.parser").select("script[type='application/ld+json']"):
        try:
            walk(json.loads(script.string or ""))
        except json.JSONDecodeError:
            continue
    return films


class MoobyBalmesScraper(BaseScraper):
    cinema_name = "Mooby Balmes"

    def fetch(self) -> List[Film]:
        import requests

        from utils import DEFAULT_HEADERS

        url = (os.getenv("MOOBY_BALMES_URL") or "").strip() or DEFAULT_URL
        r = requests.get(url, headers=DEFAULT_HEADERS, timeout=15)
        # Some official pages serve a 202 HTML challenge rather than a schedule.
        # Mark unavailable explicitly; do not follow or attempt the challenge.
        html_text = r.text
        if "/.well-known/sgcaptcha/" in html_text:
            raise RuntimeError("Mooby Balmes: el web demana verificació d'accés")
        r.raise_for_status()
        shops = _extract_shops_json(html_text)
        shop = _find_balmes_shop(shops) if shops else None

        raw_films: List[Film] = []
        events = (shop.get("events") or []) if shop else []
        for ev in events:
            if not isinstance(ev, dict):
                continue
            title = (ev.get("locale_title") or ev.get("name") or "").strip()
            title, language = split_screening_version(title)
            if not title:
                continue
            shows = [
                s for row in (ev.get("performances") or [])
                if isinstance(row, dict) and (s := _perf_to_show(row, language))
            ]
            if not shows:
                continue
            imdb = (ev.get("imdbid") or "").strip()
            raw_films.append(
                Film(
                    cinema=self.cinema_name,
                    title=title,
                    url=_event_source_url(ev.get("url") or ev.get("slug"), url),
                    source_section="moobycinemas-embed",
                    shows=shows,
                    labels=[f"IMDb:{imdb}"] if re.fullmatch(r"tt\d{7,}", imdb) else [],
                )
            )
        if not raw_films:
            raw_films = _parse_screening_json_ld(html_text, url)
        if not raw_films:
            raise RuntimeError("Mooby Balmes: no s'han trobat horaris verificables a la font oficial")

        from utils import film_title_dedupe_key, global_top_display_title

        merged: dict[str, Film] = {}
        for film in raw_films:
            nk = film_title_dedupe_key(film.title)
            if nk not in merged:
                merged[nk] = film
                continue
            ex = merged[nk]
            seen_dt = {(item.datetime, item.room, item.language) for item in ex.shows}
            for show in film.shows:
                key = (show.datetime, show.room, show.language)
                if key not in seen_dt:
                    ex.shows.append(show)
                    seen_dt.add(key)
            if len(global_top_display_title(film.title)) < len(
                global_top_display_title(ex.title)
            ):
                ex.title = film.title
            if ex.url == url and film.url != url:
                ex.url = film.url
            ex.labels = list(dict.fromkeys([*ex.labels, *film.labels]))

        films = list(merged.values())
        for f in films:
            f.shows.sort(key=lambda show: show.datetime)
            clean = global_top_display_title(f.title).strip()
            if clean:
                f.title = clean

        logger.info(
            "Mooby Balmes: %s pel·lícules amb sessions (%s entrades abans de fusionar)",
            len(films),
            len(raw_films),
        )
        return films
