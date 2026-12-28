"""Preserve recent future first-party sessions when a venue feed fails."""
from __future__ import annotations

import argparse
import base64
import collections
import gzip
import io
import json
import os
import re
import subprocess
import sys
import zlib
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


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
MAX_GUIDE_BYTES = 5 * 1024 * 1024
MAX_RELEASE_PAYLOAD = 60_000
RELEASE_HEADER = b"BUTACA_PRIVATE_GUIDE_V1"
AGGREGATOR = {"re:cine", "carteleracines", "carteleracines.es"}
MADRID = ZoneInfo("Europe/Madrid")
PRIORITY = ("Verdi", "Mooby Balmes")
FAILED = {"failed", "unavailable", "unverified"}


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
    daily = current.get("coverage_by_day")
    if daily is None:
        daily = coverage_by_day(current)[0]
    prior_coverage = previous.get("coverage") or {}
    carried = collections.Counter()
    replaced = collections.Counter()
    existing_by_id = {f.get("links", {}).get("imdb", {}).get("url"): f for f in current["films"]
                      if f.get("links", {}).get("imdb", {}).get("exact")}
    for film in previous["films"]:
        retained = []
        for s in film["sessions"]:
            at = as_datetime(s["at"])
            cinema = s["cinema"]
            day = at.astimezone(MADRID).date().isoformat()
            if daily.get(cinema, {}).get(day) != "failed" or not now <= at < end or not official(s):
                continue
            if s.get("stale") and not s.get("last_verified_at"):
                continue
            checked = (s.get("last_verified_at")
                       or (prior_coverage.get(cinema) or {}).get("verified_at")
                       or previous["as_of"])
            if not timedelta() <= now - as_datetime(checked) <= MAX_AGE:
                continue
            retained.append({**s, "stale": True, "last_verified_at": checked})
            carried[s["cinema"]] += 1
        if retained:
            identity = film.get("links", {}).get("imdb", {})
            same = existing_by_id.get(identity.get("url")) if identity.get("exact") else None
            if same:
                # The provisional fallback can lack ticket/room detail. Prefer
                # a recently verified first-party row when the same exact film
                # and time agree, without duplicating it or suppressing rooms.
                for s in retained:
                    if s["cinema"] != "Mooby Balmes":
                        continue
                    compatible = [r for r in same["sessions"] if
                                  r["cinema"] == s["cinema"] and
                                  as_datetime(r["at"]) == as_datetime(s["at"]) and
                                  not official(r) and
                                  (not r.get("room") or r.get("room") == s.get("room")) and
                                  (not r.get("language") or not s.get("language") or
                                   re.sub(r"\W", "", r["language"]).casefold() ==
                                   re.sub(r"\W", "", s["language"]).casefold())]
                    if len(compatible) == 1:
                        same["sessions"].remove(compatible[0])
                        replaced[s["cinema"]] += 1
                same["sessions"].extend(retained)
            else:
                current["films"].append({**film, "sessions": retained})
    for cinema, count in carried.items():
        current["cinemas"][cinema] += count - replaced[cinema]
        current["unavailable"][cinema] = "horaris sense verificar ara; passis de l’última consulta oficial"
    return current


def coverage_by_day(guide):
    future = collections.Counter()
    observed = collections.defaultdict(set)
    first_party_days = collections.defaultdict(set)
    now = as_datetime(guide["as_of"])
    end = as_datetime(guide["before"])
    for film in guide["films"]:
        for s in film["sessions"]:
            at = as_datetime(s["at"])
            if at >= end or s.get("stale"):
                continue
            day = at.astimezone(MADRID).date()
            observed[s["cinema"]].add(day)
            if official(s):
                first_party_days[s["cinema"]].add(day)
            if at >= now:
                future[s["cinema"], day.isoformat()] += 1

    today = now.astimezone(MADRID).date()
    days = [today + timedelta(days=offset)
            for offset in range((end.astimezone(MADRID).date() - today).days)]
    daily = {}
    coverage = guide.get("coverage") or {}
    for cinema, count in guide["cinemas"].items():
        details = coverage.get(cinema) or {}
        status = details.get("status")
        last_day = details.get("last_published_day")
        last_day = date.fromisoformat(last_day) if last_day else None
        failed = (status in FAILED or status == "partial"
                  or not status and (cinema in guide["unavailable"] or count == 0))
        statuses = {}
        for day in days:
            if day in observed[cinema]:
                # Balmes fallback data remains visible, but if the official
                # source failed this is not a verified day.
                state = ("failed" if cinema == "Mooby Balmes" and status == "partial"
                         and day not in first_party_days[cinema] else "verified")
            elif status in FAILED:
                state = "failed"
            elif (last_day is not None and day > last_day) or status == "unpublished":
                state = "unpublished"
            elif failed:
                state = "failed"
            elif last_day is not None:
                state = "verified"
            else:
                state = "unknown"
            statuses[day.isoformat()] = state
        daily[cinema] = statuses
    return daily, future


