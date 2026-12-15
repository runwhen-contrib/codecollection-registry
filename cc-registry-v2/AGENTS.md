# AGENTS.md — RunWhen Skills Registry v2

Instructions for AI coding agents working in this codebase.

Note: the directory name (`cc-registry-v2`) and GitHub repo (`codecollection-registry`) retain the legacy "codecollection" identifier for path/URL stability. The product itself is now branded **RunWhen Skills Registry**.

---

## Project Overview

The RunWhen Skills Registry is a public-facing web app for browsing, searching, and configuring RunWhen automation (Skills, formerly "CodeBundles"). It consists of 8 Docker services:

| Service | Stack | Port | Purpose |
|---------|-------|------|---------|
| `frontend` | React 19 + TypeScript + MUI v7 | 3000 | SPA served by nginx (prod) or dev server (local) |
| `backend` | FastAPI + SQLAlchemy 2.0 | 8001 | REST API under `/api/v1/` |
| `mcp-server` | FastAPI | 8000 | MCP protocol HTTP server for AI tool integration |
| `worker` | Celery (same image as backend) | — | Background task processing |
| `scheduler` | Celery Beat | — | Scheduled task execution |
| `database` | PostgreSQL 15 + pgvector | 5432 | Primary data store |
| `redis` | Redis 7 | 6379 | Celery broker and cache |
| `flower` | Flower | 5555 | Celery monitoring UI |

---

## Terminology

The codecollection-registry uses **two parallel vocabularies**: a new user-facing vocabulary that aligns with industry/agent terminology, and a legacy internal vocabulary that remains in source code, JSON `type` enums, DB columns, MCP tool function names, and API paths. **All display surfaces — UI, MCP markdown output, chat replies, docs, GitHub issue templates — should use the new vocabulary.** Internal identifiers stay byte-identical for backward compatibility with existing integrations (workspace platform, MCP clients, runner, external scripts), **except the CodeCollection layer, which is now renamed to Plugin** (class `Plugin`, tables `plugins` / `plugin_versions` / `plugin_metrics` / `vector_plugins`, column `plugin_id`, paths `/api/v1/plugins*`). The old `codecollection*` names are kept as deprecated aliases for one release.

### Vocabulary mapping (2026)

| Internal name | New display name | Behavioral definition |
|---|---|---|
| `Task` (registry concept) | **Task** | Any invocable unit; every Task is either a Runbook or a Monitor. |
| `CodeBundle` | **Skill** | Reusable, parameterizable package containing one or more Tasks. Lives in the registry. Vars and secrets are unresolved placeholders. |
| (no internal equivalent — runtime concept) | **Runtime Skill** | The runtime instantiation of a Skill inside a workspace, with vars/secrets materialized against real infrastructure. The registry itself never holds runtime Skills — only the registry-side Skill. "Skill" is also used colloquially as the umbrella word in user-facing page titles (e.g. "All Skills") because it reads naturally and aligns with Anthropic Agent Skills / industry usage. |
| `SLI` (`type: "SLI"`) | **Monitor** | A Task that runs on a schedule, continuously, in the background. Emits a 0–1 numeric value. |
| `TaskSet` (`type: "TaskSet"`) | **Runbook** | A Task that is invoked on demand in response to an event or request. Emits structured findings with next-steps. |
| `Plugin` (`plugins` tables, `plugin_id`, `/api/v1/plugins*`) | **Plugin** | Git-repo-level grouping of Skills. Renamed from `CodeCollection`; the old names remain as aliases for one release. |

Tagline (for chat/docs/intro copy): *"A Skill packages Tasks. Monitors are Tasks that run themselves on a schedule. Runbooks are Tasks that run on demand."*

#### Skill vs runtime Skill — when to use which

- Use **Skill** when referring to the registry-side artifact: search results, browse pages, "request a new Skill" copy, GitHub issue templates, OpenAPI descriptions, MCP markdown output that describes what the registry holds.
- Use **runtime Skill** when referring to the workspace artifact, or use **Skill** as the colloquial umbrella term in short page titles (e.g. "All Skills"). When in doubt in long-form copy, prefer **Skill** for the registry-side artifact.

### Where each vocabulary applies

