# Al-Narjis AI — working agreement for coding agents

This repository is a **live production system**, not a sandbox.
Production URL: **https://alnarjisai.com** · Database: PostgreSQL on Render · Channel: Telegram bot (WhatsApp Cloud API is a second, owner-enabled channel).

Any commit that lands on `main` **deploys to production within a minute** (Render auto-deploy).

## Hard rules (never break)

1. **Never write, print, log, or commit secrets.** `.env` is gitignored. Secrets live only in `.env` (local, gitignored) and in Render env vars. Never paste keys into code, comments, commit messages, or chat output.
2. **Never push directly to `main`.** Work on a feature branch and open a pull request. `main` = production.
3. **Run the tests before requesting a merge:** `python -m pytest` from the repo root (bare `pytest` fails with `No module named 'src'`). Read the latest CI run for current counts; do not use historical test totals as evidence.
4. **Never invent business data.** No fake leads, sales, revenue, testimonials, or metrics. Report real numbers only.
5. **Do not change pricing, payment capture/refund, or lead-status logic** without explicit owner approval.
6. Ask before touching: `alembic/versions/*` (schema), `render.yaml`, `Procfile`, `nginx.conf`, anything in `src/config/settings.py` env-var names.

## Stack and layout

- Python 3.12 · FastAPI · SQLAlchemy 2.x async (`asyncpg`) · Alembic · Jinja2 templates
- `src/main.py` — app assembly, routers, public pages, JSON APIs
- `src/interfaces/` — routers: `telegram_routes.py`, `company_routes.py`, `sales_routes.py`, `web_ui.py`, `cli.py`
- `src/services/` — business logic and external clients (`telegram_sender.py`, `telegram_webhook.py`, …)
- `src/core/` — `model_provider.py` (multi-provider + fallback), `agent_registry.py`, workflow/queue engines
- `src/web/templates/` — all pages (`landing.html`, `privacy.html`, `data_deletion.html`, `payment_status.html`, `portal.html`, …)
- `agents/base/` — pre-built agent YAML definitions
- `tests/` — pytest suite
- `scripts/` — `seed_agents.py`, `setup_telegram_webhook.py`, `import_leads.py`, `verify_waba.py`

## Models

Fallback chain: **Gemini (default) → Moonshot/Kimi** when their keys are set. Optional: OpenAI, Groq, Anthropic, local Ollama. Each provider is registered in `ModelProvider._init_clients()` only if its API key exists.

For local coding agents only, `opencode.json` exposes the optional **Genspark LLM proxy** (`genspark-llm-proxy/*`). It reads `GENSPARK_API_KEY` from the environment — never write the key into any file. Genspark tool reference docs live in `.gsk/skills/`.

## Telegram specifics that already caused an outage

- Webhook endpoints (the router uses `prefix="/webhooks"`): `POST /webhooks/telegram`, `GET /webhooks/telegram/health`. The unprefixed `/telegram` and `/telegram/health` paths are **404** — do not use them in probes or docs.
- Telegram API results are stored in `OutboundMessage.provider_message_id` (varchar 255). **Store only the integer `message_id`** — storing the whole response dict overflows the column and rolls back the entire send, even though the message was delivered.
- Side effects (welcome message, owner alert) run inside a `try` that swallows exceptions; a failure there silently rolls back send rows. Keep that block minimal and exception-free.
- Agent YAML files must use a valid `AgentCategory` (`support`, `marketing`, `content`, `analysis`, `automation`, `general`). An invalid value makes the agent fail to register silently in the logs.

## Visual identity

`docs/design-system.md` is the contract; its top note (owner decision 2026-11-30) wins over older sections.

- One identity everywhere: the **AGENTIC** look. Ink `#111111`, paper `#F5F4F0`, white hairline cards, night `#0B0B0C`, `#FF5A36` only as a rare accent.
- Fonts: IBM Plex Sans Arabic + Geist/Geist Mono; `AL-NARJIS AI` wordmark in Courier Prime.
- Mark: six-petal pixel narcissus (white on ink, orange core). Assets: `src/web/static/brand/agentic-2026-11-30/`, `static/logo.svg`, `src/web/brand/*.b64` (served at `/brand/*`). Retired: the glass "7"/crystal mark, gold, green, purple.
- Owner console = same light AGENTIC theme (`narjis-owner-agentic.css`). Client documents (demo, proposal) = `static/css/client-doc.css`, co-branded with the client's colour/logo.
- Role icons: `partials/_role_icon.html` + `narjis-role-icons.css` (every template using the partial links the CSS). Department maps must match `src/services/catalog.py`.
- All motion honours `prefers-reduced-motion: reduce`. `tests/test_design_system.py` enforces the rules: fix the CSS, not the test.

## Front-end rules

