import gzip
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from models import Film
from ratings import enrich_films_with_external_ratings, rating_summary
from tmdb_ratings import pick_best_tmdb_search_result


def _film(rating=None):
    return Film("Cinema", "An example", "https://example.com", "calendar", rating=rating)


def test_combines_only_requested_scores_by_id_and_uses_official_imdb(tmp_path):
    with gzip.open(tmp_path / "title.ratings.tsv.gz", "wt", encoding="utf-8") as f:
        f.write("tconst\taverageRating\tnumVotes\ntt1234567\t7.2\t1000\n")
    (tmp_path / "provider_ratings.csv").write_text(
        "imdb_id,source,rating,scale\n"
        "tt1234567,imdb,9,10\n"
        "tt1234567,letterboxd,4.2,5\n"
        "tt1234567,filmin,8.4,10\n"
        "tt7654321,filmin,10,10\n",
        encoding="utf-8",
    )
    film = _film('★ 9.0 TMDb <a href="https://www.imdb.com/title/tt1234567/">fitxa IMDb</a>')
    twin = _film(film.rating)
    assert enrich_films_with_external_ratings([film, twin], data_dir=tmp_path) == {
        "imdb": 1, "letterboxd": 1, "filmin": 1, "filmaffinity": 0
    }
    assert film.rating.startswith("★ 8.0 (3/4)")
    assert rating_summary(film).scores == {"imdb": 7.2, "letterboxd": 8.4, "filmin": 8.4}
    assert rating_summary(_film(film.rating)).scores == rating_summary(film).scores


def test_keeps_labeled_tmdb_and_does_not_infer_identity_from_title(tmp_path):
    ratings = tmp_path / "provider_ratings.csv"
    ratings.write_text("imdb_id,source,rating,scale\ntt1234567,filmin,8,10\n")
    film = _film('★ 6.9 <a href="https://www.imdb.com/title/tt0000001/">IMDb</a>')
    absent = _film()
    enrich_films_with_external_ratings([film, absent], data_dir=tmp_path)
    assert rating_summary(film).scores == {"tmdb": 6.9}
    assert rating_summary(absent) is None


def test_normalized_values_and_conflicting_duplicates_are_not_guessed(tmp_path):
    (tmp_path / "provider_ratings.csv").write_text(
        "imdb_id,source,rating,scale\n"
        "tt1234567,letterboxd,3,5\n"
        "tt1234567,letterboxd,4,5\n"
        "tt1234567,filmin,5.1,5\n"
        "tt1234567,imdb,nan,10\n"
    )
    film = _film()
    film.imdb_id = "tt1234567"
    assert not any(enrich_films_with_external_ratings([film], data_dir=tmp_path).values())
    assert film.rating is None


def test_tmdb_does_not_guess_at_same_title_remakes_or_unrelated_titles():
    films = [
        {"id": 1, "title": "Dune", "release_date": "2021-10-23", "popularity": 841},
        {"id": 2, "title": "Dune", "release_date": "1984-05-01", "popularity": 1},
    ]
    assert pick_best_tmdb_search_result("Dune", films) is None
    assert pick_best_tmdb_search_result("The Other", films) is None


def _fixture(data):
    files = {
        "basics": (
            "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\n"
            "tt1234567\tmovie\tTidal Wave\tTidal Wave\t0\t2026\n"
            "tt2345678\tmovie\tTidal Wave\tTidal Wave\t0\t1984\n"
            "tt3456789\tmovie\tUnique drama\tUnique drama\t0\t2025\n"
            "tt4567890\ttvSeries\tMar de fons\tMar de fons\t0\t2026\n"
        ),
        "akas": (
            "titleId\ttitle\tregion\tlanguage\tisOriginalTitle\n"
            "tt1234567\tMar de fons\tES\tca\t0\n"
            "tt2345678\tLa gran ola\tES\tes\t0\n"
            "tt3456789\tEl viaje único\tES\tes\t0\n"
        ),
        "ratings": (
            "tconst\taverageRating\tnumVotes\n"
            "tt1234567\t7.6\t59\n"
            "tt3456789\t5.0\t10\n"
        ),
    }
    for kind, body in files.items():
        with gzip.open(data / f"title.{kind}.tsv.gz", "wt", encoding="utf-8") as handle:
            handle.write(body)


def test_official_aliases_and_year_resolve_without_tmdb_but_not_unrated_namesake(tmp_path):
    _fixture(tmp_path)
    films = [
        Film("Verdi",title,"","official") for title in
        ["MAR DE FONS (VOSE)", "Tidal Wave (2026)", "Tidal Wave", "Tidal Wave (2025)"]
    ]
    enrich_films_with_external_ratings(films, data_dir=tmp_path)
    assert [rating_summary(f).score if rating_summary(f) else None for f in films] == [7.6,7.6,None,None]
    assert films[0].imdb_id == films[1].imdb_id == "tt1234567"


def test_generated_guide_uses_offline_id_resolution_and_licensed_affinity_input(tmp_path):
    import json
    import subprocess
    _fixture(tmp_path)
    (tmp_path / "provider_ratings.csv").write_text("imdb_id,source,rating,scale\ntt1234567,filmaffinity,8.4,10\n")
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(json.dumps({"fetched_at":"2026-12-10T00:00:00+01:00","films":[
        {"title":title,"cinema":cinema,"shows":[{"datetime":"20261210 18:00"}]}
        for title,cinema in [("Mar de fons","Verdi"),("Tidal Wave (2026)","Mooby Balmes"),("El viaje único","Verdi")]
    ]}))
    base = Path(__file__).resolve().parent.parent
    subprocess.run([sys.executable,str(base/"src/main.py"),"--from-snapshot",str(snapshot),
                    "--at","2026-12-10T08:00:00+01:00","--ratings-data",str(tmp_path),
                    "--output",str(tmp_path/"out")],check=True,capture_output=True)
    guide = json.loads((tmp_path/"out/guide.json").read_text())
    first, second = guide["films"]
    assert first["score"] == 8.0
    assert first["scores"] == {"imdb":7.6,"filmaffinity":8.4}
    assert first["aliases"] == ["Tidal Wave (2026)"]
    assert first["imdb_id"] == "tt1234567" and first["year"] == 2026
    assert len(first["sessions"]) == 2 and second["score"] == 5.0
    assert "Information courtesy of" in (tmp_path/"out/telegram-preview.txt").read_text()