| Surface | Vocabulary | Notes |
|---|---|---|
| React UI labels, page titles, badges, tabs, hero copy | **NEW** | Routed through `frontend/src/lib/terminology.ts` |
| MCP server markdown output (`get_codebundle_details`, `find_codebundle`, etc.) | **NEW** | Strings are user-facing in chat clients |
| Chat system prompt + LLM-generated replies | **NEW** (with legacy aliases) | System prompt teaches both vocabularies so legacy queries still resolve |
| GitHub issue templates (`codebundle-wanted.yaml`) user-facing copy | **NEW** | "Request a Skill" |
| Docs (`AGENTS.md`, `ARCHITECTURE.md`, `MCP_WORKFLOW.md`, `sources.yaml`, indexed glossaries) | **NEW** (with parenthetical legacy term on first mention) | Feeds chat indexing |
| OpenAPI summaries/descriptions | **NEW** (with parenthetical legacy term) | Plugin paths are canonical; legacy `/registry/collections*` and `/catalog/codecollections*` paths documented as deprecated |
| **MCP tool function names** (`find_codebundle`, `list_codebundles`, `search_codebundles`, `get_codebundle_details`, `request_codebundle`) | **LEGACY** | External AI integrations depend on these identifiers |
| **Plugin API paths** (`/api/v1/plugins*`, `/api/v1/catalog/plugins*`, `/api/v1/admin/plugins*`) | **CANONICAL** | Legacy `/api/v1/registry/collections*`, `/api/v1/collections*`, `/api/v1/catalog/codecollections*`, `/api/v1/admin/collections*` are kept as aliases and return a `Deprecation: true` header for one release |
| **Skill/Task API paths** (`/api/v1/codebundles`, `/api/v1/registry/tasks`, `/collections/{slug}/codebundles/{slug}`) | **LEGACY** | Client compatibility |
| **Plugin DB tables/columns** (`plugins`, `plugin_versions`, `plugin_metrics`, `vector_plugins`, `plugin_id`) | **CANONICAL** | Renamed from `codecollections` / `codecollection_versions` / `codecollection_metrics` / `vector_codecollections` / `codecollection_id` by alembic migration 005 |
| **Skill/Task DB tables/columns** (`codebundles`, `vector_codebundles`, `tasks`, `slis`, `task_count`, `sli_count`, `task_index`, `sli_path`) | **LEGACY** | Schema stability; not renamed in this pass |
| **JSON `type` enum values** (`"TaskSet"`, `"SLI"`, `"CodeBundle"`) | **LEGACY** | Frontend `TYPE_LABELS` maps these to display names at render time |
| TypeScript interface names, legacy route paths | **LEGACY** | Internal-only |

### Other unchanged terms

- **RunWhen Platform** — the orchestration platform (not "RunWhen Core")
- **Workspace Chat** — the AI chat feature (not "AI Chat" or "Eager Edgar Chat")
- **Support Tags** — metadata tags on Skills (e.g., `kubernetes`, `aws`, `azure`)
- **Data Tags** — per-Task data classification tags (`data:config`, `data:logs-regexp`, etc.)

---

## File Structure

```
cc-registry-v2/
├── frontend/src/
│   ├── pages/           # Route-level components
│   ├── components/      # Shared components (Header, Footer, etc.)
│   ├── contexts/        # React Context providers (Auth, Cart, Theme)
│   ├── services/api.ts  # Centralized Axios API client
│   ├── theme.ts         # MUI theme (light/dark)
│   └── index.tsx        # App entry point
├── backend/
│   ├── app/
│   │   ├── routers/     # FastAPI route handlers
│   │   ├── models/      # SQLAlchemy ORM models
│   │   ├── services/    # Business logic layer
│   │   ├── tasks/       # Celery task definitions
│   │   ├── core/        # Config (Pydantic), database setup
│   │   └── main.py      # FastAPI app initialization
│   ├── alembic/         # Database migrations
│   └── requirements.txt
├── k8s/                 # Kubernetes manifests
├── docs/                # ALL documentation goes here
├── docker-compose.yml
└── Taskfile.yml         # Dev workflow commands
```

---

## Development Workflow

### Local Dev (Docker Compose)

```bash
task start              # Build and start everything
task stop               # Stop all services
task dev                # Start db + redis + backend + frontend only
task logs               # Tail all logs
task health             # Health check all services
```

### Rebuilding After Code Changes

```bash
# Source code changes → REBUILD (restart does NOT pick up changes)
docker-compose up -d --build frontend
docker-compose up -d --build backend

# Environment variable changes → FORCE RECREATE
docker-compose up -d --force-recreate backend

# Config-only restart
docker-compose restart backend
```

### Environment

- Secrets file: `az.secret` (not committed), format: `export VAR=value`
- Must be in `env_file` for worker AND scheduler (not just backend)
- Admin login (local): `dev@example.com` / `password`

---

## Backend Conventions (Python)

### FastAPI Routers

- All routes under `/api/v1/` prefix
- Use `async def` for handlers
- Inject DB: `db: Session = Depends(get_db)`
- Admin routes: add `Depends(get_current_user)` + role check
- Register new routers in `backend/app/main.py`

### SQLAlchemy Models

- Define in `backend/app/models/`, import in `__init__.py`
- Use JSONB columns for flexible data (tags, metadata)
- Always include `created_at` and `updated_at`

### Celery Tasks

- Define in `backend/app/tasks/`, register in `celery_app.py`
- Chained tasks MUST have `previous_result=None` as first parameter
- Never run long operations in request handlers — offload to Celery

### Alembic Migrations

- Guard ALTER TABLE with `IF NOT EXISTS` for idempotency
- `run_migrations.py` calls `Base.metadata.create_all()` before Alembic for fresh DBs
- Test migrations against both fresh and existing databases

### Configuration

