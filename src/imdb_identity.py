"""Conservative title identity resolution using official personal IMDb datasets."""
from __future__ import annotations

import gzip
import logging
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterator, Set
from pathlib import Path

from models import Film, positive_minutes

logger = logging.getLogger(__name__)
_ID = re.compile(r"tt[0-9]{7,12}\Z")
_RELEASE = re.compile(r"\s*\(((?:18|19|20)[0-9]{2})\)\s*$")
_FORMAT = re.compile(r"\s*(?:\((?:VOSE|VOSC|VOCAT|ATMOS|VO|VF|4K|35 MM)\)|\b(?:VOSE|VOSC|VOCAT|ATMOS))\s*$",re.I)
_PROJECTION = re.compile(r"\s*\(\s*pro(?:y|j)ecci[oó].*$",re.I)
_DIRECTOR_YEAR = re.compile(r"[,·]\s*((?:18|19|20)[0-9]{2})(?=\s*(?:$|[,·]|[.)]))")
_PHENOMENA_PREFIX = re.compile(
    r"^\s*(?:phantasma(?:\s+20[0-9]{2})?|homenaje a [^:]{1,70}|preestreno)\s*:\s*", re.I
)
_PHENOMENA_QA = re.compile(r"\s*\+\s*q\s*&\s*a\b.*$", re.I)
_FILMOTECA_PROGRAM = re.compile(
    r"\b(?:sessi[oó] de curtmetratges|programa (?:expandit|doble|de curts)|"
    r"espectacle de transformisme|selecci[oó] de curtmetratges)\b", re.I
)
_FILMOTECA_SCREENING_PREFIX = re.compile(
    r"^\s*(?:preestrena|sessi[oó] especial|projecci[oó] especial|"
    r"projecci[oó] amb presentaci[oó])\s*:\s*", re.I
)
_FILMOTECA_ALTERNATE = re.compile(r"\s+/\s+")
_FILMOTECA_GUEST_SUFFIX = re.compile(
    r"\s*\((?:amb (?:presentaci[oó]|col[·.]loqui)|presentaci[oó] de la sessi[oó]|"
    r"c[oò]pia restaurada|versi[oó] restaurada)(?:\s+[^()]*)?\)\s*$", re.I
)
_FAST_ALIASES = frozenset({"ES","XWW","\\N"})


def title_key(title: str) -> str:
    """Compare exact words, ignoring typographic case, accents, and punctuation."""
    folded = unicodedata.normalize("NFKD",title.casefold())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+|_"," ",folded).split())


def source_original_titles(film: Film) -> tuple[str, ...]:
    # These scrapers put the published original or alternate title in labels.
    return tuple(film.labels) if film.cinema in {"Phenomena", "Verdi", "Mooby Balmes", "Zumzeig"} else ()


def film_identity_hint(film: Film) -> tuple[tuple[str, ...], int | None]:
    raw = _PROJECTION.sub("",film.title).strip()
    if film.cinema == "Phenomena":
        # These labels are programmed seasons, screenings or Q&As, not release titles.
        raw = _PHENOMENA_QA.sub("", _PHENOMENA_PREFIX.sub("", raw)).strip()
    if film.cinema == "Filmoteca":
        if "|" in raw or _FILMOTECA_PROGRAM.search(raw):
            film._imdb_identity_ambiguous = True
            return (), None
        raw = _FILMOTECA_SCREENING_PREFIX.sub("",raw).strip()
        raw = _FILMOTECA_GUEST_SUFFIX.sub("",raw).strip()
    while (clean := _FORMAT.sub("",raw)) != raw:
        raw = clean.strip()
    year = getattr(film,"release_year",None)
    year = year if isinstance(year,int) and 1870 <= year <= 2099 else None
    if match := _RELEASE.search(raw):
        explicit = int(match.group(1))
        if year is not None and explicit != year:
            return (), None
        year, raw = explicit, raw[:match.start()].strip()
        raw = _FORMAT.sub("",raw).strip()
    if film.cinema == "Filmoteca":
        raw = _FILMOTECA_GUEST_SUFFIX.sub("",raw).strip()
    alternatives = [raw, *source_original_titles(film)]
    # Filmoteca appends either the original title or its programme's
    # production credits in parentheses. Credits and programme qualifiers
    # are not alternative titles.
    if film.cinema == "Filmoteca":
        years = {int(m) for label in film.labels for m in _DIRECTOR_YEAR.findall(label)}
        if year is not None:
            years.add(year)
        if len(years) > 1:
            film._imdb_identity_ambiguous = True
            return (), None
        if years:
            year = years.pop()
        if match := re.fullmatch(r"(.+?)\s+\(([^()]*)\)",raw):
            main, subtitle = match.groups()
            credits = _DIRECTOR_YEAR.search(subtitle) and (
                subtitle in film.labels or year is not None and _DIRECTOR_YEAR.search(subtitle)[1] == str(year)
            )
            alternatives = [main] if credits else [main, subtitle]
        # Slash-separated alternates are a Filmoteca convention. Require a
        # source year and preserve the full title as additional exact evidence.
        if year is not None:
            alternatives = [
                candidate
                for title in alternatives
                for candidate in (title, *_FILMOTECA_ALTERNATE.split(title))
            ]
    keys = tuple(dict.fromkeys(key for title in alternatives if (key := title_key(title)) and (year or len(key) >= 4)))
    return keys,year


