import gzip
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from models import Film
from ratings import enrich_films_with_external_ratings, rating_summary, set_tmdb_score
from tmdb_ratings import pick_best_tmdb_search_result


def _film(rating=None):
    return Film("Cinema", "An example", "https://example.com", "calendar", rating=rating)


def test_combines_only_verified_sources_and_preserves_precise_score(tmp_path):
    with gzip.open(tmp_path / "title.ratings.tsv.gz", "wt", encoding="utf-8") as f:
        f.write("tconst\taverageRating\tnumVotes\ntt1234567\t8.0\t1000\n")
    (tmp_path / "provider_ratings.csv").write_text(
        "imdb_id,source,rating,scale\ntt1234567,filmin,10,10\ntt1234567,letterboxd,5,5\n"
    )
    film = _film()
    film.imdb_id = "tt1234567"
    set_tmdb_score(film, 6.123, film.imdb_id)
    assert enrich_films_with_external_ratings([film], data_dir=tmp_path) == {"imdb":1,"tmdb":1}
    summary = rating_summary(film)
    assert summary.score == 7.4369
    assert summary.scores == {"imdb":8.0,"tmdb":6.123}
    assert rating_summary(_film(film.rating)) == summary


def test_single_sources_stay_on_original_scale_and_conflicting_ids_are_not_mixed(tmp_path):
    with gzip.open(tmp_path / "title.ratings.tsv.gz", "wt", encoding="utf-8") as f:
        f.write("tconst\taverageRating\tnumVotes\ntt1234567\t8.0\t1000\n")
    imdb_only, tmdb_only, conflict, none = [_film() for _ in range(4)]
    imdb_only.imdb_id = conflict.imdb_id = "tt1234567"
    set_tmdb_score(tmdb_only, 6.6, None)
    set_tmdb_score(conflict, 10.0, "tt1234568")
    enrich_films_with_external_ratings([imdb_only,tmdb_only,conflict,none], data_dir=tmp_path)
    assert rating_summary(imdb_only).score == rating_summary(conflict).score == 8.0
    assert rating_summary(conflict).scores == {"imdb":8.0}
    assert rating_summary(tmdb_only).score == 6.6
    assert rating_summary(tmdb_only).scores == {"tmdb":6.6}
    assert rating_summary(none) is None


def test_legacy_equal_weight_aggregate_is_not_reused_as_new_score():
    old = _film("★ 9.0 (2/4) · IMDb 8.0 · Filmin 10.0")
    assert rating_summary(old) is None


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


def test_generated_guide_uses_offline_id_resolution_and_ignores_affinity_input(tmp_path):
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
    assert first["score"] == 7.6
    assert first["scores"] == {"imdb":7.6}
    assert first["source"] == "Només IMDb" and first["source_count"] == 1 and not first["weights"]
    assert first["aliases"] == ["Tidal Wave (2026)"]
    assert first["imdb_id"] == "tt1234567" and first["year"] == 2026
    assert len(first["sessions"]) == 2 and second["score"] == 5.0
    assert "Information courtesy of" in (tmp_path/"out/telegram-preview.txt").read_text()


def test_tmdb_api_lookup_by_imdb_rejects_mismatched_external_id_and_keeps_good_value(tmp_path, monkeypatch):
    import tmdb_ratings
    import requests

    _fixture(tmp_path)
    film = Film("Verdi","Mar de fons","","official")
    from ratings import identify_films_with_imdb
    identify_films_with_imdb([film], data_dir=tmp_path)
    assert film.imdb_id == "tt1234567"
    calls = []

    class Response:
        def __init__(self, value):
            self.value = value
        def raise_for_status(self):
            pass
        def json(self):
            return self.value

    current_id = "tt1234568"

    def get(url, **kwargs):
        calls.append(url)
        if url.endswith("/find/tt1234567"):
            assert kwargs["params"]["external_source"] == "imdb_id"
            return Response({"movie_results":[{"id":42}]})
        assert url.endswith("/movie/42")
        return Response({"id":42,"vote_average":8.123,"vote_count":64,
                         "external_ids":{"imdb_id":current_id},
                         "poster_path":"/Trusted.jpg","backdrop_path":"//other.example/bad.jpg"})

    monkeypatch.setattr(requests, "get", get)
    for cache_dir in [tmp_path/"mismatch",tmp_path/"match"]:
        tmdb_ratings.enrich_films_with_ratings([film],"test",data_dir=cache_dir,delay_s=0)
        enrich_films_with_external_ratings([film],data_dir=tmp_path,resolve_ids=False)
        if cache_dir.name == "mismatch":
            assert rating_summary(film).scores == {"imdb":7.6}
            assert getattr(film,"poster_path",None) is None
            current_id = "tt1234567"
        else:
            assert rating_summary(film).scores == {"imdb":7.6,"tmdb":8.123}
            assert rating_summary(film).score == 7.7569
            assert film.poster_path == "/Trusted.jpg" and film.backdrop_path is None
    assert len(calls) == 4