- Pydantic `BaseSettings` in `app/core/config.py`
- DB: either `DATABASE_URL` or individual `DB_HOST/PORT/USER/PASSWORD/NAME`
- Redis: either `REDIS_URL` or Sentinel (`REDIS_SENTINEL_HOSTS/MASTER`)
- AI: `AI_SERVICE_PROVIDER=azure-openai` + `AZURE_OPENAI_*` env vars
- Plugin sources: repo-root `plugins.yaml` (baked to `/app/plugins.yaml`,
  override with `PLUGIN_SOURCES_FILE`), loaded by
  `app/core/plugin_sources.py`. `plugin_sources:` lists one entry per git
  repo; `discover: auto` walks `plugins/*/plugin.yaml`, and `overrides:`
  (keyed by plugin slug) adjusts a single plugin (visibility, name,
  description, image, pinned ref). The legacy `codecollections.yaml`
  `codecollections:` key is still read for one release.

---

## Frontend Conventions (React + TypeScript)

### Theme & Design Tokens

Registry theme is aligned with RunWhen docs (`/workspaces/docs` Starlight custom.css). Use theme tokens; do not hardcode colors.

| Token | Light | Dark | Usage |
|-------|-------|------|-------|
| `primary.main` | `#2F80ED` | `#2F80ED` | Interactive elements, links, header/footer |
| `text.primary` | `#1a202c` | `#e2e8f0` | Headings, body text |
| `text.secondary` | `#4a5568` | `#94a3b8` | Descriptions, metadata |
| `background.paper` | `#ffffff` | `#1e293b` | Cards, surfaces |
| `background.default` | `#ffffff` | `#0f172a` | Page background |
| `divider` | `#e2e8f0` | `rgba(255,255,255,0.12)` | Borders, separators |
| `action.hover` | — | — | Hover/zebra backgrounds |

**Rules:**
- Always use theme tokens — never hardcode `#fff`, `#000`, `#666`, `#ddd`
- Font family: **Inter** (aligned with RunWhen docs; load via Google Fonts in `index.html`)
- Font weight: `400` body, `500` emphasis, `600` headings/buttons — never `700` or `'bold'`
- Font size grid: `0.75rem` (12px), `0.8125rem` (13px), `0.875rem` (14px), `0.9375rem` (15px), `1rem` (16px) — no sizes below 12px
- Border radius: buttons/chips `6px`, cards `8px` (docs `--rw-radius-sm` / `--rw-radius-md`)
- Chip min height: `24px`, row min height: `40px`
- Dark mode is supported via `ThemeContext` — test both modes

### State Management

- React Context only — `AuthContext`, `CartContext`, `ThemeContext`
- `useThemeMode()` for dark/light toggle
- `useCart()` for codebundle selection
- No Redux, Zustand, or other state libraries

### API Calls

- All through `services/api.ts` — single Axios instance with interceptors
- Base URL: `http://localhost:8001/api/v1` (env-configurable via `REACT_APP_API_URL`)
- Auth token auto-attached for `/admin` and `/tasks` routes
- Add new endpoints as methods on the `apiService` export

### Component Patterns

- Functional components only
- Pages in `pages/`, shared UI in `components/`
- Admin routes: wrap with `<ProtectedRoute requiredRole="admin">`
- Loading: `<CircularProgress />` centered; Error: `<Alert severity="error">`

### Home Page (Exception)

`Home.tsx` is a marketing/landing page. It intentionally uses branded gradients, large typography, rgba overlays, and custom animations. Do not "normalize" it to match the app design system.

---

## Kubernetes Conventions

### Namespace & Infrastructure

- All resources in `registry-test` namespace
- Database: Zalando Postgres Operator (Spilo) — secret: `registry-user.registry-db.credentials.postgresql.acid.zalan.do`
- Redis: Sentinel at `redis-sentinel:26379`, master `mymaster`, password from `redis-sentinel` secret
- AI credentials: `azure-openai-credentials` secret via `envFrom`

### Container Images

- Registry: `us-docker.pkg.dev/runwhen-nonprod-shared/public-images/`
- Images: `cc-registry-v2-backend:latest`, `cc-registry-v2-frontend:latest`

### Security

All containers: `runAsNonRoot: true`, `runAsUser: 1000`, drop all capabilities.

---

## Documentation Policy

- ALL docs go in `docs/` — never create `.md` files in project root (except this file)
- Update existing docs, don't create duplicates
- No temporary files (`*-FIX.md`, `*-SUMMARY.md`, `*-UPDATE.md`)
- Descriptive names: `MCP_INDEXING.md` not `MCP-INDEXING-GUIDE-FIX-V2.md`

---

## Do NOT

1. Create markdown files outside `docs/` (except `AGENTS.md` and `README.md`)
2. Use `docker-compose restart` after code changes (use `up -d --build`)
3. Commit `az.secret` or credential files
4. Run database operations in HTTP request handlers (use Celery)
5. Show raw database IDs in the UI (use slugs)
6. Use emoji in code or docs unless explicitly requested
7. "Fix" `Home.tsx` to match the app design system — it's intentionally different
