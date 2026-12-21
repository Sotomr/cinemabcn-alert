from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional


def positive_minutes(value: object) -> int | None:
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 9:
        value = int(value)
    return value if type(value) is int and value > 0 else None


@dataclass
class Show:
    datetime: str
    room: Optional[str] = None
    language: Optional[str] = None
    ticket_url: str | None = None
    projection_format: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = {
            "datetime": self.datetime,
            "room": self.room,
            "language": self.language,
        }
        if self.ticket_url is not None:
            data["ticket_url"] = self.ticket_url
        if self.projection_format is not None:
            data["projection_format"] = self.projection_format
        return data

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Show":
        return Show(
            datetime=d["datetime"],
            room=d.get("room"),
            language=d.get("language"),
            ticket_url=d.get("ticket_url"),
            projection_format=d.get("projection_format"),
        )


@dataclass
class Film:
    cinema: str
    title: str
    url: str
    source_section: str
    shows: List[Show] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)
    # Nota corta p. ej. "★ 7.4 TMDb" (opcional, desde API)
    rating: Optional[str] = None
    imdb_id: Optional[str] = None
    runtime_minutes: int | None = None
    _runtime_priority: int = field(default=0, init=False, repr=False, compare=False)

    def set_runtime(self, value: object, *, source: str) -> None:
        priority = {"cinema": 0, "tmdb": 1, "imdb": 2}[source]
        if (minutes := positive_minutes(value)) is not None and priority >= self._runtime_priority:
            self.runtime_minutes = minutes
            self._runtime_priority = priority

    def to_dict(self) -> dict[str, Any]:
        return {
            "cinema": self.cinema,
            "title": self.title,
            "url": self.url,
            "source_section": self.source_section,
            "shows": [s.to_dict() for s in self.shows],
            "labels": list(self.labels),
            "rating": self.rating,
            "imdb_id": self.imdb_id,
            "runtime_minutes": self.runtime_minutes,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Film":
        shows_raw = d.get("shows") or []
        return Film(
            cinema=d["cinema"],
            title=d["title"],
            url=d.get("url", ""),
            source_section=d.get("source_section", ""),
            shows=[Show.from_dict(s) for s in shows_raw],
            labels=list(d.get("labels") or []),
            rating=d.get("rating"),
            imdb_id=d.get("imdb_id"),
            runtime_minutes=positive_minutes(d.get("runtime_minutes")),
        )


@dataclass
class Snapshot:
    fetched_at: str
    films: List[Film]

    def to_dict(self) -> dict[str, Any]:
        return {
            "fetched_at": self.fetched_at,
            "films": [f.to_dict() for f in self.films],
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Snapshot":
        films_raw = d.get("films") or []
        return Snapshot(
            fetched_at=d["fetched_at"],
            films=[Film.from_dict(f) for f in films_raw],
        )