def summarize(guide):
    daily, future = coverage_by_day(guide)
    if not future:
        raise ValueError("cap sessió futura nova")
    guide["coverage_by_day"] = daily
    guide["future_coverage"] = {
        c: {day: number for (venue, day), number in sorted(future.items()) if venue == c}
        for c in guide["cinemas"]
    }
    for cinema, days in guide["future_coverage"].items():
        if "failed" in daily[cinema].values():
            guide["unavailable"].setdefault(cinema, "consulta de la cartellera incompleta")
        elif not days and not all(state in {"verified", "unpublished"} for state in daily[cinema].values()):
            guide["unavailable"].setdefault(cinema, "horaris futurs sense verificar")
    return guide


def read_previous(path):
    if not path or not path.is_file():
        return None
    try:
        with path.open("rb") as stream:
            release = stream.read(MAX_RELEASE_PAYLOAD + len(RELEASE_HEADER) + 3)
        header, _, body = release.partition(b"\n")
        payload = body.strip()
        if header != RELEASE_HEADER or len(payload) >= MAX_RELEASE_PAYLOAD:
            return None
        zipped = io.BytesIO(base64.b64decode(payload, validate=True))
        with gzip.GzipFile(fileobj=zipped) as stream:
            decoded = stream.read(MAX_GUIDE_BYTES + 1)
        if len(decoded) > MAX_GUIDE_BYTES:
            return None
        previous = json.loads(decoded)
    except (OSError, EOFError, ValueError, zlib.error):
        return None
    if not isinstance(previous, dict) or not isinstance(previous.get("films"), list):
        return None
    return previous


def guide_window(guide):
    if not isinstance(guide["films"], list) or not all(
        isinstance(guide[key], dict) for key in ("cinemas", "unavailable")
    ):
        raise ValueError("unexpected guide schema")
    stamp, start, end = (as_datetime(guide[key]).astimezone(MADRID)
                         for key in ("as_of", "start", "before"))
    if (start.date() != stamp.date() or end.date() - start.date() != timedelta(days=7)
            or start.time() != time() or end.time() != time()):
        raise ValueError("unexpected guide window")
    return stamp, end


def slot_status(guide, now):
    now = now.astimezone(MADRID)
    morning, afternoon = time(8, 15), time(15, 35)
    clock = now.time()
    if clock < morning:
        return "fora de franja", "fora de franja", False
    slot_time = afternoon if clock >= afternoon else morning
    slot = datetime.combine(now.date(), slot_time, tzinfo=MADRID)
    label = slot.isoformat(timespec="minutes")
    if guide is None:
        return label, "cap publicació llegible", True
    try:
        stamp, end = guide_window(guide)
        if not slot <= stamp <= now:
            return label, "cap publicació de la franja", True
        priority = set(PRIORITY)
        coverage = guide.get("coverage") or {}
        daily = guide.get("coverage_by_day") or {}
        for cinema in PRIORITY:
            details = coverage.get(cinema) or {}
            verified_at = details.get("verified_at")
            if (not guide["cinemas"].get(cinema) or cinema in guide["unavailable"]
                    or "failed" in daily.get(cinema, {}).values()
                    or details.get("status") in FAILED | {"partial", "unpublished"}
                    or (verified_at and not slot <= as_datetime(verified_at) <= now)):
                return label, f"cobertura incompleta: {cinema}", True
        for film in guide["films"]:
            for session in film["sessions"]:
                if (session["cinema"] in priority and not session.get("stale")
                        and now <= as_datetime(session["at"]) < end):
                    priority.remove(session["cinema"])
        if priority:
            return label, f"sense sessions futures noves: {', '.join(sorted(priority))}", True
    except (AttributeError, KeyError, TypeError, ValueError):
        return label, "publicació incompatible", True
    return label, "publicació vigent amb cobertura prioritària", False


