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

**Owner directive (strict, 2 Dec 2026):** Al-Narjis has no fixed design rules. There are no approved or fixed brand colours (do not treat `#FF5A36` or any other hex as an official or approved colour), no requirement to use a single geometric shape, and no frozen code except that the main production site remains **https://alnarjisai.com**. The team must keep adapting to every new lawful and secure development, keep improving its skills and creativity while working, and aim for the highest quality in implementation, execution and output, keeping up with what is newest and secure in the world and on the web.

**توجيه المالك (صارم وبأمر منه):** لا ألوان ثابتة، لا اقتصار على شكل هندسي واحد، لا كود ثابت غير أن الموقع الرئيسي يبقى alnarjisai.com. المطلوب مواكبة كل تطور نظامي وآمن، وتطوير المهارات والإبداع أثناء العمل، وأعلى جودة في التطبيق والتنفيذ والإخراج.

`docs/design-system.md` and the live CSS describe the site as it is today, not a frozen brand law. Do not change CSS, templates, or visual-enforcement tests in a docs-only change. Visual evolution happens in a separate owner-approved PR and may update tokens, CSS, and tests together.

- The live public CSS currently uses black, white, and orange `#FF5A36` (tokens in `src/web/static/css/narjis.css`). That is the present implementation, not an approved palette.
- The owner console is currently the dark counterpart (`narjis-dark-admin.css`).
- The live site currently uses **Cairo**. `Tajawal`, `Almarai`, `Manrope` and the previous IBM Plex/Inter pairing are retired on the current pages, unless a later owner-approved visual PR changes typography.
- Layout currently uses an 8pt grid and soft card radii; conversation surfaces currently use `--r-bubble: 20px` with one `8px` corner. These are present implementation notes, not a mandate to keep a single geometry.
- The paper plane and the brand disc come from `src/web/templates/partials/_telegram_mark.html` (`tg_plane`, `tg_plane_cls`, `tg_badge`). The disc takes its colour from `var(--green)`, never a hard-coded hex, and never an icon-font glyph.
- Department role icons live in `src/web/templates/partials/_role_icon.html` with their animation in `src/web/static/css/narjis-role-icons.css`. Every path carries `pathLength="1"` so one draw-on animation works for any geometry. The Jinja `ROLE_ICONS` map and the client's `ROLE_ICONS`/`DEPT_EN` maps in `landing.html` must list the same departments as `src/services/catalog.py`.
- All motion honours `prefers-reduced-motion: reduce`.
- `tests/test_design_system.py` currently encodes the live implementation. It is not a forever brand law. If you change visuals, update CSS and tests together in an owner-approved PR; do not "fix" the CSS solely to preserve a frozen colour or shape.
## Front-end rules

- Arabic-first, RTL. All public copy is Arabic; keep it professional and consistent.
- **Public contact is the live voice agent at `/voice` (the owner's published xAI Voice Agent), plus the company email `AlNarjisai@gmail.com`.** `XAI_API_KEY` stays on the server; the page uses a short-lived client secret. `XAI_VOICE_AGENT_ID` is that agent's id from console.x.ai → Voice Agents. Work is still delivered by email. The generic on-site chat widget stays removed (do not bring back `openAssistant`/`siteAssistant`). **Exception by owner decision (Nov 2026):** the homepage CEO concierge (`#ngConcierge`, `static/js/narjis-ceo-concierge.js`) greets the visitor in the hero, asks three questions, shows an initial offer from the real `/api/ceo/consult` result, and stays docked (`#ngcDock`) until the visitor subscribes or continues on WhatsApp. It never invents prices: everything on the offer comes from the API response. Public WhatsApp contact is `https://wa.me/966540799266` (0540799266), available on the landing, contact and voice pages by the owner’s request. Do not publish the former number or Telegram as public contact. Avoid adding telephone links to public templates. The Telegram bot and the WhatsApp Cloud API remain owner-enabled product channels: keep their routes live but never assume they are the public contact path; `/webhooks/whatsapp/health` reports `configured/connected` without leaking secrets. Historical lead records and verified third-party contact sheets are data, not UI, and keep whatever they say. The operator legal identity, Ahmed Abdullah Al-Zahrani, FL-272182297, stays.
- New pages must include: a link to the live voice agent, the company email, a working mobile CTA, and matching `privacy.html` / `data_deletion.html` policy text. Public WhatsApp contact belongs on the landing, contact and voice pages, and on the four Arabic sector pages under /ar/solutions/.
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

## قواعد مصنع التطوير والتجهيز السحابي — النرجس

- الموقع الرسمي الوحيد https://alnarjisai.com وواتساب 0540799266 عبر https://wa.me/966540799266. يُمنع ذكر النطاق السابق أو إبقاؤه في أي ملف أو قالب أو رابط.
- يُمنع اعتماد الأسود أو البرتقالي لونًا افتراضيًا للنرجس.
- تُحظر عبارتا «مجاناً» و«تجربة مجانية» والخصومات والأرقام الوهمية وشهادات العملاء الوهمية في العروض والديمو.
- لا تحصر العرض في خدمة واحدة. طابق نشاط كل عميل مع أنسب الوكلاء من بين وكلاء النرجس الـ 39 في `src/services/catalog.py`.
- صمّم كل عرض وديمو بهوية مشروع العميل وألوانه وبجودة قوالب WPS Office الاحترافية، مع غلاف بارز وتخطيط نظيف وبطاقات منظمة وخطوط عربية متقنة واتجاه RTL.
- لا تعدّل الأسعار أو منطق الدفع أو تصميم الصفحة الرئيسية للموقع الرسمي إلا بطلب صريح.
- لا تكتب المفاتيح السرية في الكود ولا تطبعها أو تسجلها.
- أنشئ فرعًا جديدًا لكل مهمة. يُمنع الدفع المباشر إلى `main`. شغّل `python -m pytest` كاملًا بعد كل تعديل وافتح Pull Request فقط بعد نجاح الاختبارات.
