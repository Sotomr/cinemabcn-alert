"""Assemble the installable static page with one generated guide; no publishing."""
import argparse
import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path

SHELL_FILES = ("index.html", "style.css", "app.mjs", "guide.js",
               "manifest.webmanifest", "icon-192.png", "icon-512.png", "tmdb-logo.svg", "butaca-cover.webp")
LEGACY_ASSETS = {"galeria-style.css": "style.css", "galeria-app.mjs": "app.mjs",
                 "galeria2-app.mjs": "app.mjs", "galeria-manifest.webmanifest": "manifest.webmanifest"}
WORKER_TEMPLATE = b"const shellVersion = 'dev';"
STAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]"
    r"(?::[0-5][0-9](?:\.[0-9]{1,6})?)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def valid_timestamp(value):
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def nonempty_string(value):
    return isinstance(value, str) and bool(value.strip())


def valid_session(session):
    return (
        isinstance(session, dict)
        and nonempty_string(session.get("cinema"))
        and valid_timestamp(session.get("at"))
        and all(session.get(key) is None or isinstance(session[key], str)
                for key in ("language", "room", "url", "ticket_url", "projection_format"))
    )


def valid_film(film):
    if not isinstance(film, dict) or not nonempty_string(film.get("title")):
        return False
    score = film.get("score")
    return (
        (score is None or type(score) is int or (type(score) is float and math.isfinite(score)))
        and isinstance(film.get("sessions"), list)
        and all(valid_session(session) for session in film["sessions"])
    )


def valid_guide(guide):
    return (
        isinstance(guide, dict)
        and valid_timestamp(guide.get("as_of"))
        and valid_timestamp(guide.get("before"))
        and ("start" not in guide or valid_timestamp(guide["start"]))
        and isinstance(guide.get("cinemas", {}), dict)
        and all(type(count) is int and count >= 0 for count in guide.get("cinemas", {}).values())
        and isinstance(guide.get("unavailable", {}), dict)
        and all(isinstance(reason, str) for reason in guide.get("unavailable", {}).values())
        and isinstance(guide.get("films"), list)
        and all(valid_film(film) for film in guide["films"])
    )


def reject_constant(value):
    raise ValueError(f"Constant JSON no vàlida: {value}")


def package(guide_path, output, source):
    guide_bytes = guide_path.read_bytes()
    if not valid_guide(json.loads(guide_bytes.decode("utf-8"), parse_constant=reject_constant)):
        raise ValueError("Format de la cartellera incorrecte")

    assets = {name: (source / name).read_bytes() for name in (*SHELL_FILES, "sw.js")}
    digest = hashlib.sha256()
    for name, content in assets.items():
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(content).digest())
    version = digest.hexdigest()[:16]
    if assets["sw.js"].count(WORKER_TEMPLATE) != 1:
        raise ValueError("No s’ha trobat la versió de la memòria cau a sw.js")
    assets["sw.js"] = assets["sw.js"].replace(WORKER_TEMPLATE, f"const shellVersion = '{version}';".encode())

    output.mkdir(parents=True, exist_ok=True)
    for name, content in assets.items():
        (output / name).write_bytes(content)
    for alias, name in LEGACY_ASSETS.items():
        (output / alias).write_bytes(assets[name])
    (output / "guide.json").write_bytes(guide_bytes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guide", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / "web"
    try:
        package(args.guide, args.output, source)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
