# Kalpé Finance

Application web multi-utilisateurs qui importe des relevés Wave, Orange Money et bancaires **simulés**, classe les
opérations, retient les corrections de chaque utilisateur et prévoit le budget du mois suivant.

## Lancer l'application

Il faut Git et Docker.

```bash
git clone https://github.com/noumbethiam/kalpe-finance-thiam-noumbe-khary.git
cd kalpe-finance-thiam-noumbe-khary
cp .env.example .env
docker compose up --build
```

Ouvrir http://localhost:8000. Le compte de démonstration est créé au démarrage ; son adresse et son mot de passe sont
les valeurs `DEMO_EMAIL` et `DEMO_MOT_DE_PASSE` du fichier `.env`. Il ne contient que des données simulées (U0601).

Pour importer d'autres relevés : ceux de U0602 sont dans `tests/releves/`.

## Sans Docker

Il faut Python 3.12 ou plus et PostgreSQL. L'utilisateur de `DATABASE_URL` doit pouvoir créer une base, pour les tests.

```bash
pip install -r requirements.txt
cp .env.example .env          # adapter DATABASE_URL
python -m app.demo
uvicorn app.main:app
```

## Tests

```bash
docker compose run --rm web python -m pytest
```

Les tests utilisent une base séparée, `kalpe_test`, effacée à chaque lancement.

## Refaire les modèles et les prédictions

Les modèles entraînés sont dans `models/`. Pour les refaire, placer le contenu de `kalpe_datasets.zip` dans `data/`
(ignoré par Git), puis :

```bash
python -m ml.nettoyage     # audit des anomalies
python -m ml.entrainer     # validation, modèle, categories_test.csv (environ 4 min)
python -m ml.rejeu         # corrections_rejeu.csv
python -m ml.prevision     # comparaison des méthodes, budget_juillet_2026.csv
python docs/generer_rapport.py "Prénom Nom"
```

## Résultats sur les données fournies

| Tâche | Mesure | Baseline | Retenu |
|---|---|---|---|
| Catégorisation | F1 macro, 5 plis par utilisateur | 0,860 | 0,946 |
| Correction apprise | taux au rejeu | – | 1,000 (0,990 sans repli) |
| Prévision | WAPE moyen, avril à juin 2026 | 0,793 | 0,521 |

## Organisation

| Dossier | Contenu |
|---|---|
| `app/` | `releves.py` lit les fichiers, `services.py` porte les règles métier, `main.py` les pages, `base.py` les tables |
| `ml/` | nettoyage, règles, modèle, rejeu, prévision ; `texte.py` reconnaît un commerce malgré les variantes |
| `notebooks/` | exploration, analyse d'erreurs, effets sur la prévision |
| `predictions/` | les trois fichiers notés |
| `docs/` | rapport et résultats mesurés |

## Outils d'IA utilisés

| Outil | Usage | Parties concernées |
|---|---|---|
| Claude (Anthropic) | Rédaction d'une première version complète | Code de `app/` et `ml/`, tests, notebooks, rapport, README |

À COMPLÉTER : ce que vous avez relu, modifié ou réécrit vous-même.
