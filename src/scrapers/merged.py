from __future__ import annotations

from collections import defaultdict
from copy import copy
from datetime import datetime
from zoneinfo import ZoneInfo

from imdb_identity import title_key
from models import Film, Show
from utils import screening_language
from weekly_digest import session_time

MADRID = ZoneInfo("Europe/Madrid")


def _titles(film: Film) -> set[str]:
    return {key for name in (film.title, *getattr(film, "_source_titles", ())) if (key := title_key(name))}


def _show_matches(primary: Show, other: Show) -> bool:
    if primary.ticket_url and primary.ticket_url == other.ticket_url:
        return True
    primary_lang, other_lang = (
        screening_language(show.language or "") or title_key(show.language or "")
        for show in (primary, other)
    )
    primary_room, other_room = (title_key(show.room or "") for show in (primary, other))
    primary_format, other_format = (title_key(show.projection_format or "") for show in (primary, other))
    return all(not a or not b or a == b for a, b in (
        (primary_lang, other_lang), (primary_room, other_room), (primary_format, other_format),
    ))


def merge_venue_films(official: list[Film], supplemental: list[Film], *, authoritative_venues: frozenset[str] = frozenset()) -> list[Film]:
    """Keep distinct showings and use first-party details for the common ones."""
    now = datetime.now(MADRID)
    by_time = defaultdict(list)
    official_days = set()
    for film in official:
        for show in film.shows:
            if stamp := session_time(show.datetime, now):
                by_time[film.cinema, stamp].append((film, show))
                official_days.add((film.cinema, stamp.date()))

    merged = list(official)
    for film in supplemental:
        unmatched = []
        titles = _titles(film)
        for show in film.shows:
            stamp = session_time(show.datetime, now)
            matches = [
                (primary, actual) for primary, actual in by_time[film.cinema, stamp]
                if (primary.imdb_id == film.imdb_id if primary.imdb_id and film.imdb_id
                    else titles & _titles(primary)) and _show_matches(actual, show)
            ]
            if len(matches) == 1:
                primary, actual = matches[0]
                actual.room = actual.room or show.room
                actual.language = actual.language or show.language
                actual.ticket_url = actual.ticket_url or show.ticket_url
                actual.projection_format = actual.projection_format or show.projection_format
                if primary.runtime_minutes is None:
                    primary.runtime_minutes = film.runtime_minutes
            if not matches:
                # A dated first-party programme is authoritative. Aggregators
                # may still fill dates not yet published by the cinema, but
                # must not add conflicting showtimes to an official day.
                if (film.cinema in authoritative_venues and stamp is not None
                        and (film.cinema, stamp.date()) in official_days):
                    continue
                unmatched.append(show)
        if unmatched:
            remaining = copy(film)
            remaining.shows = unmatched
            merged.append(remaining)
    return merged
