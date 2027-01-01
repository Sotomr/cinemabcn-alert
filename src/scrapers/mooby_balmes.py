from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urljoin, urlsplit
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup

from models import Film, Show, positive_minutes
from utils import film_title_dedupe_key, screening_language, split_screening_version

from .base import BaseScraper, fetch_public_html, published_runtime
from .merged import merge_venue_films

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
    raw = str(perf.get("time") or "").strip()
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
    try:
        url = urljoin(base, value)
        parsed = urlsplit(url)
    except ValueError:
        return base
    if parsed.scheme == "https" and parsed.netloc == urlsplit(base).netloc:
        return url
    return base


def _parse_screening_json_ld(html: str, base: str) -> list[Film]:
    """Accept an explicit Balmes location and timestamp; do not infer sessions
    from premiere dates or screenings at other Mooby cinemas."""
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
                    offers = node.get("offers")
                    ticket = _ticket_url(offers.get("url")) if isinstance(offers, dict) else None
                    minutes = _screening_runtime(film_data)
                    films.append(Film(
                        "Mooby Balmes", title,
                        _event_source_url(node.get("url"), base), "mooby-screening-jsonld",
                        [Show(dt.strftime("%Y%m%d %H:%M"), language=language or title_language,
                              ticket_url=ticket or _ticket_url(node.get("url")))],
                        runtime_minutes=minutes,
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


def _screening_runtime(film_data: object) -> int | None:
    duration = film_data.get("duration") if isinstance(film_data, dict) else None
    if isinstance(duration, str) and (match := re.fullmatch(r"PT(?:(\d{1,4})H)?(?:(\d{1,4})M)?", duration)):
        return positive_minutes(60 * int(match[1] or "0") + int(match[2] or "0"))
    return None


def _ticket_url(value: object) -> str | None:
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme == "https" and parsed.netloc == "moobycinemas-balmes.admit-one.eu":
        return value
    return None


def _performance_ticket(row: dict, shop: dict) -> str | None:
    if url := _ticket_url(row.get("shop_url") or row.get("ticket_url")):
        return url
    template = shop.get("shop_url")
    code = str(row.get("performance_code") or "")
    venue = str(shop.get("id") or "")
    if isinstance(template, str) and template.count("%s") == 3 and re.fullmatch(r"[0-9]+", code) and re.fullmatch(r"[0-9]+", venue):
        # Match the order of the replacements in events-grid.js.
        return _ticket_url(template.replace("%s", code, 1).replace("%s", "cat", 1).replace("%s", venue, 1))
    return None


class MoobyBalmesScraper(BaseScraper):
    cinema_name = "Mooby Balmes"

    def fetch(self) -> List[Film]:
        url = (os.getenv("MOOBY_BALMES_URL") or "").strip() or DEFAULT_URL
        return self.parse(fetch_public_html(url, timeout=15), url)

    def parse(self, html_text: str, url: str = DEFAULT_URL) -> List[Film]:
        if "/.well-known/sgcaptcha/" in html_text:
            raise RuntimeError("Mooby Balmes: el web demana verificació d'accés")
        shop = _find_balmes_shop(_extract_shops_json(html_text) or {}) or {}
        soup = BeautifulSoup(html_text, "html.parser")
        cards = {card["x-ref"]: card for card in soup.select("a.event[href][x-ref]")}
        merged: dict[str, Film] = {}
        for ev in shop.get("events") or []:
            if not isinstance(ev, dict):
                continue
            title = str(ev.get("locale_title") or ev.get("name") or "").strip()
            title, title_language = split_screening_version(re.sub(r"\s*\(ATMOS\)\.?$", "", title, flags=re.I).rstrip("."))
            version = str(ev.get("version") or "")
            language = screening_language(version) or title_language
            if not title:
                continue
            shows = []
            for row in ev.get("performances") or []:
                if isinstance(row, dict) and (show := _perf_to_show(row, language)):
                    show.ticket_url = _performance_ticket(row, shop)
                    if "atmos" in str(ev.get("audio") or version).casefold():
                        show.projection_format = "Dolby Atmos"
                    shows.append(show)
            if not shows:
                continue
            imdb = str(ev.get("imdbid") or "").strip()
            imdb = imdb if re.fullmatch(r"tt\d{7,12}", imdb) else None
            card = cards.get(imdb)
            heading = card.select_one("h2") if card else None
            key = imdb or film_title_dedupe_key(title)
            if key not in merged:
                display_title = heading.get_text(" ", strip=True) if heading else title
                source_name, _ = split_screening_version(str(ev.get("name") or "").strip())
                merged[key] = Film(
                    cinema=self.cinema_name,
                    title=display_title,
                    url=_event_source_url(ev.get("url") or ev.get("slug") or (card["href"] if card else None), url),
                    source_section="moobycinemas-embed",
                    imdb_id=imdb,
                    runtime_minutes=published_runtime(card) if card else positive_minutes(ev.get("runtime_minutes")),
                    labels=[source_name] if source_name and source_name.casefold() != display_title.casefold() else [],
                )
                merged[key]._source_titles = (title, str(ev.get("name") or ""))
            film = merged[key]
            seen = {(s.datetime, s.room, s.language, s.projection_format): s for s in film.shows}
            for show in shows:
                identity = (show.datetime, show.room, show.language, show.projection_format)
                if identity not in seen:
                    film.shows.append(show)
                    seen[identity] = show
                elif not seen[identity].ticket_url:
                    seen[identity].ticket_url = show.ticket_url

        films = list(merged.values())
        # ScreeningEvent records can also describe standalone events.
        films = merge_venue_films(films, _parse_screening_json_ld(html_text, url))
        if not films:
            raise RuntimeError("Mooby Balmes: no s'han trobat horaris verificables a la font oficial")
        for film in films:
            film.shows.sort(key=lambda show: show.datetime)
        logger.info("Mooby Balmes: %s pel·lícules amb sessions", len(films))
        return films