def _rows(path: Path, fields: tuple[str, ...], *, optional: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
    opener = gzip.open if path.suffix==".gz" else open
    with opener(path,"rt",encoding="utf-8-sig",newline="") as stream:
        header = stream.readline().rstrip("\r\n").split("\t")
        indices = tuple(header.index(field) for field in fields)
        max_index = max(indices)
        optional_indices = tuple(header.index(field) if field in header else -1 for field in optional)
        for line in stream:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts)>max_index:
                required = tuple(parts[index] for index in indices)
                if optional_indices:
                    required += tuple(parts[index] if 0 <= index < len(parts) else "" for index in optional_indices)
                yield required


def load_imdb_runtimes(basics: Path, ids: Set[str]) -> dict[str, int]:
    if not ids or not basics.is_file():
        return {}
    pending = set(ids)
    runtimes = {}
    try:
        for ident, runtime in _rows(basics, ("tconst",), optional=("runtimeMinutes",)):
            if ident in pending:
                pending.remove(ident)
                if minutes := positive_minutes(runtime):
                    runtimes[ident] = minutes
                if not pending:
                    break
    except (OSError, EOFError, ValueError, UnicodeError) as exc:
        logger.warning("IMDb: no s'han pogut llegir les durades del catàleg (%s)", type(exc).__name__)
        return {}
    return runtimes


