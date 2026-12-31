"""Modèle de catégorisation : TF-IDF + régression logistique.

Entrées : libellé, sens et montant. Le type d'opération, quand le relevé le
fournit, est appliqué après coup par une règle (CATEGORIE_PAR_TYPE), car les
relevés Wave et bancaires ne le contiennent pas.
"""
import re

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import SGDClassifier
from sklearn.pipeline import Pipeline

from ml.config import CATEGORIE_PAR_TYPE, GRAINE
from ml.texte import cle_commerce


def preparer(libelles, sens, montants) -> pd.DataFrame:
    """Deux colonnes de texte : le nom du commerce et des jetons de contexte."""
    # Deux chiffres d'un numéro masqué n'identifient pas une dépense : « 77*****32 » → « num ».
    connus = {x: re.sub(r"\S*\*\S*", "num", cle_commerce(x)) for x in set(libelles)}
    cles = [connus[x] for x in libelles]
    # Tranche de montant : un palier tous les facteurs racine de e (environ 1,65).
    paliers = np.round(2 * np.log(np.clip(np.asarray(montants, float), 1, None))).astype(int)
    contexte = [f"{s} montant{p} {c.replace(' ', '_')}@{p}"
                for c, s, p in zip(cles, sens, paliers)]
    return pd.DataFrame({"cle": cles, "contexte": contexte})


def construire() -> Pipeline:
    variables = ColumnTransformer([
        # Mots et suites de mots : retient « gie colobane 5 » en entier.
        ("mots", TfidfVectorizer(token_pattern=r"\S+", ngram_range=(1, 4), min_df=2,
                                 sublinear_tf=True), "cle"),
        # Morceaux de 2 à 4 lettres : tolère les fautes de frappe.
        ("lettres", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), min_df=5,
                                    sublinear_tf=True), "cle"),
        ("contexte", TfidfVectorizer(token_pattern=r"\S+", min_df=3), "contexte"),
    ])
    classifieur = SGDClassifier(loss="log_loss", alpha=1e-6, max_iter=8, tol=None,
                                random_state=GRAINE, n_jobs=2)
    return Pipeline([("variables", variables), ("classifieur", classifieur)])


def predire(modele: Pipeline, libelles, sens, montants, types=None):
    """Renvoie (catégories, scores de confiance entre 0 et 1)."""
    probabilites = modele.predict_proba(preparer(libelles, sens, montants))
    categories = modele.classes_[probabilites.argmax(axis=1)].astype(object)
    scores = probabilites.max(axis=1)
    types = types if types is not None else [""] * len(categories)
    for i, (sens_i, type_i) in enumerate(zip(sens, types)):
        # Règles certaines : toute entrée d'argent est un revenu, un retrait est un retrait…
        certaine = "REVENU" if sens_i == "credit" else CATEGORIE_PAR_TYPE.get(type_i)
        if certaine:
            categories[i], scores[i] = certaine, 1.0
    return categories, scores
