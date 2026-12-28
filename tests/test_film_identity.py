import gzip
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from models import Film, Show
from ratings import enrich_films_with_external_ratings
from tmdb_ratings import _search_movie, enrich_films_with_ratings, pick_best_tmdb_search_result
from weekly_digest import build_guide


# Listing titles from data/latest_snapshot.json.
RESIDENT_EVIL = "RESIDENT EVIL (2026) (Proyección en VOSE) Resident Evil"
THE_SHINING = "EL RESPLANDOR (Proyección en 4K y VOSE) The Shining"
ERNEST = "Ernest i Celestine: Contes d'hivern (Ernest et Célestine en hiver)"
EXPANDED_ERNEST = "Ernest i Celestine: Contes d'hivern (Programa expandit)"
NOW = datetime(2026, 12, 8, 17, tzinfo=ZoneInfo("Europe/Madrid"))


def screening(title, cinema="Verdi", time="18:00", **kwargs):
    return Film(cinema, title, "https://example.com/film", "official", [Show(f"20261208 {time}")], **kwargs)


def guide_for(*films):
    return build_guide(list(films), {}, sorted({f.cinema for f in films}), NOW, include_tmdb_scores=True)["films"]


def movie(movie_id, title, release_date=""):
    return dict(id=movie_id, title=title, release_date=release_date)


class SearchResponse:
    def __init__(self, results):
        self.results = results

    def raise_for_status(self):
        pass

    def json(self):
        return {"results": self.results}


def test_search_uses_all_languages_and_cache_separates_release_years(monkeypatch, tmp_path):
    old = movie(1, "Resident Evil", "2002-03-15")
    new = movie(2, "Resident Evil", "2026-09-18")
    languages = []
    details = []

    def get(_url, *, params, **kwargs):
        assert params["query"] == "RESIDENT EVIL"
        language = params["language"]
        languages.append(language)
        return SearchResponse([old] if language == "es-ES" else [old, new])

    def detail(_api_key, movie_id):
        details.append(movie_id)
        assert languages == ["es-ES", "en-US", "ca-ES"] * len(details)
        return {
            "id": movie_id,
            "release_date": (new if movie_id == 2 else old)["release_date"],
            "external_ids": {"imdb_id": f"tt000000{movie_id}"},
            "vote_average": 10 if movie_id == 2 else 7.5,
            "vote_count": 1 if movie_id == 2 else 10,
        }

    monkeypatch.setattr("tmdb_ratings.requests.get", get)
    monkeypatch.setattr("tmdb_ratings._movie_detail", detail)
    new_film = screening(RESIDENT_EVIL)
    old_film = screening(RESIDENT_EVIL.replace("(2026)", "(2002)"))
    enrich_films_with_ratings([new_film, old_film], "test", data_dir=tmp_path, delay_s=0, min_votes=1)
    assert details == [2, 1]
    assert new_film.imdb_id == "tt0000002" and new_film.rating is None
    assert old_film.imdb_id == "tt0000001" and old_film.rating.startswith("★ 7.5 TMDb")

    cached = [screening(new_film.title), screening(old_film.title)]
    enrich_films_with_ratings(cached, "test", data_dir=tmp_path, delay_s=0, max_films=0, min_votes=11)
    assert details == [2, 1]
    assert [(f.imdb_id, f.rating) for f in cached] == [("tt0000002", None), ("tt0000001", None)]

    combined = screening("Club Kid", rating="★ 8.5 TMDb")
    assert [(item["title"], item["score"]) for item in guide_for(new_film, combined)] == [
        ("Club Kid", 8.5), ("Resident evil (2026)", None),
    ]


def test_known_year_accepts_one_year_difference_and_prefers_exact_year():
    exact = movie(1, "Resident Evil", "2026-09-18")
    adjacent = movie(2, "Resident Evil", "2025-12-30")
    unknown = movie(3, "Resident Evil")
    incompatible = movie(4, "Resident Evil", "2024-12-30")
    assert pick_best_tmdb_search_result(RESIDENT_EVIL, [unknown, incompatible]) is None
    assert pick_best_tmdb_search_result(RESIDENT_EVIL, [adjacent, unknown, incompatible]) == adjacent
    assert pick_best_tmdb_search_result(RESIDENT_EVIL, [adjacent, exact]) == exact


