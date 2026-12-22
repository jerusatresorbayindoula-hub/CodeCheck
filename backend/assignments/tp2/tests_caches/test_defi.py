import pytest
import panier


def test_defi_ignore_prix_none():
    articles = [
        {"nom": "Cahier", "prix": 1500, "qte": 2},
        {"nom": "Erreur", "prix": None, "qte": 1},
        {"nom": "Stylo", "prix": 500, "qte": 2},
    ]
    assert panier.total_panier(articles) == 4000


def test_defi_ignore_prix_negatif():
    articles = [
        {"nom": "Livre", "prix": 3000, "qte": 1},
        {"nom": "Bug", "prix": -500, "qte": 2},
    ]
    assert panier.total_panier(articles) == 3000


def test_defi_tous_invalides_leve_value_error():
    articles = [
        {"nom": "A", "prix": None, "qte": 1},
        {"nom": "B", "prix": -100, "qte": 2},
    ]
    with pytest.raises(ValueError):
        panier.total_panier(articles)


def test_defi_liste_vide_leve_value_error():
    with pytest.raises(ValueError):
        panier.total_panier([])
