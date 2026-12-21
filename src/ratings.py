"""Combine authorized ratings feeds by verified IMDb ID, never by title alone."""
from __future__ import annotations

import csv
import gzip
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from imdb_identity import load_imdb_runtimes, match_imdb_ids
from models import Film

logger = logging.getLogger(__name__)
_ID = re.compile(r"tt[0-9]{7,12}\Z")
_IMDB_LINK = re.compile(r'\bhref=["\']https://www\.imdb\.com/title/(tt[0-9]{7,12})/(?=["\'])')
SCORE_WEIGHTS = {"imdb": 0.7, "tmdb": 0.3}
_NAMES = {"imdb": "IMDb", "tmdb": "TMDb"}

_PROGRAMME = re.compile(
    r"\s\|\s|\s\+\s(?!q\s*&\s*a\b)|(?:^|[(]\s*|:\s*|\s[-–—]\s+)program(?:a|me)?\b|"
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


def score_summary(scores: dict[str, float], identity: str | None) -> RatingSummary | None:
    values = {source: val for source in SCORE_WEIGHTS if (val := _normalized(scores.get(source), 10)) is not None}
    if not values:
        return None
    if len(values) == 1:
        return RatingSummary(next(iter(values.values())), values, identity)
    if not identity or not _ID.fullmatch(identity):
        return None
    score = round(sum(value * SCORE_WEIGHTS[source] for source, value in values.items()), 4)
    return RatingSummary(score, values, identity)


def rating_summary(film: Film) -> RatingSummary | None:
    """Read trusted structured score data, including current serialized snapshots."""
    if is_composite_programme(film.title):
        return None
    stored = getattr(film, "_external_rating_summary", None)
    if isinstance(stored, RatingSummary):
        return stored
    identity = imdb_id(film)
    raw = film.rating or ""
    if re.match(r"^★\s*[\d.]+\s+\([12]/2\)", raw):
        plain = re.sub(r"<[^>]*>", "", raw)
        scores = {
            source: val
            for source, label in _NAMES.items()
            if (item := re.search(rf" · {label} ([0-9]+(?:\.[0-9]+)?)(?: · |$)", plain))
            and (val := _normalized(item[1], 10)) is not None
        }
        if "imdb" in scores and not identity:
            return None
        return score_summary(scores, identity)
    # Earlier snapshot formats stored explicitly labeled TMDb only. Do not
    # parse the retired equal-weight aggregates from other rating providers.
    match = re.match(r"^★\s*([0-9]+(?:\.[0-9]+)?)\s+TMDb(?:\s|$)", raw)
    return score_summary({"tmdb":match[1]}, identity) if match else None


def set_tmdb_score(film: Film, score: float, external_imdb_id: str | None) -> None:
    """Record the exact identity returned by TMDb alongside its unrounded score."""
    value = _normalized(score, 10)
    if value is not None:
        film._verified_tmdb_score = (value, external_imdb_id)


def imdb_id(film: Film) -> str | None:
    if is_composite_programme(film.title):
        return None
    candidate = film.imdb_id
    if isinstance(candidate, str) and _ID.fullmatch(candidate):
        return candidate
    match = _IMDB_LINK.search(film.rating or "")
    return match[1] if match else None


def _normalized(raw: str | float | None, scale: float) -> float | None:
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


def identify_films_with_imdb(
    films: Iterable[Film],
    *,
    data_dir: Path,
    imdb_basics_path: Path | None = None,
    imdb_akas_path: Path | None = None,
) -> set[str]:
    films = list(films)
    unresolved = []
    known_ids = set()
    for film in films:
        if is_composite_programme(film.title):
            continue
        if identity := imdb_id(film):
            film.imdb_id = identity
            known_ids.add(identity)
        else:
            unresolved.append(film)
    runtimes = {}
    external_ids = match_imdb_ids(
        unresolved,
        imdb_basics_path or data_dir / "title.basics.tsv.gz",
        imdb_akas_path or data_dir / "title.akas.tsv.gz",
        known_ids=known_ids, runtimes=runtimes,
    )
    for film in unresolved:
        if id(film) in external_ids:
            film.imdb_id = external_ids[id(film)]
    for film in films:
        film.set_runtime(runtimes.get(imdb_id(film)), source="imdb")
    return known_ids | set(external_ids.values())


def enrich_imdb_runtimes(films: Iterable[Film], data_dir: Path, already_checked: set[str]) -> None:
    # TMDb may establish an IMDb ID after the title.basics identity pass.
    late = [(film, identity) for film in films if (identity := imdb_id(film)) and identity not in already_checked]
    runtimes = load_imdb_runtimes(data_dir / "title.basics.tsv.gz", {identity for _, identity in late})
    for film, identity in late:
        film.set_runtime(runtimes.get(identity), source="imdb")


def enrich_films_with_external_ratings(
    films: Iterable[Film],
    *,
    data_dir: Path,
    imdb_ratings_path: Path | None = None,
    imdb_basics_path: Path | None = None,
    imdb_akas_path: Path | None = None,
    resolve_ids: bool = True,
) -> dict[str, int]:
    """Apply 70% IMDb / 30% TMDb only when verified identities agree.

    Never penalize missing sources. Scores from other providers are excluded.
    """
    films = list(films)
    if resolve_ids:
        identify_films_with_imdb(
            films, data_dir=data_dir, imdb_basics_path=imdb_basics_path, imdb_akas_path=imdb_akas_path,
        )
    pairs = [(film, imdb_id(film)) for film in films if not is_composite_programme(film.title)]
    imdb = _load_imdb(imdb_ratings_path or data_dir / "title.ratings.tsv.gz", {identity for _,identity in pairs if identity})
    contributors: dict[str, set] = {name: set() for name in _NAMES}
    for film, identity in pairs:
        scores = {}
        if identity in imdb:
            scores["imdb"] = imdb[identity]
        if (tmdb := getattr(film, "_verified_tmdb_score", None)) and (
            not identity or tmdb[1] == identity
        ):
            scores["tmdb"] = tmdb[0]
        if not scores:
            previous = rating_summary(film)
            # Old scores can still be displayed on snapshots by rating_summary;
            # never merge them with freshly sourced scores lacking shared proof.
            if previous:
                for source in previous.scores:
                    contributors[source].add(identity or id(film))
            continue
        summary = score_summary(scores, identity)
        if summary is None:
            continue
        breakdown = []
        for source, value in summary.scores.items():
            label = _NAMES[source]
            if source == "imdb":
                label = f'<a href="https://www.imdb.com/title/{identity}/">IMDb</a>'
            breakdown.append(f"{label} {value}")
            contributors[source].add(identity or id(film))
        if identity and "imdb" not in scores:
            breakdown.append(f'<a href="https://www.imdb.com/title/{identity}/">fitxa IMDb</a>')
        film._external_rating_summary = summary
        film.rating = f"★ {summary.score:.1f} ({len(scores)}/2) · " + " · ".join(breakdown)
    result = {source: len(found) for source,found in contributors.items()}
    logger.info("Cobertura de notes per font (títols únics): %s", result)
    return result
