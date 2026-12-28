from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from config import load_settings
from models import Film
from notifier import require_private_chat, send_telegram_messages
from ratings import enrich_films_with_external_ratings, enrich_imdb_runtimes, identify_films_with_imdb
from scrapers.cartelera_cines import CarteleraCinesScraper
from scrapers.filmoteca import FilmotecaScraper
from scrapers.girona import GironaScraper
from scrapers.merged import merge_venue_films
from scrapers.mooby_balmes import MoobyBalmesScraper
from scrapers.phenomena import PhenomenaScraper
from scrapers.verdi import VerdiScraper
from scrapers.zumzeig import ZumzeigScraper
from storage import load_snapshot
from tmdb_ratings import enrich_films_with_ratings
from weekly_digest import build_guide, session_time, telegram_guide, seven_days

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("cinema_alert")
TELEGRAM_SCHEDULES = {"0 8 * * 1": 0, "0 8 * * 4": 3}
DELIVERY_WINDOW = timedelta(hours=36)
UNVERIFIED = "no s’han pogut verificar horaris"


def scheduled_delivery_id(created_at: datetime, now: datetime, cron: str | None = None) -> str | None:
    """Resolve the original run to its Barcelona morning slot, including late arrivals."""
    weekdays = TELEGRAM_SCHEDULES.values() if cron is None else (TELEGRAM_SCHEDULES.get(cron),)
    local = created_at.astimezone(now.tzinfo)
    morning = local.replace(hour=8, minute=0, second=0, microsecond=0)
    for candidate in (morning, morning - timedelta(days=1), morning - timedelta(days=2)):
        if candidate.weekday() not in weekdays or candidate > local:
            continue
        age = now.astimezone(timezone.utc) - candidate.astimezone(timezone.utc)
        if timedelta(0) <= age <= DELIVERY_WINDOW:
            return f"{candidate:%Y-%m-%d}-0800"
    return None


def _fetch(scraper) -> tuple[str, list[Film], str]:
    name = scraper.cinema_name
    try:
        films = scraper.fetch()
    except Exception as exc:
        # Do not echo provider request URLs or tokens into the user-visible digest.
        logger.warning("%s: %s", name, type(exc).__name__)
        films = []
    return name, films, datetime.now(timezone.utc).isoformat()


