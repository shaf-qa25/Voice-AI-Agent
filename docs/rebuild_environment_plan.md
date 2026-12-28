# Shramii Voice AI Agent — Phase 0 Rebuild Environment Plan (`rebuild-v2`)

**Date:** 2026-12-28  
**Branch:** `rebuild-v2`  
**Status:** Phase 0 Setup Complete (No application code modified, no production settings changed, no secrets exposed).

---

## 1. Current Git Setup

| Item | Value |
| --- | --- |
| Remote (`origin`) | `https://github.com/shaf-qa25/Voice-AI-Agent.git` |
| `main` Branch | `fd22781` (`[origin/main] fix(deploy): pin Python 3.12.10 via .python-version for Render`) |
| `main` Sync Status | Fully committed & pushed to `origin/main` (untouched) |
| Working Tree | Clean except for untracked audit doc `docs/complete_product_audit.md` (and this plan `docs/rebuild_environment_plan.md`) |
| Recent Commits | `fd22781` pin Python 3.12.10 · `b09d4cb` docs · `3dc5c68` frontend · `fd7cca2` api · `464dcd4` langgraph |
| `.gitignore` Protection | `.env`, `.env.local`, `*.env`, `.venv/`, `frontend/node_modules/`, `frontend/dist/`, `*.db`, `*.sqlite*` are ignored |

---

## 2. New Branch Creation Result

- **`rebuild-v2` branch:** Already created at commit `fd22781` (identical base commit to `main` and `origin/main`) and currently checked out as `HEAD`.
- **`main` branch:** Untouched — no commits, resets, deletions, or force-pushes performed.
- **Existing code:** Fully preserved as reference; zero old files deleted.
- **Remote push status:** `origin/rebuild-v2` does **not** exist yet. Push once you approve committing the planning docs (`docs/complete_product_audit.md` and `docs/rebuild_environment_plan.md`) so Vercel Preview and Render Staging can attach to it.

---

## 3. Current Vercel Configuration (Inspected from Repo)

- **No `vercel.json` or `.vercel/` directory is committed in the repository.** Deployment is configured solely through the Vercel Dashboard.
- **Frontend location:** `frontend/`
- **Build tool & scripts** ([frontend/package.json](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/package.json)):
  - Build command: `tsc -b && vite build` (`pnpm build`)
  - Output directory: `dist` (relative to `frontend/`)
  - Dev proxy ([frontend/vite.config.ts](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/vite.config.ts)): `/api` → `http://127.0.0.1:8000`
