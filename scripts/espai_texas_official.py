"""Optional, first-party Espai Texas screenings for the private Butaca feed."""
import argparse
import concurrent.futures
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

BASE = "https://espaitexas.cat"
LISTING = BASE + "/cartellera-cinema/"
CINEMA = "Espai Texas"
AGENT = "ButacaBCN/1.0"
MAX_PAGES = 30
MAX_BYTES = 2_000_000

def film_url(href):
    parsed = urlsplit(urljoin(LISTING, href))
    if (parsed.scheme != "https" or parsed.netloc != "espaitexas.cat"
            or not re.fullmatch(r"/(?:es/)?pelicula/[a-z0-9-]+/?", parsed.path)):
        return None
    return BASE + parsed.path.rstrip("/") + "/"

def list_details(html):
    soup = BeautifulSoup(html, "html.parser")
    result = {}
    root = soup.select_one("main") or soup
    for a in root.select("a[href]"):
        url = film_url(a["href"])
        title = a.get_text(" ", strip=True)
        if url and title and title.casefold() not in {"més info", "más info", "entrades", "entradas"}:
            result.setdefault(url, title)
        if len(result) >= MAX_PAGES:
            break
    return result

def parse_detail(html, title, url, now, end):
    soup = BeautifulSoup(html, "html.parser")
    found = {}
    for block in soup.select(".session"):
        date_el = block.select_one(".session-time.font-small")
        if not date_el:
            continue
        dm = re.search(r"(?<!\d)(\d{2}/\d{2}/\d{2})(?!\d)", date_el.get_text(" ", strip=True))
        if not dm:
            continue
        for el in block.select(".session-time"):
            raw = el.get_text(" ", strip=True)
            if raw == "00:00" or not re.fullmatch(r"\d{2}:\d{2}", raw):
                continue
            try:
                dt = datetime.strptime(dm[1] + " " + raw, "%d/%m/%y %H:%M").replace(tzinfo=now.tzinfo)
            except ValueError:
                continue
            if now <= dt < end:
                found[dt] = {"cinema": CINEMA, "at": dt.isoformat(), "url": url,
                             "language": None, "room": None, "source": "espai-texas-official"}
    if not found:
        return None
    heading = soup.select_one("main h1") or soup.select_one("h1")
    return {"title": (heading.get_text(" ", strip=True) if heading else title)[:160],
            "score": None, "source": "", "source_count": 0, "scores": {}, "links": {},
            "sessions": [found[t] for t in sorted(found)]}

def get(url):
    with requests.get(url, headers={"User-Agent": AGENT}, timeout=(4, 6), stream=True,
                      allow_redirects=False) as response:
        if response.status_code != 200:
            raise OSError("HTTP %s" % response.status_code)
        chunks = bytearray()
        for chunk in response.iter_content(chunk_size=16384):
            chunks.extend(chunk)
            if len(chunks) > MAX_BYTES:
                raise ValueError("official payload too large")
        if b"/.well-known/sgcaptcha/" in chunks:
            raise OSError("interactive verification required")
        return chunks.decode(response.encoding or "utf-8", errors="replace")

def gather(now, end):
    robots = RobotFileParser(BASE + "/robots.txt")
    robots.parse(get(robots.url).splitlines())
    if not robots.can_fetch(AGENT, LISTING):
        raise OSError("robots policy prohibits the cinema listing")
    details = list_details(get(LISTING))
    if not details:
        raise ValueError("no first-party film links")
    def fetch(item):
        url, title = item
        if not robots.can_fetch(AGENT, url):
            return None
        try:
            return parse_detail(get(url), title, url, now, end)
        except (requests.RequestException, OSError, ValueError):
            return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        return [film for film in pool.map(fetch, details.items()) if film]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guide", type=Path)
    args = parser.parse_args()
    if args.guide:
        guide = json.loads(args.guide.read_text())
        now, end = [datetime.fromisoformat(guide[key]) for key in ("as_of", "before")]
    else:
        from datetime import timedelta
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("Europe/Madrid"))
        end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=7)
    films = gather(now, end)
    count = sum(len(f["sessions"]) for f in films)
    if not count:
        raise SystemExit("No s'han verificat sessions futures del Texas")
    if args.guide:
        guide["films"].extend(films)
        guide["cinemas"][CINEMA] = count
        args.guide.write_text(json.dumps(guide, ensure_ascii=False))
    days = defaultdict(int)
    for f in films:
        for s in f["sessions"]:
            days[s["at"][:10]] += 1
    print(f"Espai Texas (font oficial): {count} sessions de {len(films)} pel·lícules; per data {dict(sorted(days.items()))}")

if __name__ == "__main__":
    main()