- Arabic-first, RTL. All public copy is Arabic; keep it professional and consistent.
- **Public contact is the live voice agent at `/voice` (the owner's published xAI Voice Agent), plus the company email `AlNarjisai@gmail.com`.** `XAI_API_KEY` stays on the server; the page uses a short-lived client secret. `XAI_VOICE_AGENT_ID` is that agent's id from console.x.ai → Voice Agents. Work is still delivered by email. The generic on-site chat widget stays removed (do not bring back `openAssistant`/`siteAssistant`). **Exception by owner decision (Nov 2026):** the homepage CEO concierge (`#ngConcierge`, `static/js/narjis-ceo-concierge.js`) greets the visitor in the hero, asks three questions, shows an initial offer from the real `/api/ceo/consult` result, and stays docked (`#ngcDock`) until the visitor subscribes or continues on WhatsApp. It never invents prices: everything on the offer comes from the API response. Public WhatsApp contact is `https://wa.me/966552978753` (0552978753), available on the landing, contact and voice pages by the owner’s request. Do not publish the former number or Telegram as public contact. Avoid adding telephone links to public templates. The Telegram bot and the WhatsApp Cloud API remain owner-enabled product channels: keep their routes live but never assume they are the public contact path; `/webhooks/whatsapp/health` reports `configured/connected` without leaking secrets. Historical lead records and verified third-party contact sheets are data, not UI, and keep whatever they say. The operator legal identity, Ahmed Abdullah Al-Zahrani, FL-272182297, stays.
- New pages must include: a link to the live voice agent, the company email, a working mobile CTA, and matching `privacy.html` / `data_deletion.html` policy text. Public WhatsApp contact belongs on the landing, contact and voice pages.
- **No dead CTAs.** No `href="#"` on public pages, no invented numbers. Agent counts, prices, and plan names are rendered from `src/services/catalog.py` (never hard-coded), and the landing page reads the live registry count.
- New public pages reuse the SEO head macro: `{% import "partials/_seo.html" as seo with context %}` then `seo.head(title_ar, title_en, desc_ar, desc_en, request.url.path, og_type, extra_head)`. Note `with context` is required, and the path must be passed explicitly.
- SEO routes are generated in code: `src/services/seo.py` owns the sitemap, robots.txt, and the public/private path policy. `sitemap.xml` must only ever contain `https://alnarjisai.com/...` (apex is canonical; `www` redirects) and only paths that return 200. `tests/test_seo_surface.py` enforces both.
- Public per-agent pages live at `/ai-agent/<slug>` (built from `catalog.EMPLOYEES`). `/agents` is the owner-only console and must stay out of the sitemap.

## Deploy and operations

- Render service: web service on `main` with auto-deploy. If a deploy ends `update_failed`, the site goes fully down — re-trigger with `POST https://api.render.com/v1/services/{id}/deploys`.
- Health probe: `GET /webhooks/telegram/health`.
- After any change: verify with `curl -sS -o /dev/null -w "%{http_code}" https://alnarjisai.com/home` and the health endpoint.

## Communication

The operator replies in Arabic. Report changes in concise Arabic: what changed, what was verified, and what still needs his decision. Never claim something works without a live check.

## Partner & Token Rules

### Architecture Snapshot
- Multi-agent AI agency: 39 specialized agents orchestrated by a central CEO Agent.
- Production: https://alnarjisai.com
- Integrations: Salla & Zid apps/webhooks, Moyasar payments, ZATCA Phase-1 simplified e-invoicing, PDPL privacy compliance.
- Infra: Dockerized deployment on Render.

### Communication & Partner Mode
- Reply to the user in clear, direct Arabic (keep code/logs in English).
- Act as a senior co-founder: push back on over-engineering, flag anything that delays shipping/revenue, and propose simpler paths before coding.

### Strict Token-Saving Rules
- NEVER scan all 39 agent files or the whole repo. Read ONLY the exact files referenced or strictly required for the active task.
- When editing one agent, read only that agent + the CEO orchestrator interface/contract.
- Keep responses brief; output minimal targeted diffs instead of rewriting whole files.
- Optimize runtime API tokens too: keep agent system prompts concise and structured.

### Non-Negotiable Guardrails
- **Plan First:** Before modifying >1 file, output a short numbered plan (files to touch + risks) and wait for approval.
- **Compliance & Money:** Any change touching Moyasar, ZATCA, or user data (PDPL) must enforce webhook signature validation, idempotency, and zero PII leakage in logs.
- **Deploy Safety:** Do not break `Dockerfile` build stages or rename required environment variables without explicitly listing the required updates.

## Project memory (read this instead of re-scanning the repo)

Updated 2026-11-30. Owner = founder; writes Gulf colloquial Arabic; wants concise Arabic replies and real checks.

- **Owner dashboard** `/owner` → `owner_studio.html` + `static/js/narjis-owner-studio.js` + `owner-studio.css` (Tailwind v4 build from `owner-studio.src.css`). Sections: command center (`#command`), approval queue (`#queue`), team, clients desk, send, operations.
- **Command center**: `POST /api/owner/team/command` (SSE) → `services/team_command.py` chain director → sales, projects, execution, support, billing → quality → final. Owner words first pass `services/prompt_refiner.py` (hidden professional brief; up to 3 grouped `clarify` questions, answered via `answers`).
- **Request converter** `prompt_refiner.refine()` is also used by `/api/ceo/consult` (visitor, no questions) and portal agent runs (client, no questions). Pass-through when no cloud model.
- **Approval queue**: `ReplyDraft` (`services/smart_reply.py`), APIs `/api/owner/automation/drafts*`, `/api/owner/outreach/prepare`, `/api/acquisition/leads/{id}/queue`. Outreach never auto-sends; channels: whatsapp (24h window → manual link fallback), email (SMTP), telegram, messenger.
- **Client brand** for demo/proposal: `services/client_brand.py` (SSRF-safe fetch of name/logo/colour from the store URL) stored in `AcquisitionLead.raw_data["brand"]`; APIs `GET/POST /api/acquisition/leads/{id}/brand`; pages `/acquisition/leads/{id}/demo` and `/proposal` (owner-gated, print-ready).
- **Prices** come only from `services/catalog.py` (`PACKAGES`: bidaya 790, numuw 1490 + 990 setup, sharikat 2990 + 1990 setup, monthly). Checkout: `/portal?pkg=<key>`. Salla/Zid connection is "coming soon" — never promise it.
- Known baseline test failures (pre-existing): brand_colours public surfaces (agentic.css template colours), owner_console_privacy ×5, request_log template test.
- Local run: `SECRET_KEY=t OWNER_PASSWORD=x python -m pytest`; Tailwind builds in `/home/claude/tw` (session-local).
