# PokémonPilot

**Build. Test. Pilot.** — An interconnected, Showdown-style competitive Pokémon ecosystem for **Gen 9 OU** and **National Dex OU** built with Python/Flask and Node.js (`pokemon-showdown`, `@smogon/calc`).

---

## Features (10-Page Suite)

| Page | Route | Description |
| --- | --- | --- |
| **Home Lobby** | `/` | Showdown-style lobby with 3D Sirfetch'd emblem, Poké Ball sheet icons, and live top meta threats. |
| **Team Generator** | `/generator` | 11 playstyles (Balance, HO, Bulky Offense, Stall, Hazard Stack, Volt-Turn, Rain, Sun, Sand, Snow), 11 optional team needs, required/excluded Pokémon, ladder counter scoring, inline item/Tera editing, legality validation & PokéPaste export (author: `PokemonPilot`). |
| **Team Builder** | `/team` | Showdown-inspired 6-slot editor with EV sliders (`508` remaining), all `583` item icons (`itemicons-sheet.png`), exact Showdown species sprites (`1,972` mappings), competitive EV/IV/Item/Ability/Nature/Tera/Move suggestions, **Type & Tier filters**, **Nickname & Shiny**, **Showdown Import/Export**, **Delete + multi-step Undo (`Ctrl+Z`)**, **sortable Move Table** (`Name \| Type \| Cat \| Pow \| Acc \| PP` with `Legal only` toggle), NatDex Tera removal, OU Z-Move/Mega Stone blocking, and live unlearnable move warnings. |
| **Damage Calculator** | `/calculator` | Full `@smogon/calc` calculator supporting Gens 1–9, Singles/Doubles, Weather, Terrain, Screens, Hazards, Status, Boosts, Tera Type, multi-hit, fixed damage, crit comparison, KO chance, and 16-roll distribution. |
| **AI Team Evolution** | `/evolution` | Mode A (Create from Scratch) & Mode B (Improve Existing Team with locked Pokémon) using local `pokemon-showdown` `BattleStream` simulations (`25 / 100 / 250 / 500` battles per candidate) in a non-blocking background worker. |
| **PvP Training Arena** | `/arena` | Play live local 6v6 battles against **4 IQ levels** (`Low`, `Balanced`, `High`, `Expert`) with independent team pickers (`Saved`, `Random`, `Sample`, `Import`) and automatic **Post-Battle AI Coach** report. |
| **Battle History** | `/history` | Persistent SQLite (`data/pokemonpilot_history.db`) match archive, win-rate KPIs, difficulty splits, recurring mistake tags, and full past Coach Reports. |
| **Competitive Analytics & AI Coach** | `/analytics` | Format-isolated usage/viability rankings, computed Speed Tiers (with Choice Scarf), metagame archetype trends, freshness status, and a grounded Q&A AI Coach citing real ladder stats. |
| **Live Battle Assistant** | `/battle` | **3 control modes** (`Suggestion`, `Semi-Automatic` with explicit per-turn approval, `Full Auto` local Arena with `1–5` battle limit), permanent **Emergency STOP**, **Live Win Probability** (exact `100%` split + confidence/uncertainty), Elo-adaptive 3 levels, opponent pattern predictor, live 2:30 timer, and optional Tampermonkey reader userscript. |
| **Settings** | `/settings` | Saved preferences (default format, PokéPaste author, Elo thresholds, auto battle limit) and live Platform Adapter status table. |

---

## Quick Start

### Prerequisites
- Python `3.10+` (virtual environment in `.venv`)
- Node.js `18+` with `npm`

### Run
```powershell
# Python dependencies
.\.venv\Scripts\pip.exe install -r requirements.txt

# Node.js dependencies
npm install

# Start PokémonPilot (or double-click start_pokemonpilot.bat on Windows!)
.\.venv\Scripts\python.exe app.py

# Stop on Windows: double-click stop_pokemonpilot.bat
```
Then open `http://127.0.0.1:5000/`.

