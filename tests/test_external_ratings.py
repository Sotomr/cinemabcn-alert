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
        "imdb": 1, "letterboxd": 1, "filmin": 1
    }
    assert film.rating.startswith("★ 8.0 (3/3)")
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
