import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from tmdb_ratings import (
    _clean_title_for_search,
    pick_best_tmdb_search_result,
    score_tmdb_title_match,
)


def test_score_prefers_matching_title_over_popularity_noise():
    q = "Pillion"
    low_pop = {
        "id": 2,
        "title": "Pillion",
        "original_title": "Pillion",
        "popularity": 0.5,
    }
    high_pop = {
        "id": 1,
        "title": "Some Other Film",
        "original_title": "Otro",
        "popularity": 99.0,
    }
    assert score_tmdb_title_match(q, low_pop) > score_tmdb_title_match(q, high_pop)


def test_pick_best_chooses_similar_title_not_most_popular():
    q = "Pillion"
    results = [
        {
            "id": 1,
            "title": "Blockbuster",
            "original_title": "Blockbuster",
            "popularity": 100.0,
        },
        {
            "id": 2,
            "title": "Pillion",
            "original_title": "Pillion",
            "popularity": 1.0,
        },
    ]
    best = pick_best_tmdb_search_result(q, results)
    assert best is not None
    assert best["id"] == 2


def test_clean_title_strips_trailing_doblada_esp_without_parentheses():
    t = _clean_title_for_search("Little Amélie Doblada ESP")
    assert "doblada" not in t.casefold()
    assert t.strip().casefold().startswith("little")


def test_clean_title_strips_trailing_vose_without_parentheses():
    assert _clean_title_for_search("El agente secreto VOSE").strip().casefold() == (
        "el agente secreto"
    )
    assert _clean_title_for_search("Cumbres borrascosas VOSE").strip().casefold() == (
        "cumbres borrascosas"
    )


def test_spanish_title_matches_original_english():
    q = "El arquitecto"
    r = {
        "id": 3,
        "title": "El arquitecto",
        "original_title": "The Architect",
        "popularity": 2.0,
    }
    assert score_tmdb_title_match(q, r) >= 0.5


def test_artwork_accepts_only_exact_relative_tmdb_filenames():
    from tmdb_ratings import valid_artwork_path
    assert valid_artwork_path("/AB_cd-239.jpg") == "/AB_cd-239.jpg"
    for path in (None, "/a.svg", "/a.jpg?x", "//tmdb.org/a.jpg", "https://image.tmdb.org/a.jpg",
                 "/foo/../a.jpg", "/a.jpg#x", "/ab%.jpg", "/a.jpg\n", "/a b.jpg"):
        assert valid_artwork_path(path) is None


def test_local_showtime_year_and_director_recover_only_the_confirmed_namesake(tmp_path, monkeypatch):
    import tmdb_ratings
    from models import Film

    def exercise(folder, credited):
        film = Film("Mooby Balmes", "Dune", "", "CarteleraCines.es")
        film._imdb_identity_ambiguous = True
        film._source_release_year = 2021
        film._source_directors = ("Denis Villeneuve",)
        folder.mkdir()
        def search(key, title, **kwargs):
            assert title == "Dune" and kwargs["release_year"] == 2021
            return {"id": 42}
        monkeypatch.setattr(tmdb_ratings, "_search_movie", search)
        monkeypatch.setattr(tmdb_ratings, "_movie_detail", lambda *args: {
            "id": 42,
            "external_ids": {"imdb_id": "tt1160419"},
            "credits": {"crew": [{"job": "Director", "name": credited}]},
            "poster_path": "/MoviePoster.jpg",
        })
        tmdb_ratings.enrich_films_with_ratings([film], "fixture", data_dir=folder, collect_scores=False)
        return film
    confirmed = exercise(tmp_path / "correct", "Denis Villeneuve")
    rejected = exercise(tmp_path / "wrong", "David Lynch")
    assert confirmed.imdb_id == "tt1160419" and confirmed.poster_path == "/MoviePoster.jpg"
    assert not getattr(rejected, "imdb_id", None)