def test_original_title_is_a_search_query_and_a_match_alias(monkeypatch):
    shining = movie(1, "The Shining", "1980-05-23")

    def get(_url, *, params, **kwargs):
        if (params["query"], params["language"]) == ("The Shining", "en-US"):
            return SearchResponse([shining])
        return SearchResponse([])

    monkeypatch.setattr("tmdb_ratings.requests.get", get)
    assert _search_movie("test", THE_SHINING, delay_s=0) == shining


@pytest.mark.parametrize("title", [
    "La libertad | El laberinto",
    "La libertad + El laberinto",
    "Tot floreix! | sessió de curtmetratges",
    "Sessió de curtmetratges",
    "Sessió doble: La libertad i El laberinto",
    "Programa: La libertad",
    EXPANDED_ERNEST,
])
def test_composite_programmes_never_use_a_component_rating(title, monkeypatch, tmp_path):
    def unexpected_search(*args, **kwargs):
        pytest.fail("A composite programme should not query TMDb")

    monkeypatch.setattr("tmdb_ratings.requests.get", unexpected_search)
    assert pick_best_tmdb_search_result(title, [movie(1, title)]) is None
    film = screening(title, imdb_id="tt10443634")
    enrich_films_with_ratings([film], "test", data_dir=tmp_path, delay_s=0)
    assert film.rating is None
    with gzip.open(tmp_path / "title.ratings.tsv.gz", "wt", encoding="utf-8") as ratings:
        ratings.write("tconst\taverageRating\tnumVotes\ntt10443634\t8.0\t100\n")
    assert enrich_films_with_external_ratings([film], data_dir=tmp_path)["imdb"] == 0
    assert film.rating is None


def test_unrated_id_survives_serialization_and_groups_across_cinemas():
    original = screening(THE_SHINING, imdb_id="tt0081505")
    restored = Film.from_dict(original.to_dict())
    translated = screening("The Shining", cinema="Zumzeig", imdb_id="tt0081505")
    (item,) = guide_for(restored, translated)
    assert item["score"] is None
    assert item["links"]["imdb"]["url"] == "https://www.imdb.com/title/tt0081505/"
    assert item["links"]["letterboxd"]["exact"]
    assert [(s["cinema"], s["title"]) for s in item["sessions"]] == [
        ("Verdi", "El resplandor"),
        ("Zumzeig", "The Shining"),
    ]


def test_legacy_expanded_programme_keeps_its_own_listing_and_session_name():
    legacy_rating = '★ 8.0 (1/2) · <a href="https://www.imdb.com/title/tt10443634/">IMDb</a> 8.0'
    normal = screening(ERNEST, cinema="Filmoteca", rating=legacy_rating)
    expanded = screening(EXPANDED_ERNEST, cinema="Filmoteca", rating=legacy_rating)
    regular_item, expanded_item = guide_for(normal, expanded)
    assert regular_item["title"] == ERNEST
    assert regular_item["score"] == 8.0 and regular_item["links"]["imdb"]["exact"]
    assert expanded_item["title"] == expanded_item["sessions"][0]["title"] == EXPANDED_ERNEST
    assert expanded_item["score"] is None and not expanded_item["links"]["imdb"]["exact"]

def test_fallback_same_title_uses_exact_year_and_runtime_only_when_unique(tmp_path):
    from imdb_identity import match_imdb_ids
    basics = tmp_path / "basics.tsv"
    akas = tmp_path / "akas.tsv"
    basics.write_text("tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\truntimeMinutes\n"
        "tt1111111\tmovie\tFatherland\tFatherland\t0\t1994\t106\n"
        "tt37304295\tmovie\tFatherland\tFatherland\t0\t2026\t82\n"
        "tt3333333\tmovie\tFatherland\tFatherland\t0\t2026\t90\n")
    akas.write_text("titleId\ttitle\tregion\tlanguage\tisOriginalTitle\n")
    f = screening("Fatherland", "Mooby Balmes", runtime_minutes=82)
    f._source_release_year = 2026
    f._source_directors = ("Paweł Pawlikowski",)
    assert match_imdb_ids([f], basics, akas) == {id(f): "tt37304295"}
    f.runtime_minutes = 81
    assert not match_imdb_ids([f], basics, akas)
    f.runtime_minutes = 82
    f._source_directors = ()
    assert not match_imdb_ids([f], basics, akas)
