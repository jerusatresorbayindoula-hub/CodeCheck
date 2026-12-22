import pytest
import panier


def test_total_panier_normal():
    articles = [
        {"nom": "Cahier", "prix": 1500, "qte": 2},
        {"nom": "Stylo", "prix": 500, "qte": 3},
    ]
    assert panier.total_panier(articles) == 4500


def test_total_panier_vide():
    assert panier.total_panier([]) == 0


def test_appliquer_remise_valide():
    assert panier.appliquer_remise(10000, 15) == 8500


def test_appliquer_remise_invalide():
    with pytest.raises(ValueError):
        panier.appliquer_remise(10000, 120)


def test_filtrer_budget():
    articles = [
        {"nom": "Clavier", "prix": 12000},
        {"nom": "Souris", "prix": 4500},
        {"nom": "Câble", "prix": 2000},
    ]
    assert panier.filtrer_budget(articles, 5000) == ["Souris", "Câble"]
