"""Showtimes from the public CarteleraCines.es MCP service (no credentials)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests

from models import Film, Show, positive_minutes
from scrapers.base import BaseScraper

MCP_URL = "https://www.carteleracines.es/mcp_server.php"
MADRID = ZoneInfo("Europe/Madrid")
SOURCE = "CarteleraCines.es"
# The service fuzzy-matches names. Accept only the verified ID and slug pair.
VENUES = {
    "Verdi": ("Verdi Barcelona", 16750120, "verdi", "https://barcelona.cines-verdi.com/cartellera"),
    "Mooby Balmes": ("Mooby Balmes", 16750134, "balmes-multicines", "https://www.moobycinemas.com/balmes"),
}


def _https(url: object) -> str | None:
    if not isinstance(url, str) or any(c.isspace() for c in url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme == "https" and parts.hostname and not parts.username and not parts.password:
            return url
    except ValueError:
        pass
    return None


def _text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


class CarteleraCinesScraper(BaseScraper):
    def __init__(self, cinema_name: str, *, start: date | None = None, end: date | None = None):
        self.cinema_name = cinema_name
        self.query, self.venue_id, self.venue_slug, self.url = VENUES[cinema_name]
        self.start, self.end = start, end

    def fetch(self) -> list[Film]:
        today = self.start or datetime.now(MADRID).date()
        end = self.end or today + timedelta(days=6)
        if not 0 <= (end - today).days <= 6:
            raise ValueError(f"{SOURCE}: expected a window of one to seven days")
        response = requests.post(
            MCP_URL,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_cartelera_cine", "arguments": {
                    "cine": self.query, "fecha_inicio": today.isoformat(), "fecha_fin": end.isoformat(),
                }},
            },
            headers={"Accept": "application/json, text/event-stream"},
            timeout=15,
            allow_redirects=False,
        )
        if response.status_code != 200:
            raise RuntimeError(f"{SOURCE} returned HTTP {response.status_code}")
        return self.parse(response.json(), today, end)

    def parse(self, envelope: object, start: date, end: date) -> list[Film]:
        if not isinstance(envelope, dict) or envelope.get("id") != 1 or envelope.get("error"):
            raise ValueError(f"{SOURCE}: invalid JSON-RPC response")
        result = envelope.get("result")
        if not isinstance(result, dict) or result.get("isError"):
            raise ValueError(f"{SOURCE}: showtime request failed")
        body = result.get("structuredContent")
        if body is None:
            contents = result.get("content")
            blocks = [v for v in contents if isinstance(v, dict) and v.get("type") == "text"] if isinstance(contents, list) else []
            if len(blocks) != 1 or not isinstance(blocks[0].get("text"), str):
                raise ValueError(f"{SOURCE}: missing showtime data")
            body = json.loads(blocks[0]["text"])
        data = body.get("data") if isinstance(body, dict) and body.get("ok") is True else None
        listings = data.get("peliculas") if isinstance(data, dict) else None
        if not isinstance(listings, list):
            raise ValueError(f"{SOURCE}: invalid film list")
        films: list[Film] = []
        for listing in listings:
            if not isinstance(listing, dict) or not (title := _text(listing.get("titulo"))):
                continue
            venues = listing.get("cines")
            venue = venues.get(str(self.venue_id)) if isinstance(venues, dict) else None
            if (not isinstance(venue, dict) or venue.get("id") != self.venue_id
                    or venue.get("slug") != self.venue_slug or not isinstance(venue.get("sesiones"), list)):
                continue
            unique: dict[tuple[str, str | None, str | None], Show] = {}
            for row in venue["sesiones"]:
                if not isinstance(row, dict):
                    continue
                try:
                    dt = datetime.strptime(row.get("fecha_hora", ""), "%Y-%m-%d %H:%M:%S")
                except (TypeError, ValueError):
                    continue
                if not start <= dt.date() <= end:
                    continue
                language, room = _text(row.get("version")), _text(row.get("sala"))
                stamp = dt.replace(tzinfo=MADRID).isoformat()
                key = (stamp, room, language)
                ticket_url = _https(row.get("urlticket"))
                if key not in unique:
                    unique[key] = Show(stamp, room=room, language=language, ticket_url=ticket_url)
                elif not unique[key].ticket_url:
                    unique[key].ticket_url = ticket_url
            if unique:
                shows = sorted(unique.values(), key=lambda show: show.datetime)
                url = (shows[0].ticket_url if len(shows) == 1 else None) or self.url
                film = Film(self.cinema_name, title, url, SOURCE, shows,
                            runtime_minutes=positive_minutes(listing.get("duracion")))
                # The local release date may not be the original production year.
                # Preserve it only as a fallback search hint, never as IMDb authority.
                try:
                    local_year = date.fromisoformat(listing.get("fecha_estreno") or "").year
                    if 1870 <= local_year <= 2099:
                        film._source_release_year = local_year
                except (TypeError, ValueError):
                    pass
                if directors := _text(listing.get("directores_texto")):
                    film._source_directors = tuple(n.strip() for n in directors.split(",") if n.strip())
                films.append(film)
        if not films:
            raise ValueError(f"{SOURCE}: no dated sessions for verified venue {self.cinema_name}")
        return films
