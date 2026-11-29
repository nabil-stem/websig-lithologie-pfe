# AGENTS.md — rules for Codex, Antigravity and any other coding agent

This repository is **PFE 2 (Modules 3 & 4)** of a shared WebSIG. The full rules are in
`CLAUDE.md`; the project context is in `docs/CONTEXT.md`. Read both before editing.

You are a **delegate**, not the architect. Claude Code orchestrates and reviews your work.

1. Work only on the ticket you were given (`docs/tickets/T-<nnn>-*.md`). Change **only** the files it lists.
2. Respect the interfaces written in the ticket (signatures, Pydantic schemas, routes). If one looks wrong, stop and write the problem in the ticket's "Notes" section instead of changing it.
3. Stack is imposed: FastAPI, Celery + Redis, React + TypeScript + MapLibre + Plotly, NumPy/Rasterio/GeoPandas. Science lives in `backend/geocore/` (no FastAPI/Celery imports there).
4. Run the ticket's test command before finishing; also `ruff check backend` and/or `npm run build`. Report the exact results — never claim a pass you did not observe.
5. Tests must run offline with small synthetic data. Never commit rasters, NetCDF, `data/` contents, `.env`, tokens or credentials. Never read `copernicus.txt` or `.netrc`.
6. Do not edit folders outside this repository (`../Phosphate_*`, `../version 0`, …) and do not run `git commit`/`push` unless the ticket says so.
7. Code identifiers in English, user-facing UI text in French, units in field names (`_px`, `_m`, `_nm`, `_rad`).
8. End by appending to the ticket: files changed, commands run with their output summary, open questions.
