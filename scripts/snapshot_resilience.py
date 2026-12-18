"""Preserve recent future first-party sessions when a venue feed fails."""
from __future__ import annotations

import argparse
import base64
import collections
import gzip
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit


OFFICIAL = {
    "Verdi": {"barcelona.cines-verdi.com", "cines-verdi.com", "www.cines-verdi.com", "cinesverdi.com", "www.cinesverdi.com", "verdibcn.admit-one.eu"},
    "Mooby Balmes": {"www.moobycinemas.com", "moobycinemas.com", "moobycinemas-balmes.admit-one.eu"},
    "Cinemes Girona": {"cinemesgirona.cat", "www.cinemesgirona.cat", "girona.admit-one.eu"},
    "Filmoteca": {"filmoteca.cat", "www.filmoteca.cat"},
    "Zumzeig": {"zumzeigcine.coop", "www.zumzeigcine.coop"},
    "Espai Texas": {"espaitexas.cat"},
    "Phenomena": {"phenomena-experience.com", "www.phenomena-experience.com"},
}
MAX_AGE = timedelta(hours=36)
AGGREGATOR = {"re:cine", "carteleracines", "carteleracines.es"}


def as_datetime(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("timezone required")
    return dt


def official(session):
    parsed = urlsplit(session.get("url") or "")
    source = (session.get("source") or "").casefold()
    return (
        parsed.scheme == "https"
        and parsed.hostname in OFFICIAL.get(session.get("cinema"), set())
        and not (parsed.username or parsed.password)
        and source
        and not any(marker in source for marker in AGGREGATOR)
    )


def restore(current, previous):
    now = as_datetime(current["as_of"])
    end = as_datetime(current["before"])
    prior_time = as_datetime(previous["as_of"])
    if not timedelta() <= now - prior_time <= MAX_AGE:
        return current
    missing = set(current["unavailable"]) | {
        c for c, count in current["cinemas"].items() if count == 0
    }
    carried = collections.Counter()
    existing_by_id = {f.get("links", {}).get("imdb", {}).get("url"): f for f in current["films"]
                      if f.get("links", {}).get("imdb", {}).get("exact")}
    for film in previous["films"]:
        retained = []
        for s in film["sessions"]:
            at = as_datetime(s["at"])
            if s["cinema"] not in missing or not now <= at < end or not official(s):
                continue
            checked = s.get("last_verified_at", previous["as_of"])
            if not timedelta() <= now - as_datetime(checked) <= MAX_AGE:
                continue
            retained.append({**s, "stale": True, "last_verified_at": checked})
            carried[s["cinema"]] += 1
        if retained:
            identity = film.get("links", {}).get("imdb", {})
            same = existing_by_id.get(identity.get("url")) if identity.get("exact") else None
            if same:
                same["sessions"].extend(retained)
            else:
                current["films"].append({**film, "sessions": retained})
    for cinema, count in carried.items():
        current["cinemas"][cinema] = count
        current["unavailable"][cinema] = "horaris sense verificar ara; passis de l’última consulta oficial"
    return current


def summarize(guide):
    future = collections.Counter()
    now = as_datetime(guide["as_of"])
    for film in guide["films"]:
        for s in film["sessions"]:
            at = as_datetime(s["at"]).astimezone(now.tzinfo)
            if at >= now and not s.get("stale"):
                future[s["cinema"], at.date().isoformat()] += 1
    if not future:
        raise ValueError("cap sessió futura nova")
    guide["future_coverage"] = {
        c: {day: number for (venue, day), number in sorted(future.items()) if venue == c}
        for c in guide["cinemas"]
    }
    for cinema, days in guide["future_coverage"].items():
        if not days:
            guide["unavailable"].setdefault(cinema, "horaris futurs sense verificar")
    return guide


def read_previous(path):
    if not path or not path.is_file():
        return None
    header, _, body = path.read_text().partition("\n")
    if header != "BUTACA_PRIVATE_GUIDE_V1" or not re.fullmatch(r"[A-Za-z0-9+/=\s]+", body):
        return None
    decoded = gzip.decompress(base64.b64decode(body))
    if len(decoded) > 5 * 1024 * 1024:
        raise ValueError("previous snapshot too large")
    previous = json.loads(decoded)
    if not isinstance(previous.get("films"), list):
        return None
    return previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guide", type=Path, required=True)
    parser.add_argument("--previous-release", type=Path)
    args = parser.parse_args()
    current = json.loads(args.guide.read_text())
    current["cinemas"].setdefault("Espai Texas", 0)
    current = summarize(current)
    try:
        previous = read_previous(args.previous_release)
        if previous:
            # Treat snapshot-level errors as degraded fallback, not as a reason to block fresh data.
            working = json.loads(json.dumps(current))
            current = restore(working, previous)
    except (OSError, EOFError, KeyError, TypeError, ValueError):
        print("::warning::No s’ha pogut llegir la guia privada anterior")
    args.guide.write_text(json.dumps(current, ensure_ascii=False, separators=(",", ":")) + "\n")
    print("Horaris futurs nous per cinema i data:", current["future_coverage"])
    for cinema in current["unavailable"]:
        print(f"::warning::Cobertura incompleta: {cinema}")


if __name__ == "__main__":
    main()