@pytest.mark.parametrize("private_refresh", [False, True])
def test_daily_generator_preserves_artwork_and_emits_both_scores_for_private_refresh(
    tmp_path, monkeypatch, private_refresh,
):
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    import json
    import main
    import tmdb_ratings
    from models import Show

    _fixture(tmp_path)
    now = datetime(2026,12,10,8,0,tzinfo=ZoneInfo("Europe/Madrid"))
    day = now.date()
    time = now.replace(hour=18).isoformat()
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)
    monkeypatch.setattr(main,"datetime",FrozenDateTime)
    def fetch(scraper):
        name = scraper.cinema_name
        titles = ["Mar de fons","El viaje único"] if name=="Verdi" else []
        return name,[Film(name,title,"","official",[Show(time)]) for title in titles],None

    def lookup(key, identity):
        assert key=="fixture"
        return {"id":42} if identity=="tt1234567" else None

    details = dict(id=42, vote_average=8.6, vote_count=10, external_ids={"imdb_id":"tt1234567"},
                   poster_path="/OfficialMoviePoster.jpg", backdrop_path="/OfficialMovieBackdrop.jpg")
    monkeypatch.setattr(main,"_fetch",fetch)
    monkeypatch.setattr(main,"load_settings",lambda:SimpleNamespace(
        timezone="Europe/Madrid",tmdb_api_key="fixture",data_dir=tmp_path,tmdb_max_films=32,
        tmdb_min_votes=1,digest_global_top=6,skip_telegram=True,dry_run=True,
    ))
    monkeypatch.setattr(tmdb_ratings,"_find_movie",lookup)
    monkeypatch.setattr(tmdb_ratings,"_movie_detail",lambda *args:details)
    args = ["main.py", "--output", str(tmp_path / "out")]
    if private_refresh:
        args.extend(["--ratings-data", str(tmp_path)])
    monkeypatch.setattr(sys, "argv", args)
    assert main.main()==0
    guide=json.loads((tmp_path/"out/guide.json").read_text())
    first,second=guide["films"]
    assert guide["start"][:10]==day.isoformat()
    if private_refresh:
        assert first["scores"] == {"imdb": 7.6, "tmdb": 8.6} and first["score"] == 7.9
        assert first["weights"] == {"imdb": 0.7, "tmdb": 0.3}
        assert first["source_count"] == 2 and first["source"] == "IMDb 70% + TMDb 30%"
    else:
        assert first["scores"] == {"imdb": 7.6} and first["score"] == 7.6
        assert first["weights"] == {}
        assert first["source_count"] == 1 and first["source"] == "Només IMDb"
    assert first["poster_path"]=="/OfficialMoviePoster.jpg"
    assert first["backdrop_path"]=="/OfficialMovieBackdrop.jpg"
    assert second["score"]==5.0 and second["source"]=="Només IMDb"
    assert second["poster_path"] is second["backdrop_path"] is None


def test_phenomena_program_prefixes_preserve_movie_title_and_year():
    from imdb_identity import film_identity_hint

    def hint(title, cinema="Phenomena"):
        return film_identity_hint(Film(title=title, cinema=cinema, url="", source_section="", shows=[]))

    assert hint("Phantasma 2026: Scream 2") == (("scream 2",), None)
    assert hint("Phantasma 2026: La noche de los muertos vivientes (1990)") == (("la noche de los muertos vivientes",), 1990)
    assert hint("Homenaje a Michael Caine: El hombre que pudo reinar") == (("el hombre que pudo reinar",), None)
    assert hint("Phantasma 2026: Viaje al más allá + Q&A con el cineasta") == (("viaje al mas alla",), None)
    assert hint("Phantasma 2026: Mothman: La última profecía") == (("mothman la ultima profecia",), None)
    assert hint("Phantasma 2026: Scream 2", "Verdi") == (("phantasma 2026 scream 2",), None)


def test_filmoteca_single_film_wrappers_dont_treat_credits_as_title():
    from imdb_identity import film_identity_hint
    def hint(title, labels=()):
        return film_identity_hint(Film("Filmoteca",title,"","official",labels=list(labels)))
    assert hint("Preestrena: Airplane! (Jim Abrahams, Jerry Zucker, David Zucker, 1980)",
                ("Jim Abrahams, Jerry Zucker, David Zucker, 1980",)) == (("airplane",),1980)
    assert hint("Projecció especial: El viatge (amb col·loqui) (2026)") == (("el viatge",),2026)
    assert hint("La paura / Angst (La por)", ("Roberto Rossellini, 1954",)) == (
        ("la paura angst","la paura","angst","la por"),1954
    )


def test_filmoteca_compilations_and_conflicting_years_cannot_gain_movie_id(tmp_path):
    from imdb_identity import film_identity_hint
    _fixture(tmp_path)
    films = [
        Film("Filmoteca",title,"","official",labels=labels)
        for title,labels in [
            ("Tidal Wave (Programa expandit)",[]),
            ("Tidal Wave | Mar de fons",[]),
            ("Tidal Wave (2026)",["Director, 1984"]),
        ]
    ]
    assert all(film_identity_hint(film) == ((),None) for film in films)
    assert all(getattr(film, "_imdb_identity_ambiguous", False) for film in films)
    enrich_films_with_external_ratings(films,data_dir=tmp_path)
    assert all(rating_summary(film) is None for film in films)


def test_filmoteca_same_year_namesakes_need_corroborating_exact_alias(tmp_path):
    basics = tmp_path / "basics.tsv"
    akas = tmp_path / "akas.tsv"
    basics.write_text(
        "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\n"
        "tt1234567\tmovie\tTidal Wave\tMar de fons\t0\t2026\n"
        "tt1234568\tmovie\tTidal Wave\tThe Cat\t0\t2026\n"
        "tt1234569\tmovie\tThe Large House\tLa casa gran\t0\t2026\n"
    )
    akas.write_text("titleId\ttitle\tregion\tlanguage\tisOriginalTitle\n")
    from imdb_identity import match_imdb_ids
    films = [
        Film("Filmoteca",title,"","official",labels=["Director, 2026"])
        for title in ["Tidal Wave", "Tidal Wave (Mar de fons)", "Tidal Wave (La casa gran)"]
    ]
    assert match_imdb_ids(films,basics,akas) == {id(films[1]):"tt1234567"}