def match_imdb_ids(
    films: list[Film], basics: Path, akas: Path, *,
    known_ids: Set[str] = frozenset(), runtimes: dict[str, int] | None = None,
) -> dict[int,str]:
    """Match only a unique movie/short across primary titles and eligible aliases.

    Index all plausible identities, even unrated ones, before looking up scores.
    Otherwise a rated namesake could silently absorb an unrated cinema release.
    Dict keys are Python object identities, not title strings or list order.
    """
    confirmed_listings = defaultdict(list)
    unresolved = []
    for film in films:
        if film.imdb_id and film.imdb_id in known_ids:
            confirmed_listings[film.imdb_id].append(film)
        else:
            unresolved.append(film)
    hints = {id(film):film_identity_hint(film) for film in unresolved}
    requested = {key for keys,_ in hints.values() for key in keys}
    original_keys = {
        id(film): {title_key(title) for title in source_original_titles(film)} for film in unresolved
    }
    requested_originals = set().union(*original_keys.values()) & requested
    if not requested or not basics.is_file() or not akas.is_file():
        if runtimes is not None:
            runtimes.update(load_imdb_runtimes(basics, known_ids))
        return {}
    # Cheap length gate before Unicode normalization. NFKD can expand a few
    # characters, so only gate implausibly short values or extremely long ones.
    max_title = max(map(len,requested))*4+16
    aliases: dict[str,set[str]] = defaultdict(set)
    candidates: dict[str,dict[str,int|None]] = defaultdict(dict)
    found_runtimes = {}
    candidate_runtimes = {}
    try:
        fields = ("titleId", "title", "region", "language", "isOriginalTitle")
        for ident, title, region, language, is_original, attributes in _rows(akas, fields, optional=("attributes",)):
            eligible = region in _FAST_ALIASES and (region != "\\N" or language in {"ca", "es"} or is_original == "1")
            # IMDb can publish a romanization only in another market's alias.
            if not eligible and (not requested_originals or "transliterated title" not in attributes):
                continue
            titles = requested if eligible else requested_originals
            if len(title) <= max_title and (key := title_key(title)) in titles and _ID.fullmatch(ident):
                aliases[ident].add(key)
        fields = ("tconst","titleType","primaryTitle","originalTitle","isAdult","startYear")
        for ident,kind,primary,original,adult,year,runtime in _rows(basics, fields, optional=("runtimeMinutes",)):
            if runtimes is not None and ident in known_ids and (minutes := positive_minutes(runtime)):
                found_runtimes[ident] = minutes
            if kind not in {"movie","short","tvMovie"} or adult!="0" or not _ID.fullmatch(ident):
                continue
            keys = aliases.get(ident,set()).copy()
            for title in {primary,original}:
                if len(title) <= max_title and (key := title_key(title)) in requested:
                    keys.add(key)
            if keys:
                if minutes := positive_minutes(runtime):
                    candidate_runtimes[ident] = minutes
                if runtimes is not None and (minutes := positive_minutes(runtime)):
                    found_runtimes[ident] = minutes
                release = int(year) if re.fullmatch(r"[0-9]{4}",year) else None
                for key in keys:
                    candidates[key][ident]=release
    except (OSError, EOFError, ValueError, UnicodeError) as exc:
        logger.warning("IMDb: no s'han pogut resoldre els títols del catàleg (%s)", exc)
        if runtimes is not None:
            runtimes.update(load_imdb_runtimes(basics, known_ids))
        return {}
    result = {}
    ambiguous = []
    conflicting_titles = {}
    for film in unresolved:
        film_id = id(film)
        keys, year = hints[film_id]
        matches = {
            key: {ident for ident, release in candidates[key].items() if year is None or release == year}
            for key in keys
        }
        hits = [values for values in matches.values() if values]
        if not hits:
            continue
        unique = set.intersection(*hits)
        source_keys = original_keys[film_id]
        if source_keys & matches.keys():
            originals = [values for key, values in matches.items() if key in source_keys and values]
            local = [values for key, values in matches.items() if key not in source_keys and values]
            if not originals:
                # Another service may know the original title. Avoid assigning
                # a localized namesake while that title is still unverified.
                continue
            if not unique:
                narrowed = set.intersection(*originals)
                if len(narrowed) == 1:
                    if all(len(values) > 1 for values in local):
                        unique = narrowed
                    else:
                        conflicting_titles[film_id] = next(iter(narrowed))
        minutes = positive_minutes(film.runtime_minutes)
        if len(unique) > 1 and minutes and year and getattr(film, "release_year", None) == year:
            # The detail page provides both the production year and duration.
            # Keep unknown runtimes as plausible and allow a few minutes for cuts.
            near = {
                ident for ident in unique
                if ident not in candidate_runtimes or abs(candidate_runtimes[ident] - minutes) <= 5
            }
            if len(near) == 1 and near <= candidate_runtimes.keys():
                unique = near
        if len(unique) > 1 and year is None:
            # Local release year alone is not production identity. Require a
            # second exact source attribute (published runtime), and a named
            # director in the source, before narrowing same-title candidates.
            local_year = getattr(film, "_source_release_year", None)
            directors = getattr(film, "_source_directors", ())
            if isinstance(local_year, int) and minutes and directors:
                releases = {ident: release for key in keys for ident, release in candidates[key].items()}
                matches = {ident for ident in unique
                           if releases.get(ident) == local_year and candidate_runtimes.get(ident) == minutes}
                if len(matches) == 1:
                    unique = matches
        if len(unique) == 1:
            identity = next(iter(unique))
            result[film_id] = identity
            confirmed_listings[identity].append(film)
        else:
            ambiguous.append((film, unique, keys, year))
    for film, identities, keys, year in ambiguous:
        # A second cinema can explicitly publish the same pair of titles when
        # the localized name also happens to be the IMDb title of a namesake.
        original_match = conflicting_titles.get(id(film))
        if original_match and any(
            peer.cinema != film.cinema and set(keys) <= set(film_identity_hint(peer)[0])
            for peer in confirmed_listings[original_match]
        ):
            result[id(film)] = original_match
            continue
        # A second cinema can confirm an exact catalog alias. Require the
        # unresolved listing's year and runtime to rule out the other works.
        local_year = getattr(film, "_source_release_year", None)
        minutes = positive_minutes(film.runtime_minutes)
        if len(identities) > 1 and minutes and (year or isinstance(local_year, int)):
            plausible = {}
            for identity in identities:
                release = next(candidates[key][identity] for key in keys if identity in candidates[key])
                runtime = candidate_runtimes.get(identity)
                if (release is None or abs(release - (year or local_year)) <= (0 if year else 1)) and (
                    runtime is None or abs(runtime - minutes) <= 10
                ):
                    plausible[identity] = release
            if len(plausible) == 1:
                identity, release = next(iter(plausible.items()))
                if release and candidate_runtimes.get(identity) and any(
                    peer.cinema != film.cinema for peer in confirmed_listings[identity]
                ):
                    result[id(film)] = identity
                    continue
        film._imdb_identity_ambiguous = True
    if runtimes is not None:
        for ident in known_ids | set(result.values()):
            if ident in found_runtimes:
                runtimes[ident] = found_runtimes[ident]
    return result
