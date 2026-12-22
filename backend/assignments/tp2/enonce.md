# TP2 — Calculateur de panier e-commerce (Python)

Créez un fichier `panier.py` à la racine de votre dépôt GitHub contenant les fonctions suivantes :

1. `total_panier(articles)` : reçoit une liste de dictionnaires `{"nom": str, "prix": float, "qte": int}` et renvoie le montant total arrondi à 2 décimales (0.0 si la liste est vide).
2. `appliquer_remise(montant, pourcentage)` : applique une remise en pourcentage (entre 0 et 100 inclus) et renvoie le prix final arrondi à 2 décimales. Lève une `ValueError` si le pourcentage est `< 0` ou `> 100`.
3. `filtrer_budget(articles, budget_max)` : renvoie la liste des **noms** (`str`) des articles dont le `prix <= budget_max`.