def report(message):
    print(message)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as file:
            print(f"- {message}", file=file)


def generator_diagnostics(path):
    """Reduce known logger records to fixed labels and counts."""
    warnings = collections.Counter()
    cinema_failures = set()
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if line.startswith("WARNING cinema_alert: "):
                for cinema in OFFICIAL:
                    if line.startswith(f"WARNING cinema_alert: {cinema}: "):
                        cinema_failures.add(cinema)
            elif line.startswith(("WARNING scrapers.", "ERROR scrapers.")):
                warnings["fonts de cartellera"] += 1
            elif line.startswith(("WARNING imdb_identity:", "WARNING ratings:")):
                warnings["dades d’IMDb i notes"] += 1
            elif line.startswith("WARNING tmdb_ratings:"):
                warnings["consulta de metadades TMDb"] += 1
    for cinema in sorted(cinema_failures):
        report(f"Consulta de cartellera fallida: {cinema}.")
    for stage, count in sorted(warnings.items()):
        report(f"Incidències de {stage}: {count}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--guide", type=Path)
    mode.add_argument("--slot", action="store_true")
    mode.add_argument("--check-generator", type=Path)
    mode.add_argument("--check-guide", type=Path)
    mode.add_argument("--generator-log", type=Path)
    parser.add_argument("--previous-release", type=Path)
    args = parser.parse_args()
    if args.slot:
        label, status, needed = slot_status(read_previous(args.previous_release), datetime.now(MADRID))
        decision = "es prova el refresc" if needed else "es conserva la guia"
        report(f"Franja {label}: {status}. {decision.capitalize()}.")
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
            print(f"needed={str(needed).lower()}", file=out)
        return
    if args.check_generator:
        result = subprocess.run([sys.executable, str(args.check_generator), "--help"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        required = ("--ratings-data", "--output")
        if result.returncode or any(not re.search(rf"(?<![\w-]){option}(?![\w-])", result.stdout)
                                    for option in required):
            parser.exit(1, "::error::Generador incompatible: calen les opcions --ratings-data i --output.\n")
        report("Interfície del generador verificada.")
        return
    if args.check_guide:
        try:
            with args.check_guide.open("rb") as stream:
                raw = stream.read(MAX_GUIDE_BYTES + 1)
            if len(raw) > MAX_GUIDE_BYTES:
                raise ValueError("guide too large")
            guide = json.loads(raw)
            stamp, _ = guide_window(guide)
            if not -timedelta(minutes=5) <= datetime.now(timezone.utc) - stamp <= timedelta(hours=2):
                raise ValueError("guide is not recent")
            coverage_by_day(guide)
        except (AttributeError, OSError, KeyError, TypeError, ValueError):
            parser.exit(1, "::error::Sortida del generador incompatible: cal guide.json amb la cartellera recent de set dies.\n")
        report("Fitxer guide.json i finestra de set dies verificats.")
        return
    if args.generator_log:
        generator_diagnostics(args.generator_log)
        return
    current = json.loads(args.guide.read_text())
    current["cinemas"].setdefault("Espai Texas", 0)
    try:
        current = summarize(current)
    except ValueError:
        parser.exit(1, "::error::No hi ha cap sessió futura nova vàlida; es conserva la guia anterior.\n")
    try:
        previous = read_previous(args.previous_release)
        if previous:
            # Treat snapshot-level errors as degraded fallback, not as a reason to block fresh data.
            working = json.loads(json.dumps(current))
            current = restore(working, previous)
        elif args.previous_release and args.previous_release.is_file():
            report("Guia anterior malmesa o incompatible; es continua amb la cartellera nova.")
    except (AttributeError, KeyError, TypeError, ValueError):
        report("Guia anterior malmesa o incompatible; es continua amb la cartellera nova.")
    args.guide.write_text(json.dumps(current, ensure_ascii=False, separators=(",", ":")) + "\n")
    for cinema in sorted(OFFICIAL.keys() & current["cinemas"].keys()):
        fresh = current["future_coverage"][cinema]
        failed = sum(state == "failed" for state in current["coverage_by_day"][cinema].values())
        report(f"{cinema}: {sum(fresh.values())} sessions futures noves, {failed} dies amb errors de consulta.")


if __name__ == "__main__":
    main()
