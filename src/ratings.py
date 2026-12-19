"""Combine authorized ratings feeds by verified IMDb ID, never by title alone."""
from __future__ import annotations

import csv
import gzip
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from models import Film

logger = logging.getLogger(__name__)
_ID = re.compile(r"tt[0-9]{7,12}\Z")
_IMDB_LINK = re.compile(r'\bhref=["\']https://www\.imdb\.com/title/(tt[0-9]{7,12})/(?=["\'])')
_NAMES = {"imdb": "IMDb", "letterboxd": "Letterboxd", "filmin": "Filmin"}
_SCALES = {"imdb": {10.0}, "letterboxd": {5.0, 10.0}, "filmin": {5.0, 10.0}}
_PROGRAMME = re.compile(
    r"\s[|+]\s|(?:^|[(]\s*|:\s*|\s[-–—]\s+)program(?:a|me)?\b|"
    r"\b(?:(?:sessió|sesión)\s+doble|doble\s+(?:sessió|sesión))\b|"
    r"\bdouble\s+(?:bill|feature)\b|"
    r"\b(?:sessió|sesión)\s+(?:de\s+)?(?:curts|curtmetratges|cortos|cortometrajes)\b|"
    r"\bshort(?:s| films?)\s+screening\b",
    re.IGNORECASE,
)


def is_composite_programme(title: str) -> bool:
    return bool(_PROGRAMME.search(title))


@dataclass(frozen=True)
class RatingSummary:
    score: float
    scores: dict[str, float]
    imdb_id: str | None = None


def rating_summary(film: Film) -> RatingSummary | None:
    """Read trusted structured score data, including from serialized snapshots."""
    if is_composite_programme(film.title):
        return None
    stored = getattr(film, "_external_rating_summary", None)
    if isinstance(stored, RatingSummary):
        return stored
    raw = film.rating or ""
    if not (match := re.match(r"^★\s*([0-9]+(?:\.[0-9]+)?)", raw)):
        return None
    score = _normalized(match[1], 10)
    if score is None:
        return None
    if re.match(r"^★\s*[\d.]+\s+\([123]/3\)", raw):
        plain = re.sub(r"<[^>]*>", "", raw)
        scores = {
            source: val
            for source, label in _NAMES.items()
            if (item := re.search(rf" · {label} ([0-9]+(?:\.[0-9]+)?)(?: · |$)", plain))
            and (val := _normalized(item[1], 10)) is not None
        }
        if not scores:
            return None
    else:
        # Legacy strings often display an IMDb link next to a TMDb score.
        scores = {"tmdb": score}
    return RatingSummary(score, scores, imdb_id_for_film(film))


def imdb_id_for_film(film: Film) -> str | None:
    """Resolve a single-work identity, including IDs in legacy snapshot links."""
    if is_composite_programme(film.title):
        return None
    candidate = film.imdb_id
    if isinstance(candidate, str) and _ID.fullmatch(candidate):
        return candidate
    match = _IMDB_LINK.search(film.rating or "")
    return match[1] if match else None


def _normalized(raw: str, scale: float) -> float | None:
    try:
        n = float(raw)
    except (ValueError, TypeError):
        return None
    return n * (10 / scale) if 0 < n <= scale else None


def _load_imdb(path: Path, ids: set[str]) -> dict[str, float]:
    scores: dict[str, float] = {}
    if not ids or not path.is_file():
        return scores
    try:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8-sig", newline="") as handle:
            rows = csv.DictReader(handle, delimiter="\t")
            if not {"tconst", "averageRating", "numVotes"} <= set(rows.fieldnames or ()):
                raise ValueError("esquema IMDb no reconegut")
            for row in rows:
                film_id = row["tconst"]
                if film_id not in ids:
                    continue
                try:
                    votes = int(row["numVotes"])
                except (ValueError, TypeError):
                    continue
                score = _normalized(row["averageRating"], 10)
                if score is not None and votes > 0:
                    scores[film_id] = score
    except (OSError, EOFError, UnicodeError, csv.Error, ValueError) as exc:
        logger.warning("IMDb: no s'ha pogut llegir el fitxer de notes (%s)", exc)
        return {}
    return scores


def _load_providers(path: Path, ids: set[str]) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    conflicts: set[tuple[str, str]] = set()
    if not ids or not path.is_file():
        return result
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = csv.DictReader(handle)
            if not {"imdb_id", "source", "rating", "scale"} <= set(rows.fieldnames or ()):
                raise ValueError("calen les columnes imdb_id,source,rating,scale")
            for row in rows:
                film_id = (row["imdb_id"] or "").strip()
                source = (row["source"] or "").strip().casefold()
                if film_id not in ids or source not in _SCALES:
                    continue
                try:
                    scale = float(row["scale"])
                except (ValueError, TypeError):
                    continue
                if scale not in _SCALES[source]:
                    continue
                score = _normalized(row["rating"], scale)
                if score is None:
                    continue
                values = result.setdefault(film_id, {})
                if source in values and values[source] != score:
                    conflicts.add((film_id, source))
                values[source] = score
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        logger.warning("Notes importades: no s'ha pogut llegir el CSV (%s)", exc)
        return {}
    for film_id, source in conflicts:
        result[film_id].pop(source, None)
    if conflicts:
        logger.warning("Notes importades: %d combinacions pel·lícula/font amb valors en conflicte", len(conflicts))
    return result


def enrich_films_with_external_ratings(
    films: Iterable[Film],
    *,
    data_dir: Path,
    imdb_ratings_path: Path | None = None,
    provider_ratings_path: Path | None = None,
) -> dict[str, int]:
    """Apply a simple mean of available requested sources on a common 0–10 scale.

    Keep the prior (explicitly labeled) TMDb score when none is available.
    The official IMDb data takes precedence over an IMDb import. Reporting
    counts cover distinct IDs, not repeated cinema entries for the same film.
    """
    pairs = [(film, film_id) for film in films if (film_id := imdb_id_for_film(film))]
    ids = {film_id for _, film_id in pairs}
    imdb = _load_imdb(imdb_ratings_path or data_dir / "title.ratings.tsv.gz", ids)
    imported = _load_providers(provider_ratings_path or data_dir / "provider_ratings.csv", ids)
    contributors: dict[str, set[str]] = {name: set() for name in _NAMES}
    for film, film_id in pairs:
        film.imdb_id = film_id
        scores = dict(imported.get(film_id, {}))
        if film_id in imdb:
            scores["imdb"] = imdb[film_id]
        if not scores:
            continue
        breakdown = []
        for source, label in _NAMES.items():
            if source not in scores:
                continue
            contributors[source].add(film_id)
            if source == "imdb":
                label = f'<a href="https://www.imdb.com/title/{film_id}/">IMDb</a>'
            breakdown.append(f"{label} {scores[source]:.1f}")
        if "imdb" not in scores:
            breakdown.append(f'<a href="https://www.imdb.com/title/{film_id}/">fitxa IMDb</a>')
        combined = mean(scores.values())
        film._external_rating_summary = RatingSummary(combined, scores, film_id)
        film.rating = f"★ {combined:.1f} ({len(scores)}/3) · " + " · ".join(breakdown)
    result = {source: len(found) for source, found in contributors.items()}
    logger.info("Cobertura de notes per font (títols únics): %s", result)
    return result
