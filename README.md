# WebSIG Lithologie — Ouled Abdoun (Khouribga)

Plateforme WebSIG de traitement géospatial et de segmentation lithologique (PFE 1 + PFE 2).

| Partie | Modules | Routes API | Composants web |
|---|---|---|---|
| PFE 1 | M1 acquisition · M2 préparation | `/api/data/...` | recherche, import, prévisualisation |
| PFE 2 | M3 recalage + fusion COG · M4 annotation semi-automatique | `/api/processing/...` | analyse spectrale, couches vectorielles |

À lire : [`docs/CONTEXT.md`](docs/CONTEXT.md) (cahier des charges, données, feuille de route),
[`CLAUDE.md`](CLAUDE.md) (règles de développement), [`docs/decisions/`](docs/decisions/).

## Démarrage — pile complète (Docker)

```bash
cp .env.example .env
docker compose up --build        # interface : http://localhost:8080 · API : http://localhost:8000/docs
```

## Démarrage — développement (Windows)

```powershell
# API
cd backend
uv venv --python 3.12 .venv ; uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\uvicorn.exe app.main:app --reload           # http://127.0.0.1:8000/docs

# Worker Celery (Redis requis : docker run -p 6379:6379 redis:7-alpine)
.venv\Scripts\celery.exe -A app.worker.celery_app worker --pool=solo -l info

# Interface
cd ..\frontend ; npm ci ; npm run dev                      # http://localhost:5173
```

Sans Redis, définir dans `.env` : `WEBSIG_CELERY_BROKER_URL=memory://`,
`WEBSIG_CELERY_RESULT_BACKEND=cache+memory://`, `WEBSIG_CELERY_ALWAYS_EAGER=true`
(les tâches s'exécutent alors dans le processus de l'API).

## Données

Les images (EMIT, Sentinel-2, PRISMA, EnMAP) ne sont **jamais** versionnées : elles vont dans
`data/` (ignoré par Git). Voir `docs/CONTEXT.md` §3 pour l'inventaire des données de Khouribga.