def _coverage(films: list[Film], fetched_at: dict[str, str], now: datetime) -> dict:
    start, end = seven_days(now)
    last_days = {}
    for film in films:
        for show in film.shows:
            stamp = session_time(show.datetime, now)
            if stamp is not None and start <= stamp < end:
                day = stamp.date()
                last_days[film.cinema] = max(day, last_days.get(film.cinema, day))
    return {
        cinema: dict(fetched_at=stamp, verified_at=stamp if cinema in last_days else None,
                     last_published_day=last_days[cinema].isoformat() if cinema in last_days else None,
                     status="verified" if cinema in last_days else "unverified")
        for cinema, stamp in fetched_at.items()
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Properes sessions de cinema de Barcelona")
    parser.add_argument("--from-snapshot", type=Path, help="Previsualització local, sense xarxa ni enviaments")
    parser.add_argument("--at", help="Rellotge ISO 8601 per reproduir un snapshot")
    parser.add_argument("--ratings-data", type=Path, help="Carpeta privada dels datasets IMDb")
    parser.add_argument("--output", type=Path, default=Path("data/run"))
    parser.add_argument("--verify-telegram", action="store_true", help="Verifica el destí privat sense enviar cap missatge")
    parser.add_argument("--scheduled", action="store_true", help="Enviament només dilluns i dijous")
    parser.add_argument("--delivery-id", help="Identificador persistent d’un enviament")
    args = parser.parse_args()
    settings = load_settings()
    if args.verify_telegram:
        if not settings.telegram_bot_token or not settings.telegram_chat_id:
            logger.error("Falten les credencials de Telegram.")
            return 1
        try:
            require_private_chat(settings.telegram_bot_token, settings.telegram_chat_id)
        except Exception as exc:
            logger.error("No s’ha verificat el destí privat de Telegram (%s).", type(exc).__name__)
            return 1
        logger.info("Destí privat de Telegram verificat. No s’ha enviat res.")
        return 0
    tz = ZoneInfo(settings.timezone)
    if args.at:
        supplied = datetime.fromisoformat(args.at)
        if supplied.tzinfo is None:
            parser.error("--at ha d’incloure la zona o el desplaçament horari")
        now = supplied.astimezone(tz)
    else:
        now = datetime.now(tz)
    if args.at and not args.from_snapshot:
        parser.error("--at es reserva per a previsualitzacions amb --from-snapshot")
    if args.delivery_id and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-(?:0800|manual-[0-9]+)", args.delivery_id):
        parser.error("Identificador d’enviament no vàlid")
    delivery_id = args.delivery_id
    if args.scheduled and not delivery_id:
        delivery_id = scheduled_delivery_id(now, now)
    record = args.output / "telegram-deliveries" / delivery_id if delivery_id else None
    week_start, week_end = seven_days(now)
    options = dict(start=week_start.date(), end=(week_end - timedelta(days=1)).date())
    scrapers = [
        VerdiScraper(), PhenomenaScraper(), MoobyBalmesScraper(), FilmotecaScraper(**options),
        ZumzeigScraper(), GironaScraper(**options),
    ]
    supplemental = [CarteleraCinesScraper(cinema, **options) for cinema in ("Verdi", "Mooby Balmes")]
    configured = [s.cinema_name for s in scrapers]
    fetched_at = {}
    primary_at = {}
    films: list[Film] = []
    if args.from_snapshot:
        snapshot = load_snapshot(args.from_snapshot)
        if not snapshot:
            parser.error("No s’ha pogut llegir el snapshot")
        films = [f for f in snapshot.films if f.cinema in configured]
        fetched_at = dict.fromkeys(configured, snapshot.fetched_at)
    else:
        sources = scrapers + supplemental
        with ThreadPoolExecutor(max_workers=len(sources)) as pool:
            results = list(pool.map(_fetch, sources))
        additional = []
        for i, (name, result, stamp) in enumerate(results):
            if name not in fetched_at or (stamp and stamp > (fetched_at[name] or "")):
                fetched_at[name] = stamp
            if i < len(scrapers) and result:
                primary_at[name] = stamp
            (films if i < len(scrapers) else additional).extend(result)
        films = merge_venue_films(films, additional, authoritative_venues=frozenset({"Mooby Balmes"}))
    target = [f for f in films if any(
        t is not None and week_start <= t < week_end
        for t in (session_time(s.datetime, now) for s in f.shows)
    )]
    ratings_data = args.ratings_data or settings.data_dir
    if not args.from_snapshot or args.ratings_data:
        checked_ids = identify_films_with_imdb(target, data_dir=ratings_data)
    if not args.from_snapshot:
        enrich_films_with_ratings(
            target, settings.tmdb_api_key, data_dir=settings.data_dir,
            max_films=settings.tmdb_max_films, min_votes=settings.tmdb_min_votes, collect_scores=args.ratings_data is not None,
        )
        enrich_imdb_runtimes(target, ratings_data, checked_ids)
    if not args.from_snapshot or args.ratings_data:
        enrich_films_with_external_ratings(target, data_dir=ratings_data, resolve_ids=False)

    coverage = _coverage(films, fetched_at, now)
    # A successful aggregator query is not proof of first-party freshness.
    # Preserve discoverable fallback sessions but mark the distinction.
    if not args.from_snapshot and "Mooby Balmes" in coverage:
        balmes = coverage["Mooby Balmes"]
        fallback_present = any(f.cinema == "Mooby Balmes" and
                               f.source_section == "CarteleraCines.es" for f in target)
        if balmes["status"] == "verified" and (fallback_present or "Mooby Balmes" not in primary_at):
            balmes["status"] = "partial"
            balmes["verified_at"] = primary_at.get("Mooby Balmes")
    unavailable = {
        name: "sense horaris vigents al snapshot" if args.from_snapshot else UNVERIFIED
        for name, entry in coverage.items() if entry["status"] in {"unverified", "partial"}
    }
    guide = build_guide(
        films, unavailable, configured, now, complete_week=True,
        include_tmdb_scores=args.ratings_data is not None,
    )
    guide["coverage"] = coverage
    digest = build_guide(films, unavailable, configured, now)
    parts = telegram_guide(
        digest, top=min(10, max(1, settings.digest_global_top)), web_guide_url=os.getenv("WEB_GUIDE_URL"),
    )
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "guide.json").write_text(json.dumps(guide, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.output / "telegram-preview.txt").write_text("\n\n-----\n\n".join(parts) + "\n", encoding="utf-8")
    logger.info("Cobertura: %s; sense verificar: %s", guide["cinemas"], list(unavailable))
    if unavailable and not args.from_snapshot:
        notice = "Cobertura parcial. Fonts sense verificar: " + ", ".join(unavailable)
        logger.warning("%s", notice)
        if os.getenv("GITHUB_ACTIONS") == "true":
            print(f"::notice::{notice}", file=sys.stderr)
    if (args.from_snapshot or settings.skip_telegram or settings.dry_run or (args.scheduled and not delivery_id)):
        for part in parts:
            print(part)
        return 0
    if record and record.is_file():
        logger.info("El resum de la franja %s ja s’ha enviat.", delivery_id)
        return 0
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        logger.error("Falta configurar TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID; no s'ha enviat res.")
        return 1
    try:
        if record:
            record.parent.mkdir(parents=True, exist_ok=True)
        require_private_chat(settings.telegram_bot_token, settings.telegram_chat_id)
        send_telegram_messages(settings.telegram_bot_token, settings.telegram_chat_id, parts)
        if record:
            record.touch()
    except Exception as exc:
        # requests HTTP errors may contain the Telegram token in their URL.
        logger.error("No s'ha pogut enviar el resum (%s).", type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