### Refresh Competitive Data
```powershell
# Or click "Refresh PvP Data" inside /generator
curl -X POST http://127.0.0.1:5000/api/competitive/update
```

### Run Test Suite
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Architecture

- **`app.py`** — Flask web server, API routes, security headers, and `2 MB` payload guard.
- **`engine/`** — Decoupled domain engines:
  - `data_engine.py`, `generator_service.py`, `damage_engine.py`, `evolution_engine.py`, `arena_engine.py`, `post_battle_coach.py`, `history_store.py`, `live_controller.py`, `win_probability.py`, `platform_adapters.py`, `analytics_engine.py`, `ai_coach.py`, `battle_assistant.py`, `team_analyzer.py`, `team_evaluator.py`, `offensive_evaluator.py`, `speed_evaluator.py`, `team_validator.py`, `team_normalizer.py`, `data_updater.py`.
- **Node.js Bridges** (authoritative Pokémon Showdown mechanics):
  - `validate-team.js`, `check-set.js`, `get-learnset.js`, `damage-calculator.js`, `batch-damage-calculator.js`, `simulate-battles.js`, `arena-session.js`, `export-data.js`, `export-type-chart.js`.
- **`data/`** — Enriched Gen 9 Dex JSON, type chart, sprite maps (`sprite-map.json`, `item-sprites.json`), item legality flags (`item-flags.json`), competitive snapshots (`data/competitive/`), and SQLite battle history (`data/pokemonpilot_history.db`).
- **Archived Legacy**: `archive/format_candidate_builder.py` preserves the superseded v2 validator (replaced by `engine/team_validator.py`). Empty `templates/team-backup.html` was removed during Phase 8 QA cleanup.

---

## Safety & Fair Use

- **No unauthorized public ladder automation.** All automated battle simulations (`simulate-battles.js`, `evolution_engine.py`, `arena_engine.py`, and Full-Auto mode) run strictly inside a **controlled local `pokemon-showdown` `BattleStream` environment**.
- Desktop screen-capture/OCR and Android Accessibility adapters are intentionally kept as explicit permission-gated interfaces (`engine/platform_adapters.py`).
- Third-party packages & data: `pokemon-showdown` (MIT), `@smogon/calc` (MIT), and Smogon usage stats via `data.pkmn.cc`.

---

## Publish / Deploy Online

PokémonPilot includes ready-to-deploy production files: **`Dockerfile`**, **`.dockerignore`**, **`.gitignore`**, **`render.yaml`**, and **`gunicorn`** in `requirements.txt`.

### 1. Push to GitHub
```powershell
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
git add .
git commit -m "Initial PokémonPilot release"
git branch -M main
git remote add origin https://github.com/<your-username>/PokemonPilot.git
git push -u origin main
```

### 2. Deploy Live (One-Click Blueprint on Render)
1. Sign in at https://render.com and click **New → Blueprint** (or **New → Web Service**).
2. Connect your `PokemonPilot` GitHub repository.
3. Render detects **`render.yaml`** + **`Dockerfile`** (Python 3.12 + Node.js 20 + Gunicorn) automatically and checks **`/health`**.
4. Anytime you edit your project locally, just run `git add .`, `git commit -m "Update"`, and `git push` — Render rebuilds and redeploys automatically!

> **Note for Public Multi-User Hosting:** Currently SQLite (`data/pokemonpilot_history.db`) is shared across visitors on the same server. For personal/friends use, attach a persistent disk on Render/Railway; before opening to strangers, add user accounts or per-browser storage for Saved Teams & Live Coach config.

### Disclaimer
PokémonPilot is an unofficial, non-commercial fan-made competitive assistant. Pokémon, Pokémon Showdown sprites, and all related names/assets are trademarks of Nintendo, Creatures Inc., GAME FREAK Inc., and The Pokémon Company. PokémonPilot is not affiliated with or endorsed by them.
