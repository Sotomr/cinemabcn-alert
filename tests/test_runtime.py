from datetime import datetime
import gzip

from models import Film, Show
from ratings import enrich_imdb_runtimes, identify_films_with_imdb
from tmdb_ratings import enrich_films_with_ratings
from weekly_digest import build_guide


def test_runtime_priority_and_late_imdb_identity(monkeypatch, tmp_path):
    with gzip.open(tmp_path / "title.basics.tsv.gz", "wt") as stream:
        stream.write(
            "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\truntimeMinutes\n"
            "tt1234567\tmovie\tFirst Film\tFirst Film\t0\t2026\t101\n"
            "tt1234568\tmovie\tSecond Film\tSecond Film\t0\t2026\t\\N\n"
            "tt1234569\tmovie\tThird Film\tThird Film\t0\t2026\t105\n"
        )
    with gzip.open(tmp_path / "title.akas.tsv.gz", "wt") as stream:
        stream.write("titleId\ttitle\tregion\tlanguage\tisOriginalTitle\n")
    shows = [Show("20261225 18:00")]
    films = [
        Film("Verdi", "First Film", "", "official", shows, runtime_minutes=90),
        Film("Verdi", "Second Film", "", "official", shows, imdb_id="tt1234568", runtime_minutes=95),
        Film("Verdi", "Local Title", "", "official", shows),
        Film("Verdi", "Cinema Only", "", "official", shows, runtime_minutes=98),
        Film("Verdi", "Unknown Runtime", "", "official", shows),
    ]
    checked = identify_films_with_imdb(films, data_dir=tmp_path)
    assert checked == {"tt1234567", "tt1234568"}
    monkeypatch.setattr("tmdb_ratings._find_movie", lambda _, ident: {"id": int(ident[2:])})
    monkeypatch.setattr("tmdb_ratings._search_movie",
                        lambda _, title, **kwargs: {"id": 1234569} if title == "Local Title" else None)
    monkeypatch.setattr("tmdb_ratings._movie_detail", lambda _, ident: {
        "id": ident, "runtime": 109, "external_ids": {"imdb_id": f"tt{ident}"},
    })
    enrich_films_with_ratings(films, "fixture", data_dir=tmp_path, delay_s=0, collect_scores=False)
    enrich_imdb_runtimes(films, tmp_path, checked)
    assert [film.runtime_minutes for film in films] == [101, 109, 105, 98, None]

    # The same title's lower-priority source may arrive first in the guide.
    duplicate = Film("Mooby Balmes", "First Film", "", "official", shows, runtime_minutes=99)
    now = datetime.fromisoformat("2026-12-25T13:00:00+01:00")
    guide = build_guide([duplicate, *films], {}, ["Mooby Balmes", "Verdi"], now)
    assert {item["title"]: item["runtime_minutes"] for item in guide["films"]} == {
        "First Film": 101, "Second Film": 109, "Local Title": 105, "Cinema Only": 98, "Unknown Runtime": None,
    }


def test_legacy_snapshot_without_runtime():
    film = Film.from_dict({"title": "Old Film", "cinema": "Verdi"})
    assert film.runtime_minutes is None
    film.set_runtime(False, source="imdb")
    assert film.runtime_minutes is None
    film.set_runtime(90, source="cinema")
    assert Film.from_dict(film.to_dict()).runtime_minutes == 90