- **API base URL resolution** ([frontend/src/api.ts](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/api.ts#L14)):
  ```ts
  const BASE = import.meta.env.VITE_API_BASE_URL || "";
  ```
- **Only frontend environment variable referenced in code:** `VITE_API_BASE_URL`.

---

## 4. Proposed Vercel Preview Configuration (`rebuild-v2`)

Keep **Production** (`main`) completely untouched. Configure **Preview** environments in Vercel Dashboard:

| Setting | Production (`main`) | Preview (`rebuild-v2`) |
| --- | --- | --- |
| Root Directory | `frontend` | `frontend` (same) |
| Framework Preset | Vite | Vite (same) |
| Install Command | `pnpm install` | `pnpm install` |
| Build Command | `pnpm build` | `pnpm build` |
| Output Directory | `dist` | `dist` |
| Environment Scope | **Production** | **Preview** (or branch-scoped to `rebuild-v2`) |
| `VITE_API_BASE_URL` | Existing production Render URL (**do not modify**) | New staging Render URL (e.g., `https://<staging-service>.onrender.com`) |

> **Important:** Because there is no `vercel.json`, client-side SPA routing (`react-router` if added in v2) will need a `frontend/vercel.json` rewrite rule (`/* → /index.html`) once we start rebuilding in Phase 1.

---

## 5. Current Render Configuration (Inspected from Repo)

- **No `render.yaml`, `Procfile`, or `Dockerfile` is committed in the repository.** Service settings live in the Render Dashboard.
- **Python version pin** ([.python-version](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/.python-version)): `3.12.10`
- **Package config** ([pyproject.toml](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/pyproject.toml)): `requires-python = ">=3.12,<3.13"`, hatchling build backend, package `app/`.
- **Health check endpoint:** `GET /api/health` (deep check: Postgres, Mongo, checkpointer, Gemini key, LangSmith) and `GET /health` (lightweight liveness).
- **Expected build/start commands (Python / FastAPI):**
  - Build command: `pip install --upgrade pip && pip install .` (or `uv pip install --system .`)
  - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`

---

## 6. Proposed Render Staging Configuration (`rebuild-v2`)

Create a **brand-new, separate Render Web Service** (e.g., `shramii-voice-ai-staging`) so the existing production service remains completely untouched:

| Setting | Production Service (`main`) | Staging Service (`rebuild-v2`) |
| --- | --- | --- |
| Branch | `main` (**do not modify**) | `rebuild-v2` |
| Root Directory | `.` (repo root) | `.` (repo root) |
| Runtime | Python `3.12.10` | Python `3.12.10` (from `.python-version`) |
| Build Command | Existing (untouched) | `pip install --upgrade pip && pip install .` |
| Start Command | Existing (untouched) | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/api/health` | `/health` (platform probe); use `/api/health` for manual post-deploy smoke test |
| Auto-Deploy | Existing (`main`) | Enabled for `rebuild-v2` |
| `APP_ENV` | `production` | `staging` |
| `DEBUG` | `false` | `false` (or `true` only while actively debugging) |
| `CORS_ORIGINS` | Production Vercel URL only | Exact Vercel Preview URL for `rebuild-v2` (comma-separated if testing localhost too) |

---

## 7. Environment Variable Mapping (Names Only — No Secret Values)

### Backend Variables (Local `.env` vs `.env.example` vs Staging Render)

| Variable Name | Present in Local `.env` | Present in `.env.example` | Staging Render Value Strategy |
| --- | --- | --- | --- |
| `APP_NAME` | Yes | Yes | `"Shramii Voice AI Agent (Staging)"` |
| `APP_ENV` | Yes | Yes | `"staging"` |
| `DEBUG` | Yes | Yes | `"false"` |
| `HOST` | Yes | Yes | `"0.0.0.0"` |
| `PORT` | Yes | Yes | Managed by Render (`$PORT`) |
| `CORS_ORIGINS` | Yes | Yes | Exact Vercel Preview URL (never `*`) |
| `GOOGLE_API_KEY` | Yes | Yes | Set in Render Dashboard (separate key recommended if quota matters) |
| `GEMINI_MODEL` | Yes | Yes | `"gemini-3.5-flash-lite"` (or chosen v2 model) |
| `GEMINI_EMBEDDING_MODEL` | Yes | Yes | `"gemini-embedding-001"` |
| `EMBEDDING_DIM` | Yes | Yes | `3072` |
| `DATABASE_URL` | Yes | Yes | **Staging Neon branch URL** (isolated from prod) |
| `MONGODB_URI` | Yes | Yes | **Staging Atlas URI or same cluster with isolated DB name** |
| `MONGODB_DB_NAME` | Yes | Yes | `"shramii_voice_agent_staging"` (separate from prod) |
| `LANGSMITH_TRACING` | Yes | Yes | `"true"` |
| `LANGSMITH_PROJECT` | No (only legacy `LANGCHAIN_PROJECT`) | Yes | `"shramii-voice-ai-staging"` |
| `LANGSMITH_ENDPOINT` | Yes | Yes | Same region endpoint as workspace |
| `LANGSMITH_WORKSPACE_ID` | No | Yes | Set if workspace-scoped key is used |
| `LANGSMITH_API_KEY` | Yes | Yes | Set in Render Dashboard |
| `LANGCHAIN_TRACING_V2` | Yes | Yes | `"true"` (required until BUG-15 is fixed in v2) |
| `LANGCHAIN_PROJECT` | Yes | Yes | `"shramii-voice-ai-staging"` |

> **Note:** Local `.env` is missing `LANGSMITH_PROJECT` (only has legacy `LANGCHAIN_PROJECT`), which is fine because `settings.effective_langsmith_project` falls back, but staging should set **both** explicitly.

### Frontend Variables (Vercel)

| Variable Name | Scope | Value Strategy |
| --- | --- | --- |
| `VITE_API_BASE_URL` | Production (`main`) | Existing Render production URL (**untouched**) |
| `VITE_API_BASE_URL` | Preview (`rebuild-v2`) | New Render staging URL |

### Future Phase 2 Voice Provider Variables (Not Yet Needed)
- Placeholder for chosen STT/TTS provider (e.g., `SARVAM_API_KEY` or `DEEPGRAM_API_KEY` / `OPENAI_API_KEY`) — to be added only on staging first when Phase 2 starts.

---

## 8. Database Isolation Plan

> **Strict Rule:** Never run migrations, destructive scripts, resets, or test cleanups against production databases.

### Neon PostgreSQL Isolation (Recommended: Neon Branching)
1. In the **Neon Console**, create a new database branch from your current production branch named **`rebuild-v2-staging`**.
   - Gives an instant, completely isolated copy of schema + `pgvector` extension + seed data with its **own connection string**.
   - Zero impact on production rows, `final_schedule`, `knowledge_chunks`, or LangGraph `checkpoints` tables.
2. Put the `rebuild-v2-staging` connection string in the **Render Staging** service's `DATABASE_URL`.
3. Never commit either connection string to Git.

### MongoDB Atlas Isolation
Two clean options (Option A preferred):
- **Option A (Simplest, zero extra cost on M0):** Keep the same Atlas M0 cluster, but set **`MONGODB_DB_NAME="shramii_voice_agent_staging"`** on Render Staging. MongoDB automatically isolates `call_transcripts`, `extracted_details`, and `agent_decision_logs` into a completely separate database.
- **Option B (Strictest):** Create a separate Atlas project/cluster for staging and set its own `MONGODB_URI`.

### LangSmith Trace Isolation
- Set `LANGSMITH_PROJECT="shramii-voice-ai-staging"` and `LANGCHAIN_PROJECT="shramii-voice-ai-staging"` on staging so v2 traces never mix with v1/production traces.

---

## 9. Deployment Verification Checklist

Run these checks once manual dashboard steps are completed:

- [ ] `git branch` confirms work is on `rebuild-v2` and `main` is untouched at `fd22781`.
- [ ] `origin/rebuild-v2` is pushed to GitHub.
- [ ] Neon branch `rebuild-v2-staging` created and has `pgvector` enabled.
- [ ] Render staging service `shramii-voice-ai-staging` builds cleanly from `rebuild-v2` on Python `3.12.10`.
- [ ] `GET https://<staging-render-url>/api/health` returns `status: "healthy"` with `postgres: "connected"`, `mongodb: "connected"`, `checkpointer: "ready"`.
- [ ] Vercel Preview deployment builds cleanly from `rebuild-v2` (`frontend/` root).
- [ ] Vercel Preview `VITE_API_BASE_URL` points to `<staging-render-url>` (not production).
- [ ] Render staging `CORS_ORIGINS` allows the exact Vercel Preview URL (verify zero CORS errors in browser console).
- [ ] Production Vercel (`main`) and production Render (`main`) still serve normally and were not modified.
- [ ] Test records created on staging do **not** appear in production Neon DB, production MongoDB DB, or production LangSmith project.

---

## 10. Manual Dashboard Actions Still Required

1. **GitHub:** Approve pushing `rebuild-v2` (with `docs/complete_product_audit.md` and `docs/rebuild_environment_plan.md`) to `origin`.
2. **Neon Console:** Create a new branch named `rebuild-v2-staging` and copy its connection string (`postgresql://...`) directly into Render Staging (not into Git).
3. **Render Dashboard:** Create a new Web Service connected to `shaf-qa25/Voice-AI-Agent` branch **`rebuild-v2`** using the staging settings and env vars in Sections 6 & 7. Do **not** touch the existing production service.
4. **Vercel Dashboard:**
   - Confirm Git Integration generates Preview deployments for non-`main` branches (`rebuild-v2`).
   - Add `VITE_API_BASE_URL` scoped strictly to **Preview** (branch `rebuild-v2` if using branch-specific env vars) pointing to the new Render staging URL. Do **not** edit the **Production** value.
5. **Render Staging CORS:** After Vercel generates the Preview URL, paste the **stable branch Preview URL** (`*-git-rebuild-v2-*.vercel.app`) into Render Staging's `CORS_ORIGINS` env var (or wait for `CORS_ORIGIN_REGEX` in Phase 1).

---

## 11. Focused Pre-Push Verification Results

| # | Check | Status | Verified Finding |
| --- | --- | --- | --- |
| 1 | Frontend API env var consistency | **VERIFIED** | Searched all files under `frontend/src/`, `frontend/src/components/`, `frontend/vite.config.ts`, and `frontend/index.html`. Only `VITE_API_BASE_URL` is used ([frontend/src/api.ts:14](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/src/api.ts#L14)). Dev proxy uses `http://127.0.0.1:8000` ([frontend/vite.config.ts:11](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/frontend/vite.config.ts#L11)). Zero conflicting `VITE_*` / `process.env` names found. |
| 2 | Backend health-check route | **VERIFIED** | Both `GET /health` ([app/main.py:105](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/main.py#L105)) and `GET /api/health` ([app/api/router.py:31](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/api/router.py#L31)) exist. **Correction:** Use `/health` as Render's periodic platform probe (avoids constantly waking Neon free-tier compute on every health poll), and use `/api/health` for manual post-deploy smoke checks. Note `/api/health` currently returns HTTP `200` even when `status` is `"degraded"`. |
| 3 | Folder structure & Render commands | **VERIFIED** (with note) | Repo root `.` contains `app/`, `pyproject.toml`, `.python-version` (`3.12.10`), and `frontend/`. So Render **Root Directory = `.`**, **Build = `pip install --upgrade pip && pip install .`**, **Start = `uvicorn app.main:app --host 0.0.0.0 --port $PORT`** match the current repo layout. Any structural change in `rebuild-v2` (e.g., renaming `app/` or moving to `backend/`) will require updating Render settings before deploying. |
| 4 | Git state | **VERIFIED** | `main` and `origin/main` both remain at `fd22781`. `rebuild-v2` is checked out at `fd22781`. `git diff --stat` is empty; zero tracked source files modified. Only untracked files are `docs/complete_product_audit.md` and `docs/rebuild_environment_plan.md`. |
| 5 | Staging database & LangSmith isolation | **NEEDS MANUAL ACTION** | Code reads `DATABASE_URL`, `MONGODB_URI`, `MONGODB_DB_NAME`, `LANGSMITH_PROJECT`, and `LANGCHAIN_PROJECT` strictly from env with no hardcoded production URLs ([app/config.py](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/config.py)). Local `.env` is missing `LANGSMITH_PROJECT` (only legacy `LANGCHAIN_PROJECT`). Actual isolation cannot be guaranteed until you manually create Neon branch `rebuild-v2-staging`, set `MONGODB_DB_NAME="shramii_voice_agent_staging"`, and set both `LANGSMITH_PROJECT` and `LANGCHAIN_PROJECT` to `"shramii-voice-ai-staging"` on the new Render staging service. |
| 6 | Vercel Preview env var & dynamic Preview URLs vs Render CORS | **NEEDS MANUAL ACTION** *(Issue Identified)* | [app/main.py:56-63](file:///d:/padho-ai-engineer/Voice%20AI%20Agent/app/main.py#L56-L63) uses exact-match `allow_origins` (strips `"*"`) with **no** `allow_origin_regex`. Vercel generates both a **stable branch URL** (`*-git-rebuild-v2-*.vercel.app`) and a **dynamic per-commit URL** (`*-<hash>-*.vercel.app`). Putting a single per-commit URL in `CORS_ORIGINS` will break on the very next push. **Mitigation:** (a) Use Vercel's stable branch alias (`https://<project>-git-rebuild-v2-<scope>.vercel.app`) in `CORS_ORIGINS`, OR (b) add an optional `CORS_ORIGIN_REGEX` env var on staging during the v2 backend rebuild to match your Vercel preview pattern without using `"*"`. |

### Updated Pre-Deployment Corrections Checklist
- [ ] In Render Staging, set **Health Check Path = `/health`** (lightweight liveness) instead of `/api/health`, and run `GET /api/health` manually after each deploy to confirm DBs + checkpointer are connected.
- [ ] Confirm you will use the **stable Vercel branch URL** (`*-git-rebuild-v2-*.vercel.app`) in Render Staging `CORS_ORIGINS` — or schedule adding `CORS_ORIGIN_REGEX` in Phase 1 of `rebuild-v2` so dynamic per-commit preview URLs also work.
- [ ] Confirm staging `DATABASE_URL` comes strictly from the new Neon branch `rebuild-v2-staging` (not production).
- [ ] Confirm staging `MONGODB_DB_NAME` is `"shramii_voice_agent_staging"` (not the production DB name).
- [ ] Set **both** `LANGSMITH_PROJECT` and `LANGCHAIN_PROJECT` to `"shramii-voice-ai-staging"` on Render Staging.
- [ ] Do not commit or push until you approve these corrections.
