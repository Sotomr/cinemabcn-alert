import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import pytest

from utils import film_title_dedupe_key, normalize_title


def test_normalize_strips_vose():
    assert "your name" in normalize_title("Your Name (VOSE)")


def test_normalize_removes_accents_for_compare():
    a = normalize_title("Águilas de El Cairo")
    b = normalize_title("aguilas de el cairo")
    assert a == b


def test_film_title_dedupe_key_merges_vose_variants():
    a = film_title_dedupe_key("Your Name (VOSE)")
    b = film_title_dedupe_key("Your name VOSE")
    assert a == b


def test_film_title_dedupe_key_merges_doblada():
    a = film_title_dedupe_key("Little Amélie Doblada ESP")
    b = film_title_dedupe_key("Little Amélie")
    assert a == b


def test_film_title_dedupe_key_merges_vose_atmos():
    a = film_title_dedupe_key("Proyecto Salvación")
    b = film_title_dedupe_key("Proyecto Salvación (VOSE) (ATMOS)")
    c = film_title_dedupe_key("Proyecto Salvación (VOSE)")
    assert a == b == c


def test_film_title_dedupe_key_merges_phenomena_caps_and_proyeccion():
    pheno = "PROYECTO SALVACION (Proyección en Dolby Atmos y VOSE)"
    other = "Proyecto Salvación"
    assert film_title_dedupe_key(pheno) == film_title_dedupe_key(other)
    pad = "EL PADRINO (Proyección en 4K y VOSE)"
    assert film_title_dedupe_key(pad) == film_title_dedupe_key("El Padrino")


def test_global_top_display_title_strips_proyeccion():
    from utils import global_top_display_title

    t = global_top_display_title("EL PADRINO (Proyección en 4K y VOSE)")
    assert "proyección" not in t
    assert "padrino" in t


@pytest.mark.parametrize("title,other", [("Step Up 3D", "Step Up"), ("4K Memories", "Memories")])
def test_preserves_format_tokens_in_actual_titles(title, other):
    assert normalize_title(title) != normalize_title(other)
    assert film_title_dedupe_key(title) != film_title_dedupe_key(other)


@pytest.mark.parametrize("suffix", ["(4K)", "- 3D", "– 70 mm", "(4K y Dolby Atmos)", "(4K VOSE)"])
def test_strips_explicit_projection_format_suffix(suffix):
    assert normalize_title(f"Your Name {suffix}") == "your name"
