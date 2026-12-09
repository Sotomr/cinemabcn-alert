"""Assemble the installable static page with one generated guide; no publishing."""
import argparse
import json
from pathlib import Path
from shutil import copyfile

ASSETS = ("index.html", "style.css", "app.mjs", "sw.js", "manifest.webmanifest",
          "icon-192.png", "icon-512.png", "tmdb-logo.svg", "butaca-cover.webp")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guide", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / "web"
    guide = json.loads(args.guide.read_text(encoding="utf-8"))
    if not isinstance(guide.get("films"), list):
        parser.error("La guia no inclou cap llista de pel·lícules")
    args.output.mkdir(parents=True, exist_ok=True)
    for name in ASSETS:
        copyfile(source / name, args.output / name)
    for name in ("style.css", "app.mjs", "manifest.webmanifest"):
        copyfile(source / name, args.output / f"galeria-{name}")
    for alias in ("galeria2-app.mjs", "vint-app.mjs", "programa-app.mjs", "butaca-edic76.mjs"):
        copyfile(source / "app.mjs", args.output / alias)
    copyfile(source / "style.css", args.output / "programa-style.css")
    copyfile(source / "style.css", args.output / "butaca-edic76.css")
    copyfile(args.guide, args.output / "guide.json")


if __name__ == "__main__":
    main()
