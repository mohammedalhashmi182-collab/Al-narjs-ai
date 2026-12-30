from __future__ import annotations

import asyncio
import hmac
import os
import re
from functools import lru_cache
from pathlib import Path
import time
from contextlib import asynccontextmanager
from typing import Literal, Optional
from urllib.parse import quote, urlsplit
from uuid import UUID

from fastapi import BackgroundTasks, FastAPI, Depends, HTTPException, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.exception_handlers import http_exception_handler

from src.config.settings import get_settings, settings
from src.version import __version__ as APP_VERSION
from src.utils.logger import configure_logging, get_logger
from src.utils.rate_limit import (
    rate_limit_team_run,
    rate_limit_consult,
    rate_limit_ticket,
    rate_limit_login,
    rate_limit_transfer_report,
)
from src.db.session import close_db, ensure_pgvector, get_session_factory, init_db

configure_logging(settings.log_level, settings.log_json)

logger = get_logger(__name__)

_PULSE_TTL_SECONDS = 30.0


def _log_database_target() -> None:
    """Say out loud, at boot, where the data actually lives.

    Production ran for weeks on ``sqlite+aiosqlite:///ai_agent_system.db`` inside
    the container. The file is on the container's ephemeral filesystem, so every
    deploy and every restart silently destroyed every lead, client project and
    payment. Nothing failed, nothing warned: the site answered 200 the whole time,
    and three test payments created an hour apart were each gone after the next
    deploy.

    The check below changes no behaviour. It exists so the next occurrence is
    visible in the boot log instead of being discovered the way this one was.
    The database URL is never logged -- only the dialect and the target kind.
    """
    from src.db.session import engine

    dialect = engine.dialect.name
    database = str(engine.url.database or "")

    if dialect != "sqlite":
        logger.info("Database dialect: %s (persistent target)", dialect)
        return

    if database in ("", ":memory:"):
        logger.info("Database is SQLite in-memory: expected for tests and local runs.")
        return

    logger.warning(
        "Database is the SQLite file %s. Fine locally, unsafe on Render: the "
        "container filesystem is ephemeral, so every deploy and restart deletes "
        "all data. Point DATABASE_URL at a persistent store before taking real "
        "leads.",
        database,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    from src.services.my_team_runner import running as run_owner_team

    team_preview = settings.owner_team_preview
    if team_preview and settings.environment.lower() == "production":
        raise RuntimeError("OWNER_TEAM_PREVIEW requires an isolated non-production environment")
    # Public pages (blog, services, sitemap) are rendered from code, so a
    # database outage must not stop the site from starting. Schema setup is
    # retried by the next restart once the database answers again.
    try:
        await init_db()
    except Exception:  # noqa: BLE001 - keep public pages available
        logger.exception("Database unavailable at startup; continuing without schema setup")
    await ensure_pgvector()  # RAG: pgvector when available, else in-process cosine
    _log_database_target()
    session_factory = await get_session_factory()

    from src.core.agent_registry import AgentRegistry
    from src.core.model_provider import ModelProvider
    from src.core.prompt_engine import PromptEngine
    from src.core.context_manager import ContextManager
    from src.core.state_manager import StateManager
    from src.automation.workflow_engine import WorkflowEngine
    from src.automation.queue_worker import QueueWorker
    from src.automation.scheduler import AgentScheduler
    from src.automation.trigger_engine import TriggerEngine
    from src.automation.ceo_engine import CompanyBrain

    agent_registry = AgentRegistry(session_factory)
    # Fast startup: agents are served from YAML immediately; the DB upsert
    # (~35 agents, serialized) runs in the background so the port binds
    # quickly. Set SYNC_AGENTS_BLOCKING=true to restore the old behaviour.
    await agent_registry.prime_cache_from_yaml()
    from src.db.session import engine as _engine

    # SQLite (local/tests) keeps the blocking sync: its single-writer file lock
    # plus APScheduler's synchronous jobstore would deadlock the event loop.
    background_sync = _engine.dialect.name != "sqlite" and os.getenv(
        "SYNC_AGENTS_BLOCKING", "false").strip().lower() not in ("1", "true", "yes")
    # Pytest creates many TestClient lifespans in one process. Re-upserting all
    # ~35 YAML agents into SQLite on every fixture is unnecessary (the cache is
    # already authoritative) and can leave aiosqlite startup waiting behind
    # repeated writer work. Production and ordinary local startup are unchanged.
    test_sqlite_fast_start = _engine.dialect.name == "sqlite" and bool(
        os.getenv("PYTEST_CURRENT_TEST")
    )
    if not background_sync and not test_sqlite_fast_start and not team_preview:
        await agent_registry.sync_base_agents()

    model_provider = ModelProvider(settings)
    prompt_engine = PromptEngine()
    context_manager = ContextManager()
    state_manager = StateManager(session_factory)
    workflow_engine = WorkflowEngine(agent_registry, model_provider, state_manager, context_manager)
    queue_worker = QueueWorker(agent_registry, model_provider, state_manager, concurrency=settings.queue_worker_concurrency)
    scheduler = AgentScheduler(session_factory)
    trigger_engine = TriggerEngine(session_factory)
    company_brain = CompanyBrain(session_factory)

    from src.core.architecture.registry.agent_catalog import AgentCatalog
    from src.core.architecture.router.dynamic_router import DynamicRouter
    from src.core.architecture.validation.self_correction import OutputValidator, SelfCorrectionLoop

    agent_catalog = AgentCatalog()
    agent_catalog.load_dir()
    await agent_catalog.sync_from_registry(agent_registry)
    dynamic_router = DynamicRouter(agent_catalog, model_provider)
    self_correction_loop = SelfCorrectionLoop(
        dynamic_router, OutputValidator(), max_corrections=2
    )

    app.state.agent_registry = agent_registry
    app.state.model_provider = model_provider
    app.state.prompt_engine = prompt_engine
    app.state.context_manager = context_manager
    app.state.state_manager = state_manager
    app.state.workflow_engine = workflow_engine
    app.state.queue_worker = queue_worker
    app.state.scheduler = scheduler
    app.state.trigger_engine = trigger_engine
    app.state.company_brain = company_brain
    app.state.session_factory = session_factory
    app.state.agent_catalog = agent_catalog
    app.state.dynamic_router = dynamic_router
    app.state.self_correction = self_correction_loop

    if team_preview:
        # Only the internal team consumes jobs in the isolated review service.
        try:
            async with run_owner_team(session_factory):
                yield
        finally:
            await close_db()
        return

    # Fast boot (Postgres): the scheduler starts empty and its ~25 DB-backed
    # jobs are registered in the background after the port binds. SQLite
    # (local/tests) keeps the blocking path (single-writer file lock).
    scheduler.offload_jobstore = background_sync
    try:
        await scheduler.start(load_schedules=not background_sync)
    except Exception:  # noqa: BLE001 - keep public pages available
        logger.exception("Scheduler could not start; continuing without it")
    try:
        await trigger_engine.start()
    except Exception:  # noqa: BLE001 - keep public pages available
        logger.exception("Trigger engine could not start; continuing without it")
    await queue_worker.start()

    async def _register_scheduler_jobs(threaded: bool) -> None:
        started = time.monotonic()
        if threaded:
            await scheduler._load_schedules_from_db(threaded=True)
        steps = []
        from src.automation.ceo_engine import ensure_company_loops
        steps.append(ensure_company_loops)
        from src.services.renewals import ensure_renewal_schedule
        steps.append(ensure_renewal_schedule)
        from src.services.lead_pipeline import ensure_followup_schedule
        steps.append(ensure_followup_schedule)
        from src.services.ops_monitor import ensure_uptime_schedule
        steps.append(ensure_uptime_schedule)
        from src.services.weekly_reports import ensure_schedule as ensure_weekly_report_schedule
        steps.append(ensure_weekly_report_schedule)
        from src.services.live_demo import ensure_schedule as ensure_demo_purge_schedule
        steps.append(ensure_demo_purge_schedule)
        from src.services.daily_digest import ensure_digest_schedule
        steps.append(ensure_digest_schedule)
        from src.services.narjis_os.autopilot import ensure_schedule as ensure_narjis_autopilot
        steps.append(ensure_narjis_autopilot)
        from src.services.twin_desktop import ensure_schedule as ensure_twin_desktop
        steps.append(ensure_twin_desktop)
        for step in steps:
            if threaded:
                try:
                    await step(scheduler)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - never crash the app
                    logger.exception("scheduler job registration step failed: %s", getattr(step, "__name__", step))
            else:
                await step(scheduler)
        logger.info("Scheduler jobs registered: %s jobs in %.1fs", scheduler.job_count(), time.monotonic() - started)
        if threaded:
            # Production only: run any CEO/digest firing that a restart skipped (once).
            try:
                from src.services.schedule_catchup import run_catchup

                caught = await run_catchup(session_factory)
                if caught:
                    logger.info("Catch-up after restart: %s", caught)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - never crash the app
                logger.exception("schedule catch-up failed")

    scheduler_task = None
    if not background_sync:
        await _register_scheduler_jobs(threaded=False)
    try:
        from src.services import wa_templates
        async with session_factory() as _s:
            await wa_templates.seed_defaults(_s)
            await _s.commit()
    except Exception:  # pragma: no cover - seeding must never block startup
        logger.exception("WhatsApp template seed failed")
    try:
        from src.services.policies import seed_owner_faq
        async with session_factory() as _s:
            await seed_owner_faq(_s)
    except Exception:  # pragma: no cover - seeding must never block startup
        logger.exception("policy FAQ seed failed")

    if background_sync:
        scheduler_task = asyncio.create_task(_register_scheduler_jobs(threaded=True), name="scheduler-jobs")
        # Started last, after every other startup DB write, so the port binds
        # right away and the upsert never contends with boot-time work.
        agent_registry.start_background_sync()

    async def _index_public_kb() -> None:
        """Build the public KB off the request path, retrying until it sticks."""
        from src.ai.rag import index_with_backoff

        await index_with_backoff(session_factory)

    kb_index_task = asyncio.create_task(_index_public_kb(), name="public-kb-index")

    async def _repair_outreach_drafts() -> None:
        """Re-check the outreach drafts already waiting in the owner panel (idempotent, deletes nothing)."""
        try:
            from src.services import outreach_quality

            await asyncio.sleep(20)  # after startup writes; the port is already bound
            await outreach_quality.repair_pending(session_factory, model_provider)
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - never block or crash the app
            logger.exception("outreach draft repair failed")

    outreach_repair_task = asyncio.create_task(_repair_outreach_drafts(), name="outreach-draft-repair")

    async with run_owner_team(session_factory):
        yield

    if not outreach_repair_task.done():
        outreach_repair_task.cancel()
        try:
            await outreach_repair_task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    if not kb_index_task.done():
        kb_index_task.cancel()
        try:
            await kb_index_task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    if scheduler_task is not None and not scheduler_task.done():
        scheduler_task.cancel()
        try:
            await scheduler_task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    await agent_registry.stop_background_sync()
    # Stop task producers before draining consumers. Scheduled/triggered work may
    # call agents directly and therefore still needs the model provider.
    await scheduler.stop()
    await trigger_engine.stop()
    # Drain queued/in-flight work while the model provider is still available.
    await queue_worker.stop()
    await model_provider.close()
    await close_db()


app = FastAPI(
    title="Al-Narjis AI",
    description="Al-Narjis AI customer platform",
    version=APP_VERSION,
    lifespan=lifespan,
    # The auto-generated schema lists owner and webhook routes. The public
    # reference is served separately from src.services.public_openapi.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_LOCALE_COOKIE = "narjis_lang"
_SUPPORTED_LOCALES = ("ar", "en")


def _parse_request_cookies(scope: dict) -> dict:
    cookies: dict[str, str] = {}
    for name, value in scope.get("headers", []):
        if name.lower() == b"cookie":
            for part in value.decode("latin-1", "ignore").split(";"):
                if "=" in part:
                    k, v = part.strip().split("=", 1)
                    cookies[k.strip()] = v.strip()
    return cookies


def _detect_accepted_language(scope: dict) -> str:
    header = ""
    for name, value in scope.get("headers", []):
        if name.lower() == b"accept-language":
            header = value.decode("latin-1", "ignore")
            break
    weights = {"ar": 0.0, "en": 0.0}
    for part in header.split(","):
        lang = part.strip()
        weight = 1.0
        if ";" in lang:
            core, _, params = lang.partition(";")
            lang = core.strip()
            for param in params.split(";")[1:]:
                if param.strip().lower().startswith("q="):
                    try:
                        weight = float(param.strip()[2:])
                    except ValueError:
                        weight = 0.0
        base = lang.split("-")[0].lower()
        if base in _SUPPORTED_LOCALES:
            weights[base] = max(weights[base], weight)
    best = max((w, lang) for lang, w in weights.items())
    return best[1] if best[0] > 0 else "ar"


def _inject_locale_cookie(scope: dict, locale: str) -> None:
    cookies = _parse_request_cookies(scope)
    if cookies.get(_LOCALE_COOKIE) == locale:
        return
    cookies[_LOCALE_COOKIE] = locale
    header = "; ".join(f"{k}={v}" for k, v in cookies.items())
    headers = [(n, v) for n, v in scope.get("headers", []) if n.lower() != b"cookie"]
    headers.append((b"cookie", header.encode("latin-1")))
    scope["headers"] = headers


def _repair_locale_redirect(loc: str, locale: str, original_path: str, scope: dict) -> tuple[str, bool]:
    """Put the request language back onto a redirect that dropped it.

    Starlette builds its trailing-slash redirect as an absolute URL after this
    middleware has removed ``/en`` or ``/ar``. The result is a temporary
    redirect to the unprefixed path, and the next hop sends the visitor to
    Arabic. Returns the location to send, and whether that temporary slash
    redirect should be a permanent one.
    """
    query = ""
    if loc.startswith(("http://", "https://")):
        parts = urlsplit(loc)
        host = (parts.hostname or "").lower()
        request_host = _hostname_from_host_header(_first_header(scope, b"host"))
        if host not in {request_host} | _OWN_HTTPS_HOSTS:
            return loc, False
        path_only = parts.path or "/"
        if parts.query:
            query = "?" + parts.query
    elif loc.startswith("/"):
        path_only, _, raw_query = loc.partition("?")
        if raw_query:
            query = "?" + raw_query
    else:
        return loc, False

    if (
        path_only == f"/{locale}"
        or path_only.startswith(f"/{locale}/")
        or path_only.startswith("/static")
    ):
        return loc, False
    for other in _SUPPORTED_LOCALES:
        if other != locale and (path_only == f"/{other}" or path_only.startswith(f"/{other}/")):
            return loc, False

    repaired = f"/{locale}" if path_only == "/" else f"/{locale}{path_only}"
    permanent = original_path.endswith("/") and original_path.rstrip("/") == repaired
    return repaired + query, permanent


class LocaleMiddleware:
    """Serves /ar/ and /en/ URL prefixes with a persistent language cookie.

    /en/home serves the homepage rendered in English; /ar/home in Arabic.
    Unprefixed public pages 301 to the Arabic URL so the sitemap, canonical
    tags, and hreflang x-default all name the same host path. Private routes
    (the portal, login, APIs) stay unprefixed. ``/`` stays the owner dashboard.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or ""
        # The public apex is the only request whose path stays "/" and should
        # render the homepage. /ar and /en are stripped to "/" too, so mark the
        # original path before that rewrite. Drop a client-supplied copy first.
        headers = [(k, v) for k, v in (scope.get("headers") or []) if k.lower() != b"x-narjis-apex"]
        if path == "/":
            headers.append((b"x-narjis-apex", b"1"))
        scope["headers"] = headers
        if scope.get("method", "GET") in ("GET", "HEAD"):
            from src.services.public_status import status_host_home

            status_target = status_host_home(
                _hostname_from_host_header(_first_header(scope, b"host")),
                path,
            )
            if status_target:
                payload = status_target.encode("latin-1")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 301,
                        "headers": [
                            (b"location", payload),
                            (b"content-length", b"0"),
                            (b"cache-control", b"public, max-age=3600"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": b""})
                return
            from src.services.seo import suffix_canonical_redirect

            suffix_target = suffix_canonical_redirect(path)
            if suffix_target:
                query = scope.get("query_string") or b""
                if query:
                    suffix_target = suffix_target + "?" + query.decode("latin-1", "ignore")
                payload = suffix_target.encode("latin-1")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 301,
                        "headers": [
                            (b"location", payload),
                            (b"content-length", b"0"),
                            (b"cache-control", b"public, max-age=86400"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": b""})
                return

        locale = None
        rest = path
        for lang in _SUPPORTED_LOCALES:
            if path == f"/{lang}" or path.startswith(f"/{lang}/"):
                locale = lang
                rest = path[len(lang) + 1:] or "/"
                break

        if locale is None and scope.get("method", "GET") in ("GET", "HEAD"):
            from src.services.seo import arabic_canonical_redirect

            target = arabic_canonical_redirect(path)
            if target:
                query = scope.get("query_string") or b""
                if query:
                    target = target + "?" + query.decode("latin-1", "ignore")
                payload = target.encode("latin-1")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 301,
                        "headers": [
                            (b"location", payload),
                            (b"content-length", b"0"),
                            (b"cache-control", b"public, max-age=86400"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": b""})
                return

        cookies = _parse_request_cookies(scope)
        if locale:
            scope["path"] = rest
            _inject_locale_cookie(scope, locale)
        elif not cookies.get(_LOCALE_COOKIE) and not path.startswith("/static"):
            _inject_locale_cookie(scope, _detect_accepted_language(scope))

        is_html = not (
            path.startswith("/static")
            or path.startswith("/brand/")
            or path.startswith("/api")
            or path.startswith("/webhooks")
            or path in ("/robots.txt", "/sitemap.xml", "/llms.txt", "/favicon.ico", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/googlefb84d00839a6c89c.html", "/sw.js")
            or "/health" in path
        )
        effective = locale or cookies.get(_LOCALE_COOKIE) or _detect_accepted_language(scope)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = [(n, v) for n, v in message.get("headers", [])]
                if is_html:
                    headers.append(
                        (
                            b"set-cookie",
                            (
                                f"{_LOCALE_COOKIE}={effective}; Max-Age=31536000; "
                                "Path=/; SameSite=Lax"
                            ).encode("latin-1"),
                        )
                    )
                if locale and message.get("status", 0) in (301, 302, 303, 307, 308):
                    for i, (n, v) in enumerate(headers):
                        if n.lower() == b"location" and v:
                            loc = v.decode("latin-1", "ignore")
                            repaired, permanent = _repair_locale_redirect(loc, locale, path, scope)
                            if repaired != loc:
                                headers[i] = (n, repaired.encode("latin-1"))
                                loc = repaired
                            # A handler redirect that already names a locale
                            # (e.g. "/" -> "/ar/home") must swap to the request's
                            # locale, not be prefixed again ("/en/ar/home" 404).
                            for other in _SUPPORTED_LOCALES:
                                if other != locale and (
                                    loc == f"/{other}" or loc.startswith(f"/{other}/")
                                ):
                                    loc = loc[len(other) + 1:] or "/"
                                    headers[i] = (n, f"/{locale}{loc}".encode("latin-1"))
                                    break
                            if loc.startswith("/") and not (
                                loc.startswith(f"/{locale}/")
                                or loc == f"/{locale}"
                                or loc.startswith("/static")
                            ):
                                headers[i] = (n, f"/{locale}{loc}".encode("latin-1"))
                            if permanent and message.get("status") == 307:
                                message["status"] = 301
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)

class HeadRequestMiddleware:
    """Serve HEAD on any GET route with full headers and an empty body instead of 405."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("method") != "HEAD":
            await self.app(scope, receive, send)
            return

        get_scope = dict(scope, method="GET")

        async def send_no_body(message):
            if message.get("type") == "http.response.body":
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            else:
                await send(message)

        await self.app(get_scope, receive, send_no_body)


app.add_middleware(HeadRequestMiddleware)
app.add_middleware(LocaleMiddleware)

from src.services.ops_monitor import OpsAlertMiddleware  # noqa: E402

app.add_middleware(OpsAlertMiddleware)

try:
    from src.core.architecture.middleware import TenantMiddleware

    app.add_middleware(TenantMiddleware)
except Exception:  # pragma: no cover - defensive; must never block startup
    pass

try:
    app.mount("/static", StaticFiles(directory="src/web/static"), name="static")
except Exception:
    pass

# Static assets are content-addressed by deploy, not by filename, so a browser
# that already has narjis.css must not re-download it on every page view.
# StaticFiles already sends ETag and Last-Modified and honours conditional
# requests; what was missing was an explicit Cache-Control, so a repeat visit
# still paid a full round trip per asset. Fingerprinted and non-fingerprinted
# assets are treated differently on purpose -- see _static_cache_control.
_STATIC_IMMUTABLE = {"max-age=31536000", "immutable"}
_STATIC_REVALIDATE = {"max-age=3600", "public", "must-revalidate"}
# CSS/JS that ship under a stable name and change on deploy. Cached for an hour
# with revalidation, so a deploy is picked up without a hard reload.
_STATIC_REVALIDATE_DIRS = ("/css/", "/js/")
_STATIC_REVALIDATE_SUFFIXES = (".css", ".js")
# Files whose content changes under the same name: the app manifest and the
# offline page the service worker shows. Revalidated like CSS/JS, never pinned.
_STATIC_REVALIDATE_FILES = (".webmanifest", "/static/offline.html")


def _static_cache_control(path: str) -> str:
    """Choose a cache policy for one static asset.

    Long-lived, immutable assets (images, fonts, vendor bundles) are cached for a
    year. Hand-edited CSS/JS keep their filename across deploys, so caching them
    for a year would serve stale code after a release -- they get a bounded,
    revalidated cache instead. HTML is never touched here; that would pin a page
    to an old shell.
    """
    lowered = path.lower()
    if lowered.startswith("/static/guide/"):
        return ", ".join(sorted(_STATIC_REVALIDATE))
    if lowered.endswith(_STATIC_REVALIDATE_FILES):
        return ", ".join(sorted(_STATIC_REVALIDATE))
    if lowered.endswith(_STATIC_REVALIDATE_SUFFIXES):
        if any(marker in lowered for marker in _STATIC_REVALIDATE_DIRS):
            return ", ".join(sorted(_STATIC_REVALIDATE))
    return ", ".join(sorted(_STATIC_IMMUTABLE))


class StaticCacheMiddleware:
    """Attach Cache-Control to /static responses, and only to /static.

    Pure ASGI so the body is forwarded unchanged. ``BaseHTTPMiddleware`` buffers
    the body and sends it again under the original Content-Length; uvicorn then
    closes the connection if those lengths disagree.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or ""

        async def send_wrapper(message):
            if message["type"] == "http.response.start" and path.startswith("/static/"):
                headers = MutableHeaders(scope=message)
                headers.setdefault("Cache-Control", _static_cache_control(path))
            await send(message)

        await self.app(scope, receive, send_wrapper)


app.add_middleware(StaticCacheMiddleware)


# Security headers on every response. The CSP allow-list is exactly what the
# public pages load: Google Fonts, cdnjs (Font Awesome), the consent-gated Meta
# pixel and Google tag, and Moyasar/PayPal for checkout. Tailwind is served as
# compiled static CSS (no CDN). Inline scripts/styles are still used by the templates, so
# 'unsafe-inline' stays until they are moved to files. frame-ancestors 'none'
# (plus X-Frame-Options for old browsers) stops clickjacking.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com "
        "https://connect.facebook.net https://www.googletagmanager.com https://www.paypal.com https://*.paypal.com "
        "https://cdn.moyasar.com https://*.moyasar.com",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com "
        "https://cdn.moyasar.com https://*.moyasar.com",
        "font-src 'self' data: https://fonts.gstatic.com https://cdnjs.cloudflare.com",
        "img-src 'self' data: blob: https:",
        # Homepage hero loop (AGENTIC template asset host).
        "media-src 'self' https://hebbkx1anhila5yf.public.blob.vercel-storage.com",
        "connect-src 'self' https://www.facebook.com https://connect.facebook.net "
        "https://www.googletagmanager.com https://*.google-analytics.com https://*.analytics.google.com "
        "https://www.paypal.com https://*.paypal.com https://api.moyasar.com https://*.moyasar.com",
        "frame-src 'self' https://www.paypal.com https://*.paypal.com https://www.facebook.com "
        "https://*.moyasar.com",
        "form-action 'self' https://www.paypal.com https://*.paypal.com https://api.moyasar.com https://*.moyasar.com",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "object-src 'none'",
    ]
)
# The public voice page opens a browser WebSocket to xAI. The API key stays on
# the server. These sources are granted to that page only.
VOICE_LIVE_PATHS = frozenset({
    "/static/voice-live.html",
    "/voice",
    "/ar/voice",
    "/en/voice",
})
VOICE_LIVE_CSP = CONTENT_SECURITY_POLICY.replace(
    "connect-src 'self'",
    "connect-src 'self' wss://api.x.ai https://api.x.ai",
    1,
)
SECURITY_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(self)",
}


class SecurityHeadersMiddleware:
    """Stamp the security headers onto the start message and forward the body unchanged."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if scope.get("path") in VOICE_LIVE_PATHS:
                    headers["Content-Security-Policy"] = VOICE_LIVE_CSP
                    headers["Permissions-Policy"] = "microphone=(self)"
                for name, value in SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        await self.app(scope, receive, send_wrapper)


app.add_middleware(SecurityHeadersMiddleware)


class HTTPSRedirectByProxyMiddleware:
    """301 to https when the proxy says the client used http.

    GET and HEAD only, and never ``/health`` (Render's probe). A missing
    header, https, or any other method is left unchanged. The Location origin
    comes from PUBLIC_BASE_URL, or from a fixed allowlist of our own hosts.
    The request Host is never copied into the URL. Location uses the
    percent-encoded ``raw_path`` and query, so a decoded path never reaches
    the header.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        proto = _first_header(scope, b"x-forwarded-proto").split(",")[0].strip().lower()
        method = (scope.get("method") or "GET").upper()
        path = scope.get("path") or "/"
        if proto == "http" and method in {"GET", "HEAD"} and path != "/health":
            await send({
                "type": "http.response.start",
                "status": 301,
                "headers": [
                    (b"location", _redirect_location_bytes(scope)),
                    (b"content-length", b"0"),
                ],
            })
            await send({"type": "http.response.body", "body": b""})
            return
        await self.app(scope, receive, send)


# Exact hostnames we may reflect. Anything else, including a lookalike, is ignored.
_OWN_HTTPS_HOSTS = frozenset({
    "alnarjisai.com",
    "www.alnarjisai.com",
    "status.alnarjisai.com",
})
_CANONICAL_HTTPS_ORIGIN = "https://alnarjisai.com"

# Optional inbound aliases only. Redirect destinations are always the official site.
_LEGACY_HOSTS = frozenset(
    host.strip().lower() for host in os.getenv("LEGACY_REDIRECT_HOSTS", "").split(",")
    if host.strip() and host.strip().lower() not in _OWN_HTTPS_HOSTS
)
# www of the apex is the same site. It must not be a second indexable host.
_WWW_APEX_HOSTS = frozenset({"www.alnarjisai.com"})


def _header_safe(raw: bytes) -> bytes:
    """Keep visible ASCII. Percent-encode controls and non-ASCII in place."""
    out = bytearray()
    for byte in raw:
        if byte < 0x20 or byte >= 0x7F:
            out.extend(f"%{byte:02X}".encode("ascii"))
        else:
            out.append(byte)
    return bytes(out)


def _redirect_location_bytes(scope) -> bytes:
    """Location as bytes. Path and query stay percent-encoded; never decoded."""
    origin = _https_redirect_origin(scope).encode("ascii")
    raw_path = scope.get("raw_path") or b""
    if isinstance(raw_path, (bytes, bytearray)):
        raw_path = bytes(raw_path).split(b"?", 1)[0]
    else:
        raw_path = b""
    if not raw_path:
        raw_path = quote(scope.get("path") or "/", safe="/").encode("ascii")
    path = _header_safe(raw_path)
    if not path.startswith(b"/"):
        path = b"/" + path
    query = scope.get("query_string") or b""
    if not isinstance(query, (bytes, bytearray)):
        query = b""
    query = _header_safe(bytes(query))
    if query:
        return origin + path + b"?" + query
    return origin + path


def _https_redirect_origin(scope) -> str:
    """https origin for the redirect. Never the raw Host header.

    www and the previous domain hop straight to the apex. Status hosts keep
    their own hostname. PUBLIC_BASE_URL, when set, still wins for the http hop.
    """
    configured = _origin_from_public_base(settings.public_base_url)
    if configured:
        return configured
    hostname = _hostname_from_host_header(_first_header(scope, b"host"))
    if hostname in _LEGACY_HOSTS or hostname in _WWW_APEX_HOSTS:
        return _CANONICAL_HTTPS_ORIGIN
    if hostname in _OWN_HTTPS_HOSTS:
        return "https://" + hostname
    return _CANONICAL_HTTPS_ORIGIN


def _origin_from_public_base(value: str | None) -> str:
    """scheme + host from PUBLIC_BASE_URL, forced to https. Empty if unset."""
    raw = (value or "").strip()
    if not raw or any(ch in raw for ch in " \t\r\n"):
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        return ""
    try:
        port = parts.port
    except ValueError:
        return ""
    if port and port != 443:
        return f"https://{host}:{port}"
    return f"https://{host}"


def _hostname_from_host_header(value: str) -> str:
    """Hostname only, for an allowlist compare. Not safe to put into a URL."""
    raw = (value or "").strip().lower()
    if not raw or any(ch in raw for ch in " \t\r\n/@\\"):
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        return raw[1:end] if end > 1 else ""
    return raw.split(":", 1)[0].rstrip(".")


def _first_header(scope, name: bytes) -> str:
    for key, value in scope.get("headers") or ():
        if key.lower() == name:
            return value.decode("latin-1")
    return ""


app.add_middleware(HTTPSRedirectByProxyMiddleware)


def _is_render_fallback_host(hostname: str) -> bool:
    """True for Render's default hostname (and any other *.onrender.com host).

    Compared after _hostname_from_host_header, so a lookalike such as
    al-narjs-ai-1.onrender.com.evil.example does not match.
    """
    return hostname == "onrender.com" or hostname.endswith(".onrender.com")


def _legacy_redirect_disabled() -> bool:
    """Preview hosts set DISABLE_LEGACY_REDIRECT=1 so *.onrender.com is served.

    Production leaves the variable unset, so the 301 stays.
    """
    return os.getenv("DISABLE_LEGACY_REDIRECT", "").strip().lower() in {"1", "true"}


def _should_canonical_host_redirect(hostname: str, method: str, path: str) -> bool:
    """GET/HEAD on a non-canonical host goes to https://alnarjisai.com.

    Configured aliases and www redirect except for health and webhooks. DISABLE_LEGACY_REDIRECT skips only
    the *.onrender.com preview host.
    """
    if method not in {"GET", "HEAD"}:
        return False
    if path == "/health" or path.startswith("/webhooks/"):
        return False
    if hostname in _LEGACY_HOSTS or hostname in _WWW_APEX_HOSTS:
        return True
    if _legacy_redirect_disabled():
        return False
    return _is_render_fallback_host(hostname)


class LegacyDomainRedirectMiddleware:
    """301 leftover hosts to https://alnarjisai.com.

    Covers configured aliases, www.alnarjisai.com, and Render's
    *.onrender.com fallback hostname. GET and HEAD only, so payment,
    Telegram, and store webhooks that still POST to an old host keep
    working. ``/health`` and ``/webhooks/`` are never moved. Path and
    query are kept, percent-encoded, exactly as received.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        hostname = _hostname_from_host_header(_first_header(scope, b"host"))
        method = (scope.get("method") or "GET").upper()
        path = scope.get("path") or "/"
        if _should_canonical_host_redirect(hostname, method, path):
            raw_path = scope.get("raw_path") or b""
            if isinstance(raw_path, (bytes, bytearray)):
                raw_path = bytes(raw_path).split(b"?", 1)[0]
            else:
                raw_path = b""
            if not raw_path:
                raw_path = quote(path, safe="/").encode("ascii")
            location = _header_safe(raw_path)
            if not location.startswith(b"/"):
                location = b"/" + location
            query = scope.get("query_string") or b""
            if isinstance(query, (bytes, bytearray)) and query:
                location = location + b"?" + _header_safe(bytes(query))
            await send({
                "type": "http.response.start",
                "status": 301,
                "headers": [
                    (b"location", _CANONICAL_HTTPS_ORIGIN.encode("ascii") + location),
                    (b"content-length", b"0"),
                    (b"cache-control", b"public, max-age=86400"),
                ],
            })
            await send({"type": "http.response.body", "body": b""})
            return
        await self.app(scope, receive, send)


app.add_middleware(LegacyDomainRedirectMiddleware)

from src.utils.request_log import RequestLogMiddleware  # noqa: E402

app.add_middleware(RequestLogMiddleware)


templates = Jinja2Templates(directory="src/web/templates")


def _page_lang(request: Request) -> str:
    return request.cookies.get(_LOCALE_COOKIE, "ar")


templates.env.globals["page_lang"] = _page_lang


@app.exception_handler(StarletteHTTPException)
async def _branded_http_error(request: Request, exc: StarletteHTTPException):
    path = request.url.path
    wants_html = "text/html" in request.headers.get("accept", "")
    if exc.status_code == 404 and wants_html and not path.startswith(("/api/", "/webhooks/", "/static/")):
        return templates.TemplateResponse(request, "not_found.html", status_code=404)
    return await http_exception_handler(request, exc)
from src.services.support import support_contact as _support_contact  # noqa: E402

templates.env.globals["support_contact"] = _support_contact
templates.env.globals["settings"] = get_settings()
from src.services import payments as _vat_pm  # noqa: E402
templates.env.globals["vat_rate"] = _vat_pm.vat_rate
templates.env.globals["vat_percent"] = _vat_pm.vat_percent
templates.env.globals["vat_enabled"] = _vat_pm.vat_enabled
templates.env.globals["payments_open"] = _vat_pm.payments_open
templates.env.globals["paypal_checkout_open"] = _vat_pm.paypal_checkout_open
templates.env.globals["card_checkout_open"] = _vat_pm.moyasar_collects_money
templates.env.globals["bank_transfer_open"] = _vat_pm.customer_bank_transfer_enabled
templates.env.globals["request_followup_ar"] = _vat_pm.REQUEST_FOLLOWUP_AR
templates.env.globals["request_followup_en"] = _vat_pm.REQUEST_FOLLOWUP_EN
from src.services.checkout_link import subscribe_path as _subscribe_path  # noqa: E402

templates.env.globals["subscribe_path"] = _subscribe_path


def _promo_info() -> dict:
    from src.services.payments import promo_info
    return promo_info()


templates.env.globals["promo_info"] = _promo_info

from src.interfaces.sales_routes import router as sales_router  # noqa: E402

app.include_router(sales_router)

from src.services.sample_demos import router as sample_demos_router  # noqa: E402

app.include_router(sample_demos_router)

from src.interfaces.company_routes import router as company_router  # noqa: E402

app.include_router(company_router)

# Telegram is the primary channel. The WhatsApp Cloud API is registered as a
# second, owner-enabled channel (reinstated on request): it shares the same CRM
# and intent engine, and stays inert until WHATSAPP_TOKEN + WHATSAPP_PHONE_ID
# hold a valid Meta credential.
from src.interfaces.telegram_routes import router as telegram_router  # noqa: E402

app.include_router(telegram_router)

from src.interfaces.whatsapp_routes import router as whatsapp_router  # noqa: E402

app.include_router(whatsapp_router)

# Botpress is a third channel: it only carries closed sales from the social
# media agent into the CRM, the CEO brain and the queue. It is signed with its
# own secret and inert until BOTPRESS_WEBHOOK_SECRET is set.
from src.interfaces.botpress_routes import router as botpress_router  # noqa: E402

app.include_router(botpress_router)

# Owner-gated smart replies, lead pipeline, social drafts + the Messenger webhook.
from src.interfaces.automation_routes import router as automation_router  # noqa: E402

app.include_router(automation_router)

from src.interfaces.my_team_desk import router as my_team_desk_router  # noqa: E402

app.include_router(my_team_desk_router)

from src.interfaces.portal_routes import router as portal_router  # noqa: E402

app.include_router(portal_router)

# Agent tools: web search, CSV/XLSX uploads, Salla/Zid read-only, knowledge base.
from src.interfaces.agent_tools_routes import router as agent_tools_router  # noqa: E402

app.include_router(agent_tools_router)

from src.interfaces.docpack_routes import router as docpack_router  # noqa: E402

app.include_router(docpack_router)

# Per-tenant Salla/Zid install, webhooks and store tools. Off until STORE_INTEGRATIONS_ENABLED.
from src.integrations.routes import router as store_integration_router  # noqa: E402

app.include_router(store_integration_router)

from src.interfaces.engagement_routes import router as engagement_router  # noqa: E402

app.include_router(engagement_router)

from src.interfaces.ops_routes import api as ops_api, router as ops_router  # noqa: E402

app.include_router(ops_router)
app.include_router(ops_api)

from src.interfaces.capability_routes import router as capability_router  # noqa: E402

app.include_router(capability_router)

# LLM router + pgvector RAG: POST /api/ai/ask (fast/deep routing, review, handoff).
from src.interfaces.ai_routes import router as ai_ask_router  # noqa: E402

app.include_router(ai_ask_router)

from src.interfaces.pipeline_routes import router as pipeline_router  # noqa: E402

app.include_router(pipeline_router)

# Al-Narjis OS: the owner's agent team, money-only approvals, proposals, bot factory demos.
from src.interfaces.narjis_os_routes import router as narjis_os_router  # noqa: E402

app.include_router(narjis_os_router)
from src.interfaces.growth_routes import router as growth_router  # noqa: E402
app.include_router(growth_router)


async def get_session() -> AsyncSession:
    async with app.state.session_factory() as session:
        try:
            yield session
        finally:
            await session.close()


def require_owner_api(request: Request):
    from src.core.owner_auth import require_owner
    return require_owner(request)


class AgentRunRequest(BaseModel):
    input_data: dict = {}
    prompt_template: str = "default"


_AGENT_RUN_FALLBACK: dict[str, dict] = {}


async def _record_agent_run(
    slug: str,
    status: str,
    started,
    error_type: Optional[str],
    latency_ms: Optional[int],
) -> None:
    """Record direct agent health telemetry.

    PostgreSQL is authoritative. If that write is temporarily unavailable,
    keep a bounded in-memory rollup so the owner console never falsely reports
    a just-run agent as idle. The fallback contains no prompt or customer data.
    """
    from datetime import datetime, timezone
    from src.utils.logger import get_logger

    now = datetime.now(timezone.utc)
    try:
        from src.models import WorkflowExecution

        async with app.state.session_factory() as session:
            session.add(
                WorkflowExecution(
                    workflow_id=slug,
                    trigger_type="agent",
                    status=status,
                    started_at=started,
                    completed_at=now,
                    error=error_type,
                    context={"latency_ms": latency_ms} if latency_ms is not None else {},
                )
            )
            await session.commit()
        return
    except Exception as exc:
        get_logger(__name__).warning(
            "agent run telemetry DB write failed",
            agent=slug,
            status=status,
            error_type=type(exc).__name__,
        )

    row = _AGENT_RUN_FALLBACK.setdefault(
        slug,
        {"runs": 0, "failures": 0, "last_status": None, "last_at": None},
    )
    row["runs"] += 1
    if status == "failed":
        row["failures"] += 1
    row["last_status"] = status
    row["last_at"] = now


class WorkflowRunRequest(BaseModel):
    input_data: dict = {}


class ScheduleCreateRequest(BaseModel):
    name: str
    target_type: str
    target_id: str
    cron_expression: Optional[str] = None
    interval_seconds: Optional[int] = None
    run_once_at: Optional[str] = None
    payload: dict = {}
    timezone: str = "UTC"
    max_runs: Optional[int] = None


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def dashboard(request: Request):
    from src.core.owner_auth import check_owner
    if not check_owner(request):
        # /ar and /en still redirect so each language keeps its own URL.
        # The bare apex answers with the Arabic homepage, so the canonical
        # can sit in <head>. no-store: this path is the owner studio once
        # signed in, and that response must not be cached.
        if request.headers.get("x-narjis-apex") == "1":
            page = await landing_page(request)
            page.headers["Cache-Control"] = "private, no-store"
            return page
        return RedirectResponse("/ar/home", status_code=301, headers={"Cache-Control": "no-store"})
    return await _owner_panel(request)


def _to_owner_panel(request: Request):
    """Older owner addresses forward to the one panel, so there is never a second one."""
    from src.core.owner_auth import check_owner
    if not check_owner(request):
        return RedirectResponse("/login", headers={"Cache-Control": "no-store"})
    return RedirectResponse("/owner", status_code=302, headers={"Cache-Control": "no-store"})


@app.get("/owner/classic", include_in_schema=False)
async def owner_classic_dashboard(request: Request):
    return _to_owner_panel(request)


@app.get("/owner/studio", include_in_schema=False)
async def owner_studio_page(request: Request):
    return _to_owner_panel(request)


_STATUS_LABELS = {
    "NEW": ("جديد", "New"), "READY": ("جاهز للتواصل", "Ready"), "CONTACTED": ("تم التواصل", "Contacted"),
    "REPLIED": ("ردّ", "Replied"), "INTERESTED": ("مهتم", "Interested"), "DEMO": ("عرض تجريبي", "Demo"),
    "PROPOSAL": ("عرض سعر", "Proposal"), "WON": ("عميل", "Won"), "LOST": ("لم يتم", "Lost"),
    "FOLLOW_UP": ("متابعة", "Follow-up"), "DO_NOT_CONTACT": ("عدم التواصل", "Do not contact"),
}
_EVENT_LABELS = {
    "status_change": ("تغيير الحالة", "Status change"), "message_generated": ("تجهيز رسالة", "Message drafted"),
    "followup_scheduled": ("جدولة متابعة", "Follow-up scheduled"), "opt_out": ("طلب عدم التواصل", "Opt-out"),
    "note": ("ملاحظة", "Note"), "profile_updated": ("تحديث الملف", "Profile updated"),
}
_VARIANT_LABELS_EN = {"quote_followup": "Quote follow-up", "customer_reengage": "Past client", "cold_intro": "First intro"}


async def _owner_panel(request: Request):
    """Load what the single panel shows from the database, then render it."""
    lessons, growth = [], None
    factory = getattr(request.app.state, "session_factory", None)
    if factory is not None:
        try:
            from src.interfaces.growth_routes import dashboard as growth_dashboard
            from src.services.narjis_os import memory

            async with factory() as session:
                lessons = await memory.recall(session, limit=6)
                growth = await growth_dashboard(session)
        except Exception:  # noqa: BLE001 - the panel still opens
            pass
    return _owner_studio(request, lessons=lessons, growth=growth)


def _owner_studio(request: Request, *, lessons: list | None = None, growth: dict | None = None):
    """«عبد الكريم»: the owner's one panel (charter, internal team, opportunities, operations, clients, finance)."""
    from src.services.client_prep import SEGMENT_LABELS_EN, SYSTEMS
    from src.services.lead_outreach import VARIANT_LABELS_AR
    from src.services.lead_segmentation import SEGMENT_LABELS_AR
    from src.services.team_specialists import DEPS, authoring

    ar = _page_lang(request) == "ar"
    from src.services.owner_team_center import charter, role_cards
    from src.services.owner_readiness import GATES

    definitions = authoring()
    specialists = [{"key": key, "role": DEPS[key], **role} for key, role in definitions.items()]
    segments = {k: {"ar": v, "en": SEGMENT_LABELS_EN.get(k, k)} for k, v in SEGMENT_LABELS_AR.items()}
    variants = VARIANT_LABELS_AR if ar else {k: _VARIANT_LABELS_EN.get(k, v) for k, v in VARIANT_LABELS_AR.items()}
    pick = 0 if ar else 1
    studio_data = {
        "roles": {s["key"]: {"code": s["role"], "ar": s["ar"], "en": s["en"]} for s in specialists},
        "systems": SYSTEMS,
        "statuses": {k: v[pick] for k, v in _STATUS_LABELS.items()},
        "events": {k: v[pick] for k, v in _EVENT_LABELS.items()},
        "variants": variants,
    }
    return templates.TemplateResponse(request, "owner_panel.html", {
        "active": "owner", "ak_panel": True,
        "owner_charter": charter(), "lessons": lessons or [], "growth": growth,
        "owner_specialists": specialists,
        "segments": segments, "systems": SYSTEMS, "variants": variants,
        "studio_data": studio_data,
        "owner_role_cards": role_cards(),
        "readiness_gates": GATES,
    }, headers={"Cache-Control": "private, no-store"})


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    from src.core.owner_auth import check_owner
    if check_owner(request):
        return RedirectResponse("/")
    return templates.TemplateResponse(request, "login.html")


@app.post("/login", dependencies=[Depends(rate_limit_login)])
async def login_submit(request: Request):
    from starlette.responses import RedirectResponse
    from src.core.owner_auth import set_owner_cookie

    try:
        body = await request.json()
    except Exception:
        body = None
    if not isinstance(body, dict):
        return JSONResponse({"error": "wrong_password"}, status_code=400)
    password = body.get("password", "")
    import hmac as _hmac

    if isinstance(password, str) and settings.owner_password and _hmac.compare_digest(
        password.encode("utf-8"), settings.owner_password.encode("utf-8")
    ):
        resp = RedirectResponse("/", status_code=303)
        return set_owner_cookie(resp)
    return JSONResponse({"error": "wrong_password"}, status_code=401)


@app.get("/logout")
async def logout(request: Request):
    from starlette.responses import RedirectResponse
    from src.core.owner_auth import clear_owner_cookie
    resp = RedirectResponse("/home")
    return clear_owner_cookie(resp)


@app.get("/owner", response_class=HTMLResponse)
async def owner_entry(request: Request):
    from src.core.owner_auth import check_owner
    if not check_owner(request):
        return RedirectResponse("/login")
    # The installed desktop app starts here (start_url "/owner").
    return await _owner_panel(request)


async def _pricing_context() -> dict:
    """Plans, enterprise, add-ons and setup fees: shared by /home and /pricing."""
    from src.services import catalog
    from src.services import payments as _pm

    return {
        "packages": catalog.PACKAGES,
        # CEO-advisor rebrand: tiers in display order with VAT-inclusive totals
        "plans": [
            {
                "key": key,
                **catalog.PACKAGES[key],
                "total_halalas": _pm.total_with_vat(catalog.PACKAGES[key]["amount"]),
                "annual_halalas": catalog.plan_amount(key, "annual"),
                "annual_total_halalas": _pm.total_with_vat(catalog.plan_amount(key, "annual")),
                "annual_price": str(catalog.plan_amount(key, "annual") // 100),
                "recommended": key == catalog.RECOMMENDED_PACKAGE,
            }
            for key in catalog.PACKAGE_ORDER
        ],
        "addon": catalog.ADDON_AGENT,
        "usage_addons": catalog.USAGE_ADDONS,
        "enterprise": None,
        "founding_offer": catalog.FOUNDING_OFFER if catalog.founding_enabled() else None,
        "founding": await _founding_status_safe() if catalog.founding_enabled() else None,
        "setup_guarantee": catalog.SETUP_GUARANTEE,
    }


@app.get("/home", response_class=HTMLResponse)
async def landing_page(request: Request):
    from src.services import catalog, transfer
    from src.services.hot_lead import DEMO_REQUESTS
    from src.services import public_services
    from src.services import testimonials as _testimonials
    from src.services import payments as _pm
    employees = list(catalog.EMPLOYEES.values())
    # Catalog is the public source. A lagging registry must not print 30
    # agents while the division list still shows nine departments.
    agent_count = catalog.AGENT_COUNT
    return templates.TemplateResponse(
        request,
        "landing.html",
        {
            "demo_requests": DEMO_REQUESTS,
            "agent_count": agent_count,
            "agents_preview": employees[:3],
            # divisions first: the public site never advertises a raw roster size
            "divisions": catalog.DIVISIONS,
            "division_count": catalog.DIVISION_COUNT,
            "catalog_employees": catalog.EMPLOYEES,
            # published contact channels: WhatsApp renders above Telegram, and the
            # number must be the same one the invoices print
            "contact": transfer.contact_channels(),
            # one leader above a sample of the team, for the orchestrator visual
            "orch_team": [
                {"slug": slug, **emp} for slug, emp in list(catalog.EMPLOYEES.items())[:6]
            ],
            **(await _pricing_context()),
            "testimonials": _testimonials.load(),
            "case_studies": __import__("src.services.case_studies", fromlist=["load"]).load(),
            "services": public_services.SERVICES,
            "portfolio_stores": __import__("src.services.portfolio", fromlist=["demo_stores"]).demo_stores(),
            "internal_tests": __import__("src.services.internal_tests", fromlist=["load"]).load(),
            "ceo": catalog.EMPLOYEES[catalog.CEO_SLUG],
            "contact_prefilled": transfer.contact_channels(
                "مرحباً، أريد التحدث مع الرئيس التنفيذي الذكي عن مشروعي"
            ),
            "telegram_handle": transfer.telegram_contact_handle(),
        },
    )


@app.get("/api/pulse")
async def public_pulse():
    """Live, aggregate-only numbers for the public site.

    Truthfulness rules for this endpoint:
      * only COUNT(*) style aggregates are ever returned, never rows or names;
      * any metric that cannot be read is returned as ``None`` so the page can
        show capability copy instead of an invented number;
      * counts are cached briefly so a public page view cannot hammer the DB.
    """
    from src.db.session import get_session_factory
    from src.services import catalog
    from sqlalchemy import text
    from sqlalchemy.exc import SQLAlchemyError

    now = time.monotonic()
    cached = getattr(app.state, "public_pulse_cache", None)
    if cached and cached["at"] > now - _PULSE_TTL_SECONDS:
        return cached["payload"]

    session_factory = await get_session_factory()

    async def count(table: str) -> int | None:
        # table names are literals from this module, never user input
        async with session_factory() as session:
            result = await session.execute(text(f"SELECT COUNT(*) FROM {table}"))
            return int(result.scalar_one())

    payload = {
        "divisions": catalog.DIVISION_COUNT,
        "agents": len(catalog.EMPLOYEES),
        "plans": len(catalog.PACKAGES),
        "leads_received": None,
        "projects": None,
    }

    try:
        # Only requests visitors really sent (site form, site assistant), never
        # imported or outreach prospects, so the public label stays true.
        payload["leads_received"] = await count(
            "acquisition_leads WHERE source IN ('website', 'consult_assistant')")
    except Exception:  # a public page must never 500 on a database problem
        logger.warning("pulse: leads_received unavailable", exc_info=True)
    try:
        payload["projects"] = await count("client_projects")
    except Exception:
        logger.warning("pulse: projects unavailable", exc_info=True)

    app.state.public_pulse_cache = {"at": now, "payload": payload}
    return payload


@app.get("/llms.txt", response_class=HTMLResponse)
async def llms_txt():
    """Public guidance for AI crawlers. Prices are read from the catalog."""
    from fastapi.responses import PlainTextResponse

    from src.services import catalog, seo

    body = seo.build_llms(list(catalog.EMPLOYEES.items()))
    return PlainTextResponse(
        body,
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/googlefb84d00839a6c89c.html", include_in_schema=False)
async def google_site_verification():
    """Google Search Console HTML-file verification for alnarjisai.com."""
    return Response(
        content="google-site-verification: googlefb84d00839a6c89c.html",
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "public, max-age=3600"},
    )


_DEMO_HEADERS = {
    "Cache-Control": "public, max-age=300",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
}


@app.api_route(
    "/demo/{slug}",
    methods=["GET", "HEAD"],
    response_class=HTMLResponse,
    include_in_schema=False,
)
@app.api_route(
    "/demo/{slug}/",
    methods=["GET", "HEAD"],
    response_class=HTMLResponse,
    include_in_schema=False,
)
async def prospect_demo_page(request: Request, slug: str):
    """Pre-written prospect example. Not a live bot. Noindex, not in the sitemap."""
    from src.services.demo_pages import get_demo

    demo = get_demo(slug)
    if demo is None:
        raise HTTPException(404, "Not Found")
    return templates.TemplateResponse(
        request,
        "demo_page.html",
        {"demo": demo},
        headers=_DEMO_HEADERS,
    )


@app.get("/robots.txt", response_class=HTMLResponse)
async def robots_txt():
    from fastapi.responses import PlainTextResponse

    from src.services.seo import build_robots

    return PlainTextResponse(build_robots(), media_type="text/plain")


@app.get("/sitemap.xml", response_class=HTMLResponse)
async def sitemap_xml():
    from fastapi.responses import Response

    from src.services import blog_articles_1, catalog, seo

    xml = seo.build_sitemap(list(catalog.EMPLOYEES.keys()), blog_articles_1.ARTICLES)
    return Response(content=xml, media_type="application/xml")


@app.get("/ai-agent/{slug}", response_class=HTMLResponse)
async def public_agent_page(slug: str, request: Request):
    """One indexable page per agent — the SEO surface for the team."""
    from src.services import catalog

    employee = catalog.get_employee(slug)
    if not employee:
        raise HTTPException(404, "Agent not found")
    lang = _page_lang(request)
    outputs = employee.get("outputs_ar" if lang == "ar" else "outputs_en") or employee.get("outputs") or []
    workspace = employee.get("workspace") or ""
    workspace_href = f"/{lang}{workspace}" if workspace else ""

    # Catalog entries carry no "slug" key, so attach it for the card links.
    same_dept = [
        {**emp, "slug": key}
        for key, emp in catalog.EMPLOYEES.items()
        if key != slug and emp.get("dept") == employee.get("dept")
    ]
    related = same_dept[:6]
    if len(related) < 6:
        taken = {r["slug"] for r in related}
        for key, emp in catalog.EMPLOYEES.items():
            if key != slug and key not in taken:
                related.append({**emp, "slug": key})
                taken.add(key)
            if len(related) >= 6:
                break

    recommended_pkg = catalog.PACKAGE_ORDER[0]
    for pkg_key, team in catalog.PACKAGE_TEAMS.items():
        if slug in team:
            recommended_pkg = pkg_key
            break

    from src.services import agent_pages

    plan = catalog.PACKAGES.get(recommended_pkg) if slug in catalog.PACKAGE_TEAMS.get(recommended_pkg, []) else None
    page = agent_pages.page_for(slug)
    return templates.TemplateResponse(
        request,
        "agent_public.html",
        {
            "agent": employee,
            "related": related,
            "recommended_pkg": recommended_pkg,
            "outputs": outputs,
            "workspace_href": workspace_href,
            "page": page,
            "plan": plan,
            "addon": catalog.ADDON_AGENT,
            "agent_jsonld": agent_pages.jsonld(employee, page, lang, slug),
        },
    )


@app.get("/blog", response_class=HTMLResponse)
async def blog_index_page(request: Request):
    from src.services import blog_articles_1

    return templates.TemplateResponse(
        request, "blog_index.html", {"articles": blog_articles_1.ARTICLES}
    )


@app.get("/blog/{slug}", response_class=HTMLResponse)
async def blog_post_page(slug: str, request: Request):
    from src.services import blog_articles_1, public_services

    articles = blog_articles_1.ARTICLES
    article = next((a for a in articles if a["slug"] == slug), None)
    if not article:
        raise HTTPException(404, "Article not found")
    more = [a for a in articles if a["slug"] != slug][:4]
    return templates.TemplateResponse(
        request,
        "blog_post.html",
        {
            "article": article,
            "more": more,
            "related_services": public_services.links_for_article(slug),
        },
    )


@app.get("/compare/{slug}", response_class=HTMLResponse)
async def compare_page(slug: str, request: Request):
    """Arabic-first comparison pages, with an English version under /en/."""
    from src.services import comparisons

    page = comparisons.get_comparison(slug)
    if page is None:
        raise HTTPException(404, "Comparison not found")
    lang = _page_lang(request)
    return templates.TemplateResponse(
        request,
        "compare.html",
        {
            "ar": lang == "ar",
            "page": page,
            "plans": comparisons.public_plans(),
            "others": comparisons.other_comparisons(slug),
        },
    )


@app.get("/services/{slug}", response_class=HTMLResponse)
async def service_page(slug: str, request: Request):
    from src.services import public_services

    service = public_services.get_service(slug)
    if service is None:
        raise HTTPException(404, "Service not found")
    lang = _page_lang(request)
    return templates.TemplateResponse(
        request,
        "service.html",
        {
            "ar": lang == "ar",
            "service": service,
            "related": public_services.related_services(service),
            "service_jsonld": public_services.service_jsonld(service, lang),
        },
    )


@app.get("/ai-agents-saudi-businesses", response_class=HTMLResponse)
async def intent_page(request: Request):
    """Search-intent landing page: 'AI agents for Saudi businesses'."""
    from src.services import catalog

    teams = []
    for key, pkg in catalog.PACKAGES.items():
        members = []
        for slug in catalog.PACKAGE_TEAMS.get(key, []):
            emp = catalog.get_employee(slug)
            if emp:
                members.append({"slug": slug, **emp})
        teams.append(
            {
                "key": key,
                "name": pkg["name"],
                "name_en": pkg["name_en"],
                "price": pkg["price"],
                "tagline": pkg["tagline"],
                "tagline_en": pkg["tagline_en"],
                "members": members,
            }
        )
    return templates.TemplateResponse(
        request,
        "intent_agents.html",
        {
            "teams": teams,
            "agent_count": len(catalog.EMPLOYEES),
            "agents": [
                {"slug": slug, **emp} for slug, emp in catalog.EMPLOYEES.items()
            ],
        },
    )


@app.get("/solutions/{slug}", response_class=HTMLResponse)
async def sector_solution_page(request: Request, slug: str):
    """Arabic sector landing page: /ar/solutions/<slug>. /en/ serves the same page and canonicalises to /ar/."""
    from src.services import sector_pages

    page = sector_pages.build_page(slug)
    if page is None:
        raise HTTPException(404, "Not Found")
    return templates.TemplateResponse(request, "sector_solution.html", {"page": page})


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_page(request: Request):
    return templates.TemplateResponse(request, "privacy.html")


@app.get("/data-deletion", response_class=HTMLResponse)
async def data_deletion_page(request: Request):
    return templates.TemplateResponse(request, "data_deletion.html")


@app.get("/terms", response_class=HTMLResponse)
async def terms_page(request: Request):
    return templates.TemplateResponse(request, "terms.html")


@app.get("/pricing", response_class=HTMLResponse)
async def pricing_page(request: Request):
    """A real pricing page (SEO/ads landing): plans, enterprise, setup fees, add-ons."""
    return templates.TemplateResponse(
        request,
        "pricing.html",
        {**(await _pricing_context()), "ar": _page_lang(request) == "ar"},
    )


@app.get("/refund-policy", response_class=HTMLResponse)
async def refund_policy_page(request: Request):
    from src.services import catalog, policies

    return templates.TemplateResponse(
        request,
        "refund_policy.html",
        {
            "ar": _page_lang(request) == "ar",
            "refund_consent_ar": policies.REFUND_CONSENT_AR,
            "refund_consent_en": policies.REFUND_CONSENT_EN,
            "setup_guarantee": catalog.SETUP_GUARANTEE,
        },
    )


@app.get("/about", response_class=HTMLResponse)
async def about_page(request: Request):
    from src.services import testimonials as _testimonials

    return templates.TemplateResponse(
        request,
        "about.html",
        {
            "ar": _page_lang(request) == "ar",
            "testimonials": _testimonials.load(),
            "case_studies": __import__("src.services.case_studies", fromlist=["load"]).load(),
        },
    )


def _public_page(request: Request, template: str, context: dict):
    context = {"ar": _page_lang(request) == "ar", **context}
    return templates.TemplateResponse(request, template, context)


@app.get("/status", response_class=HTMLResponse, include_in_schema=False)
async def status_page(request: Request):
    from src.services.public_status import snapshot

    payload = await snapshot(request.app)
    response = _public_page(request, "status.html", {"status": payload})
    response.headers["Cache-Control"] = "public, max-age=30"
    return response


@app.get("/api/status", include_in_schema=False)
async def public_status_json(request: Request):
    from src.services.public_status import snapshot

    payload = await snapshot(request.app)
    return JSONResponse(payload, headers={"Cache-Control": "public, max-age=30"})


@app.get("/changelog", response_class=HTMLResponse, include_in_schema=False)
async def changelog_page(request: Request):
    from src.services.changelog_data import KINDS, RELEASES

    return _public_page(request, "changelog.html", {"releases": RELEASES, "kinds": KINDS})


@app.get("/sla", response_class=HTMLResponse, include_in_schema=False)
async def sla_page(request: Request):
    from src.services import catalog, sla

    plans = []
    for key in catalog.PACKAGE_ORDER:
        pkg = catalog.PACKAGES[key]
        reply = sla.RESPONSE_BY_PLAN[key]
        plans.append({
            "key": key,
            "name": pkg["name"],
            "name_en": pkg["name_en"],
            "price": pkg["price"],
            "response_ar": reply["ar"],
            "response_en": reply["en"],
        })
    return _public_page(request, "sla.html", {
        "review": sla.OWNER_REVIEW_REQUIRED,
        "uptime": sla.UPTIME_PERCENT,
        "plans": plans,
        "credits": sla.CREDITS,
        "window_ar": sla.SUPPORT_WINDOW_AR,
        "window_en": sla.SUPPORT_WINDOW_EN,
        "cap_ar": sla.CREDIT_CAP_AR,
        "cap_en": sla.CREDIT_CAP_EN,
        "exclusions_ar": sla.EXCLUSIONS_AR,
        "exclusions_en": sla.EXCLUSIONS_EN,
        "incident_ar": sla.INCIDENT_AR,
        "incident_en": sla.INCIDENT_EN,
        "escalation_ar": sla.ESCALATION_AR,
        "escalation_en": sla.ESCALATION_EN,
        "review_cycle_ar": sla.REVIEW_CYCLE_AR,
        "review_cycle_en": sla.REVIEW_CYCLE_EN,
    })


@app.get("/portfolio", response_class=HTMLResponse, include_in_schema=False)
async def portfolio_page(request: Request):
    from src.services import portfolio

    return _public_page(request, "portfolio.html", {"stores": portfolio.demo_stores()})


@app.get("/partnerships", response_class=HTMLResponse, include_in_schema=False)
async def partnerships_page(request: Request):
    from src.services import partnerships

    return _public_page(request, "partnerships.html", {
        "live": partnerships.live_integrations(),
        "planned": partnerships.planned_integrations(),
        "offer": partnerships.white_label(),
    })


_DOCS_ROBOTS = "noindex, nofollow"


@app.get("/docs", response_class=HTMLResponse, include_in_schema=False)
async def public_api_docs(request: Request):
    response = _public_page(request, "api_docs.html", {})
    response.headers["X-Robots-Tag"] = _DOCS_ROBOTS
    return response


@app.get("/redoc", response_class=HTMLResponse, include_in_schema=False)
async def public_api_redoc(request: Request):
    response = _public_page(request, "redoc.html", {})
    response.headers["X-Robots-Tag"] = _DOCS_ROBOTS
    return response


@app.get("/openapi.json", include_in_schema=False)
async def public_openapi():
    from src.services.public_openapi import build_spec

    return JSONResponse(
        build_spec(),
        headers={
            "Cache-Control": "public, max-age=300",
            "X-Robots-Tag": _DOCS_ROBOTS,
        },
    )


@app.get("/signup", include_in_schema=False)
async def signup_redirect():
    return RedirectResponse(
        "/portal",
        status_code=301,
        headers={"Cache-Control": "public, max-age=86400"},
    )


_BRAND_DIR = Path(__file__).resolve().parent / "web" / "brand"
_BRAND_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".ico": "image/x-icon"}


@lru_cache(maxsize=16)
def _brand_bytes(name: str) -> bytes | None:
    """Raster brand assets are stored base64-encoded (text) in src/web/brand."""
    import base64

    path = _BRAND_DIR / f"{name}.b64"
    if "/" in name or not path.is_file():
        return None
    return base64.b64decode(path.read_text(encoding="ascii"))


def _brand_response(name: str):
    data = _brand_bytes(name)
    if data is None:
        raise HTTPException(status_code=404)
    return Response(
        content=data,
        media_type=_BRAND_TYPES.get(Path(name).suffix, "application/octet-stream"),
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return _brand_response("favicon.ico")


@app.get("/apple-touch-icon.png", include_in_schema=False)
@app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
async def apple_touch_icon():
    """iOS requests these at the site root; serve the current logo icon."""
    return _brand_response("apple-touch-icon.png")


@app.get("/brand/{name}", include_in_schema=False)
async def brand_asset(name: str):
    return _brand_response(name)


_SERVICE_WORKER = Path(__file__).resolve().parent / "web" / "static" / "sw.js"


@app.get("/sw.js", include_in_schema=False)
async def service_worker():
    """The installable-app service worker. Served from the root so its scope is
    the whole site; no-cache so a fix (or its kill switch) reaches every phone
    on the next visit."""
    return Response(
        content=_SERVICE_WORKER.read_bytes(),
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@app.get("/packages/{package_key}", response_class=HTMLResponse)
async def package_detail_page(package_key: str, request: Request):
    from src.services.demo_content import get_package_detail

    detail = get_package_detail(package_key)
    if not detail:
        raise HTTPException(404, "Package not found")
    return templates.TemplateResponse(request, "package.html", {"detail": detail})


@app.get("/portal", response_class=HTMLResponse)
async def client_portal_page(request: Request):
    from src.services import transfer

    # The checkout renders a WhatsApp escape hatch, so the number comes from the
    # same published contact source as the invoice rather than a second copy.
    from src.services import payments as _pm
    from src.services import funnel

    await funnel.track("portal_opened", request, {"lang": _request_locale(request)})
    return templates.TemplateResponse(
        request, "portal.html", {
            "contact": transfer.contact_channels(),
            "bank_transfer_enabled": _pm.customer_bank_transfer_enabled(),
            "paypal_customer_enabled": _pm.customer_paypal_enabled(),
        },
    )


@app.get("/consult", response_class=HTMLResponse)
async def consult_page(request: Request):
    return templates.TemplateResponse(request, "consult.html")


@app.get("/start", response_class=HTMLResponse)
async def saas_start_page(request: Request):
    """Landing with the live demo. Plans are the same three paid plans as /pricing
    (catalog.PACKAGES), with the portal's Moyasar checkout links. There is no free plan."""
    from src.services import catalog, checkout_link, saas_offer

    lang = _page_lang(request)
    plans = []
    for key, p in catalog.PACKAGES.items():
        monthly = catalog.plan_amount(key, "monthly") // 100
        annual_total = catalog.plan_amount(key, "annual") // 100
        plans.append({
            "key": key,
            "name": p["name"] if lang == "ar" else p["name_en"],
            "monthly": monthly,
            "annual": annual_total // 12,
            "annual_total": annual_total,
            "setup": catalog.setup_fee(key) // 100,
            "features": list(p["scope"] if lang == "ar" else p["scope_en"])[:5],
            "popular": key == "numuw",
            "href_monthly": checkout_link.subscribe_path(key),
            "href_annual": checkout_link.subscribe_path(key, billing="annual"),
        })
    saving = 0
    if plans and plans[0]["monthly"]:
        saving = round(100 - plans[0]["annual_total"] * 100 / (plans[0]["monthly"] * 12))
    return templates.TemplateResponse(request, "saas.html", {
        "ar": lang == "ar",
        "plans": plans,
        "annual_saving": saving,
        "whatsapp": saas_offer.PUBLIC_WHATSAPP,
    })


@app.get("/guide", response_class=HTMLResponse)
async def guide_page(request: Request):
    return templates.TemplateResponse(request, "guide.html")


@app.get("/docpack", response_class=HTMLResponse)
async def docpack_page(request: Request):
    """Public sales demo: one sample sheet becomes a PDF, a workbook, and a deck."""
    return templates.TemplateResponse(
        request, "docpack.html", {"ar": _page_lang(request) == "ar"}
    )


@app.get("/early-access", response_class=HTMLResponse)
async def early_access_page(request: Request):
    from src.services import catalog

    agent_count = catalog.AGENT_COUNT
    return templates.TemplateResponse(
        request,
        "early_access.html",
        {
            "agent_count": agent_count,
            "packages": catalog.PACKAGES,
        },
    )


@app.get("/agents", response_class=HTMLResponse)
async def agents_page(request: Request):
    from src.core.owner_auth import check_owner
    if not check_owner(request):
        return RedirectResponse("/login")
    import json
    from src.services.team_specialists import DEPS, authoring, preview

    from src.services.owner_team_center import role_cards
    from src.services.owner_readiness import GATES

    definitions = authoring()
    specialists = [{"key": key, "role": DEPS[key], **role} for key, role in definitions.items()]
    selected_key = request.query_params.get("specialist")
    selected = definitions.get(selected_key)
    result = preview(selected_key, selected["facts"]) if selected is not None else None
    return templates.TemplateResponse(request, "agents.html", {
        "active": "agents", "owner_specialists": specialists,
        "owner_role_cards": role_cards(), "readiness_gates": GATES,
        "selected_specialist": selected_key if selected is not None else None,
        "specialist_result": result,
        "specialist_json": json.dumps(result, ensure_ascii=False, indent=2) if result else None,
    }, headers={"Cache-Control": "private, no-store"})


@app.get("/workflows", response_class=HTMLResponse)
async def workflows_page(request: Request):
    from src.core.owner_auth import check_owner
    if not check_owner(request):
        return RedirectResponse("/login")
    return templates.TemplateResponse(request, "workflows.html")


@app.get("/schedules", response_class=HTMLResponse)
async def schedules_page(request: Request):
    from src.core.owner_auth import check_owner
    if not check_owner(request):
        return RedirectResponse("/login")
    return templates.TemplateResponse(request, "schedules.html")


@app.get("/executions", response_class=HTMLResponse)
async def executions_page(request: Request):
    from src.core.owner_auth import check_owner
    if not check_owner(request):
        return RedirectResponse("/login")
    return templates.TemplateResponse(request, "executions.html")


@app.get("/company", response_class=HTMLResponse)
async def company_page(request: Request):
    from src.core.owner_auth import check_owner
    if not check_owner(request):
        return RedirectResponse("/login")
    return templates.TemplateResponse(request, "company.html", {"active": "company"})


# Fields the owner console needs but that must never reach an anonymous
# caller: model routing, which agents are internal machinery, employee
# numbers, and the interview script.
_AGENT_INTERNAL_FIELDS = ("default_model", "is_system", "employee_no", "questions")


@app.get("/api/agents")
async def list_agents(request: Request, category: Optional[str] = None):
    from src.core.agent_registry import AgentCategory
    from src.core.owner_auth import check_owner
    from src.services import catalog

    is_owner = check_owner(request)
    cat = AgentCategory(category) if category else None
    agents = await app.state.agent_registry.list_agents(cat)
    result = []
    for a in agents:
        emp = catalog.get_employee(a.slug) or {}
        item = {
            "slug": a.slug,
            "name": a.name,
            "description": a.description,
            "category": a.category,
            "title_ar": emp.get("title_ar", a.name),
            "title_en": emp.get("title_en", a.name),
            "dept": emp.get("dept", ""),
            "intro_ar": emp.get("intro_ar", a.description),
            "intro_en": emp.get("intro_en", a.description),
        }
        if is_owner:
            item.update(
                {
                    "default_model": a.default_model,
                    "is_system": a.is_system,
                    "employee_no": emp.get("no", ""),
                    "questions": emp.get("questions", []),
                }
            )
        result.append(item)
    return {"agents": result}


# A provider that is out of credit or holding a revoked key makes every agent
# look alive in the registry while none of them can answer. One cached
# round-trip per provider is what separates "registered" from "actually works".
_PROVIDER_PROBE_CACHE: dict = {}
_PROVIDER_PROBE_TTL = 120.0


async def _probe_provider(provider: str, model_spec: str) -> dict:
    cached = _PROVIDER_PROBE_CACHE.get(provider)
    now = time.monotonic()
    if cached and now - cached[0] < _PROVIDER_PROBE_TTL:
        return cached[1]

    outcome = {"provider": provider, "model": model_spec, "reachable": False, "detail": ""}
    try:
        from src.core.model_provider import ModelRequest

        started = time.monotonic()
        await app.state.model_provider.complete(
            model_spec, ModelRequest(prompt="ping", system_prompt="", max_tokens=1)
        )
        outcome["reachable"] = True
        outcome["latency_ms"] = int((time.monotonic() - started) * 1000)
    except Exception as e:
        # Type only: the message is where a provider may echo its own key.
        outcome["detail"] = type(e).__name__

    _PROVIDER_PROBE_CACHE[provider] = (now, outcome)
    return outcome


@app.get("/api/owner/agents/status", dependencies=[Depends(require_owner_api)])
async def owner_agents_status(limit: int = 500):
    """What the owner actually asked for: is each agent working, or not."""
    import asyncio

    from sqlalchemy import desc, select

    from src.core.model_provider import ModelSpec
    from src.models import WorkflowExecution
    from src.services import catalog

    agents = await app.state.agent_registry.list_agents()

    async with app.state.session_factory() as session:
        rows = (
            await session.execute(
                select(WorkflowExecution)
                .order_by(desc(WorkflowExecution.created_at))
                .limit(limit)
            )
        ).scalars().all()

    history: dict = {
        slug: dict(values) for slug, values in _AGENT_RUN_FALLBACK.items()
    }
    for e in rows:
        h = history.setdefault(
            e.workflow_id, {"runs": 0, "failures": 0, "last_status": None, "last_at": None}
        )
        h["runs"] += 1
        if e.status == "failed":
            h["failures"] += 1
        if e.created_at and (h["last_at"] is None or e.created_at > h["last_at"]):
            h["last_at"] = e.created_at
            h["last_status"] = e.status

    providers: dict = {}
    for a in agents:
        spec = getattr(a, "default_model", "") or ""
        try:
            providers.setdefault(ModelSpec.parse(spec).provider.value, spec)
        except Exception:
            continue

    probes = await asyncio.gather(
        *[_probe_provider(p, s) for p, s in providers.items()]
    )
    reach = {p["provider"]: p for p in probes}

    items = []
    for a in agents:
        emp = catalog.get_employee(a.slug) or {}
        h = history.get(a.slug, {})
        spec = getattr(a, "default_model", "") or ""
        try:
            provider = ModelSpec.parse(spec).provider.value
        except Exception:
            provider = ""

        runs, failures = h.get("runs", 0), h.get("failures", 0)
        if failures and runs and failures >= runs:
            state = "failing"
        elif runs:
            state = "healthy"
        else:
            state = "idle"

        items.append(
            {
                "slug": a.slug,
                "name": a.name,
                "title_ar": emp.get("title_ar", a.name),
                "dept": emp.get("dept", ""),
                "is_system": getattr(a, "is_system", False),
                "default_model": spec,
                "provider": provider,
                "provider_reachable": bool(reach.get(provider, {}).get("reachable")),
                "state": state,
                "runs": runs,
                "failures": failures,
                "last_status": h.get("last_status"),
                "last_at": h["last_at"].isoformat() if h.get("last_at") else None,
            }
        )

    return {
        "summary": {
            "total": len(items),
            "healthy": sum(1 for i in items if i["state"] == "healthy"),
            "failing": sum(1 for i in items if i["state"] == "failing"),
            "idle": sum(1 for i in items if i["state"] == "idle"),
            "providers_total": len(probes),
            "providers_reachable": sum(1 for p in probes if p.get("reachable")),
        },
        "providers": list(probes),
        "agents": items,
    }


@app.get("/api/agents/{slug}", dependencies=[Depends(require_owner_api)])
async def get_agent(slug: str):
    agent = await app.state.agent_registry.get_agent(slug)
    if not agent:
        raise HTTPException(404, "Agent not found")
    return agent.model_dump()


class AgentUpsertRequest(BaseModel):
    name: str
    slug: Optional[str] = None
    description: str = ""
    category: str = "general"
    default_model: Optional[str] = None
    default_parameters: dict = {}


@app.post("/api/agents", dependencies=[Depends(require_owner_api)])
async def create_agent(request: AgentUpsertRequest):
    from src.core.agent_registry import AgentCategory, AgentDefinition, PromptTemplate

    slug = (request.slug or request.name.strip()).lower().replace(" ", "-")
    if await app.state.agent_registry.get_agent(slug):
        raise HTTPException(409, "Agent with this slug already exists")
    cat = _agent_category(request.category)
    templates = {
        "default": PromptTemplate(
            name="default",
            version=1,
            template_text=(
                "You are {name}, part of the Al-Narjis AI team. "
                "Concentrate on the single assignment below and deliver direct, practical value.\n\n"
                "Business context:\n{{ context or 'No context provided.' }}\n\n"
                "Assignment:\n{{ task or 'Help with your specialty.' }}"
            ),
            variables=["context", "task"],
            is_default=True,
        )
    }
    defn = AgentDefinition(
        slug=slug,
        name=request.name.strip() or slug,
        description=request.description or "",
        category=cat,
        default_model=(request.default_model or get_settings().moonshot_default_model),
        default_parameters=request.default_parameters or {},
        prompt_templates=templates,
    )
    agent = await app.state.agent_registry.upsert_agent(defn)
    return agent.model_dump()


@app.put("/api/agents/{slug}", dependencies=[Depends(require_owner_api)])
async def update_agent(slug: str, request: AgentUpsertRequest):
    from src.core.agent_registry import AgentDefinition, AgentCategory

    existing = await app.state.agent_registry.get_agent(slug)
    if not existing:
        raise HTTPException(404, "Agent not found")
    new_slug = (request.slug or slug).strip() if request.slug else slug
    if new_slug != slug and await app.state.agent_registry.get_agent(new_slug):
        raise HTTPException(409, "Agent with this slug already exists")
    defn = AgentDefinition(
        slug=new_slug,
        name=request.name.strip() or existing.name,
        description=request.description if request.description is not None else existing.description,
        category=_agent_category(request.category) if request.category else existing.category,
        default_model=request.default_model or existing.default_model,
        default_parameters=request.default_parameters or existing.default_parameters,
        prompt_templates=existing.prompt_templates,
        is_system=existing.is_system,
        created_by=existing.created_by,
    )
    agent = await app.state.agent_registry.upsert_agent(defn)
    if new_slug != slug:
        await app.state.agent_registry.delete_agent(slug)
    return agent.model_dump()


@app.delete("/api/agents/{slug}", dependencies=[Depends(require_owner_api)])
async def delete_agent(slug: str):
    ok = await app.state.agent_registry.delete_agent(slug)
    if not ok:
        raise HTTPException(404, "Agent not found")
    return {"success": True}


def _agent_category(value: str):
    from src.core.agent_registry import AgentCategory
    try:
        return AgentCategory(value.lower())
    except ValueError:
        raise HTTPException(400, f"Unknown category: {value}")


@app.post("/api/agents/{slug}/run", dependencies=[Depends(require_owner_api)])
async def run_agent(slug: str, request: AgentRunRequest, http_request: Request):
    agent = await app.state.agent_registry.get_agent(slug)
    if not agent:
        raise HTTPException(404, "Agent not found")

    tmpl = agent.prompt_templates.get(request.prompt_template)
    if not tmpl:
        raise HTTPException(404, "Prompt template not found")

    rendered = app.state.prompt_engine.render(tmpl.template_text, request.input_data)

    from datetime import datetime, timezone
    from src.services import agent_runtime

    started = datetime.now(timezone.utc)
    locale = http_request.cookies.get(_LOCALE_COOKIE, "ar")
    try:
        response = await agent_runtime.execute(
            app.state.model_provider,
            agent,
            prompt=rendered.user_prompt,
            system_prompt=rendered.system_prompt,
            locale=locale,
            quality_gate=True,
        )
    except Exception as e:
        await _record_agent_run(
            agent.slug, "failed", started, type(e).__name__, None
        )
        raise

    await _record_agent_run(
        agent.slug, "completed", started, None, response.latency_ms
    )
    return {
        "content": response.content,
        "structured_output": response.structured_output,
        "tokens_used": response.tokens_used,
        "latency_ms": response.latency_ms,
        "model": response.model,
    }


@app.get("/api/workflows", dependencies=[Depends(require_owner_api)])
async def list_workflows(limit: int = 100, offset: int = 0):
    from src.models import Workflow as DBWorkflow
    from sqlalchemy import select, desc

    async with app.state.session_factory() as session:
        result = await session.execute(
            select(DBWorkflow).order_by(desc(DBWorkflow.created_at)).limit(limit).offset(offset)
        )
        workflows = result.scalars().all()
        return {"workflows": [
            {
                "id": str(w.id),
                "slug": w.slug,
                "name": w.name,
                "description": w.description,
                "definition": w.definition,
                "version": w.version,
                "is_active": w.is_active,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            } for w in workflows
        ]}


class WorkflowUpsertRequest(BaseModel):
    name: str
    slug: str
    description: Optional[str] = None
    definition: dict


def _workflow_json(wf) -> dict:
    return {
        "id": str(wf.id),
        "slug": wf.slug,
        "name": wf.name,
        "description": wf.description,
        "definition": wf.definition,
        "version": wf.version,
        "is_active": wf.is_active,
        "created_at": wf.created_at.isoformat() if wf.created_at else None,
    }


async def _get_workflow(session, slug):
    from src.models import Workflow as DBWorkflow
    from sqlalchemy import select
    return (await session.execute(select(DBWorkflow).where(DBWorkflow.slug == slug))).scalar_one_or_none()


@app.post("/api/workflows", dependencies=[Depends(require_owner_api)])
async def create_workflow(request: WorkflowUpsertRequest):
    from src.models import Workflow as DBWorkflow

    slug = request.slug.strip()
    async with app.state.session_factory() as session:
        if await _get_workflow(session, slug):
            raise HTTPException(409, "Workflow with this slug already exists")
        wf = DBWorkflow(
            slug=slug,
            name=request.name.strip(),
            description=request.description,
            definition=request.definition,
            version=1,
            is_active=True,
        )
        session.add(wf)
        await session.commit()
        await session.refresh(wf)
    return _workflow_json(wf)


@app.get("/api/workflows/{slug}", dependencies=[Depends(require_owner_api)])
async def get_workflow(slug: str):
    async with app.state.session_factory() as session:
        wf = await _get_workflow(session, slug)
    if not wf:
        raise HTTPException(404, "Workflow not found")
    return _workflow_json(wf)


@app.put("/api/workflows/{slug}", dependencies=[Depends(require_owner_api)])
async def update_workflow(slug: str, request: WorkflowUpsertRequest):
    new_slug = request.slug.strip()
    async with app.state.session_factory() as session:
        wf = await _get_workflow(session, slug)
        if not wf:
            raise HTTPException(404, "Workflow not found")
        if new_slug != slug and await _get_workflow(session, new_slug):
            raise HTTPException(409, "Workflow with this slug already exists")
        if request.definition != wf.definition:
            wf.version += 1
        wf.slug = new_slug
        wf.name = request.name.strip()
        wf.description = request.description
        wf.definition = request.definition
        await session.commit()
        await session.refresh(wf)
    return _workflow_json(wf)


@app.delete("/api/workflows/{slug}", dependencies=[Depends(require_owner_api)])
async def delete_workflow(slug: str):
    async with app.state.session_factory() as session:
        wf = await _get_workflow(session, slug)
        if not wf:
            raise HTTPException(404, "Workflow not found")
        await session.delete(wf)
        await session.commit()
    return {"success": True}


# ---------------- Client Portal (System 1: package -> dormant team -> wake -> interview) ----------------

@app.get("/api/portal/packages")
async def portal_packages(line: str = ""):
    """Managed tiers by default; ?line=self lists the self-serve plans from /start."""
    from src.services import catalog

    icons = {"bidaya": "fas fa-comments", "numuw": "fas fa-seedling", "sharikat": "fas fa-building"}
    result = []
    source = ({k: catalog.SELF_SERVE[k] for k in catalog.SELF_SERVE_ORDER} if line == "self"
              else catalog.PACKAGES)
    for key, p in source.items():
        result.append({
            "key": key,
            "name": p["name"],
            "name_en": p["name_en"],
            "price": p["price"],
            "tagline": p["tagline"],
            "tagline_en": p["tagline_en"],
            "icon": icons.get(key, "fa-robot"),
            "amount": p["amount"],
            "annual_amount": catalog.plan_amount(key, "annual"),
            "setup_fee": p["setup_fee"],
            "limits": p["limits"],
            "recommended": key in (catalog.RECOMMENDED_PACKAGE, "ss_growth"),
            "features": p["scope"],
            "features_en": p["scope_en"],
            "coming": p.get("coming", []),
            "coming_en": p.get("coming_en", []),
        })
    return {
        "packages": result,
        "enterprise": None,
        "addon": {**catalog.ADDON_AGENT, "max": catalog.MAX_ADDON_AGENTS},
        "usage_addons": catalog.USAGE_ADDONS,
        **({"founding_offer": catalog.FOUNDING_OFFER, "founding": await _founding_status_safe()}
           if catalog.founding_enabled() else {}),
        "usage_packs_max": catalog.MAX_USAGE_PACKS,
        "setup_guarantee": catalog.SETUP_GUARANTEE,
        "billing_periods": catalog.BILLING_PERIODS,
    }


async def _founding_status_safe() -> dict:
    """Founding seats for public pages; falls back to "unknown" without a DB."""
    from src.services import catalog, founding

    try:
        async with app.state.session_factory() as session:
            return await founding.status(session)
    except Exception:
        return {**catalog.FOUNDING_OFFER, "seats_total": catalog.FOUNDING_OFFER["seats"],
                "seats_used": None, "seats_remaining": None, "available": False}


class LiveDemoChatRequest(BaseModel):
    session_id: str = Field(default="", max_length=64)
    text: str = Field(..., min_length=1, max_length=1000)


@app.get("/voice", response_class=HTMLResponse)
async def voice_page(request: Request):
    """Public live voice agent. Arabic at /ar/voice, English at /en/voice."""
    from src.services.voice_live import render_page

    return HTMLResponse(render_page(_page_lang(request)))


@app.get("/api/voice/status")
async def voice_status(request: Request):
    from src.services.voice_live import status_payload
    from src.utils.net import client_ip

    return JSONResponse(
        status_payload(client_ip(request)),
        headers={"Cache-Control": "no-store"},
    )


class VoiceReplyTurn(BaseModel):
    role: str = "user"
    content: str = ""


class VoiceReplyRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)
    lang: str = "ar"
    history: list[VoiceReplyTurn] = Field(default_factory=list)


@app.post("/api/voice/reply")
async def voice_reply(body: VoiceReplyRequest, request: Request):
    """Spoken-advisor reply from the same model chain as the site chat.

    The browser listens and speaks. This endpoint only returns text.
    """
    from src.core.model_provider import ModelRequest
    from src.services.voice_live import page_lang, reply_prompt, spoken_reply_text, spoken_system_prompt
    from src.utils.rate_limit import rate_limit_voice_reply

    rate_limit_voice_reply(request)
    lang = page_lang(body.lang)
    history = [{"role": turn.role, "content": turn.content} for turn in body.history]
    model_request = ModelRequest(
        prompt=reply_prompt(body.text, history),
        system_prompt=spoken_system_prompt(lang),
        temperature=0.2,
        # Thinking models spend part of the budget before the answer; 220 cut
        # replies mid-sentence ("أسعار باقات"). The prompt still keeps it short.
        max_tokens=800,
        metadata=_consult_model_metadata(),
    )
    try:
        response = await app.state.model_provider.complete_with_fallback("gemini", model_request)
    except Exception:
        return JSONResponse(
            {"ok": False, "reason": "upstream", "reply": ""},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )
    reply = spoken_reply_text(getattr(response, "content", ""), lang)
    if not reply:
        return JSONResponse(
            {"ok": False, "reason": "upstream", "reply": ""},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        {"ok": True, "reply": reply, "lang": lang},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/voice/session")
async def voice_session(request: Request):
    """Grant one live call. Does not spend a slot when xAI cannot start."""
    from src.services.voice_live import open_session
    from src.utils.net import client_ip

    payload = await open_session(client_ip(request), request.query_params.get("lang") or "ar")
    if payload.get("ok"):
        code = 200
    elif payload.get("reason") in ("unconfigured", "upstream"):
        code = 503
    else:
        code = 429
    headers = {"Cache-Control": "no-store"}
    retry = payload.get("retry_after")
    if retry:
        headers["Retry-After"] = str(retry)
    return JSONResponse(payload, status_code=code, headers=headers)


@app.get("/api/live-demo")
async def live_demo_info():
    from src.services import live_demo

    return live_demo.info()


@app.post("/api/live-demo/chat")
async def live_demo_chat(request: Request, body: LiveDemoChatRequest):
    """Public «جرّب الوكيل الآن» chat: fictional clinic, tenant reply agent, no payments, 24h retention."""
    from src.services import live_demo
    from src.utils.rate_limit import client_ip

    ok, retry = live_demo.check_rate(client_ip(request))
    if not ok:
        raise HTTPException(429, detail={"error": "Too many demo messages", "retry_after_seconds": retry},
                            headers={"Retry-After": str(retry)})
    async with app.state.session_factory() as session:
        return await live_demo.chat(session, body.session_id, body.text)


@app.get("/api/portal/packages/{package_key}/demo")
async def portal_package_demo(package_key: str):
    from src.services.demo_content import get_package_detail

    detail = get_package_detail(package_key)
    if not detail:
        raise HTTPException(404, "Package not found")
    return detail


class PortalProjectCreate(BaseModel):
    client_name: str
    phone: str
    email: Optional[str] = None
    package: str
    billing_period: Literal["monthly", "annual"] = "monthly"
    # Agents the CEO diagnosis recommended (?agents=a,b) and paid add-ons.
    agents: Optional[list[str]] = None
    addons: int = 0


@app.post("/api/portal/projects")
async def portal_create_project(request: PortalProjectCreate):
    from src.services import catalog
    from src.models import ClientProject, ClientAgent

    if not catalog.is_billable(request.package):
        raise HTTPException(400, "Unknown package")

    async with app.state.session_factory() as session:
        project = ClientProject(
            client_name=request.client_name.strip(),
            phone=request.phone.strip(),
            email=request.email,
            package=request.package,
            billing_period=request.billing_period,
            status="pending",
        )
        session.add(project)
        await session.flush()

        addons = max(0, min(int(request.addons or 0), catalog.MAX_ADDON_AGENTS))
        project.addon_agents = addons
        for slug in catalog.staff_team(request.package, addons, preferred=request.agents or []):
            session.add(ClientAgent(project_id=project.id, slug=slug, status="dormant"))
        await session.commit()
        await session.refresh(project)

        payload = await portal_project_payload(session, project)
    # The creator gets the portal session for this project (the UUID alone is no
    # longer a credential; see src/core/portal_auth.py).
    from src.core import portal_auth

    return portal_auth.set_session_cookie(JSONResponse(payload), project)


@app.get("/api/portal/projects/{project_id}")
async def portal_get_project(project_id: str, http_request: Request):
    from src.core.portal_auth import require_portal_project

    async with app.state.session_factory() as session:
        project = await require_portal_project(session, http_request, project_id)
        return await portal_project_payload(session, project)


class PortalAnswers(BaseModel):
    answers: dict
    # Optional client idempotency key (the portal sends one per click; the
    # Idempotency-Key header wins when both are present).
    run_id: Optional[str] = None


# Portal agent runs replayed by idempotency key: (project, slug, key) ->
# (monotonic time, response). A repeat of the same key inside the window gets
# the stored response; it never re-runs the model or re-sends the email.
PORTAL_RUN_IDEMPOTENCY_WINDOW_SECONDS = 15 * 60
_portal_run_replays: dict[tuple[str, str, str], tuple[float, dict]] = {}
_portal_run_locks: dict[tuple[str, str, str], asyncio.Lock] = {}


def _portal_run_key(project_id: str, slug: str, request: "PortalAnswers", http_request: Request):
    raw = (http_request.headers.get("Idempotency-Key") or request.run_id or "").strip()
    if not raw:
        return None
    return (str(project_id), slug, raw[:128])


@app.post("/api/portal/projects/{project_id}/agents/{slug}/wake")
async def portal_wake_agent(project_id: str, slug: str, http_request: Request):
    from src.services import catalog
    from src.models import ClientAgent, ClientProject
    from sqlalchemy import select
    from uuid import UUID
    from src.core.portal_auth import require_portal_project

    async with app.state.session_factory() as session:
        await require_portal_project(session, http_request, project_id)
        result = await session.execute(
            select(ClientAgent).where(
                ClientAgent.project_id == UUID(project_id),
                ClientAgent.slug == slug,
            )
        )
        agent = result.scalar_one_or_none()
        if not agent:
            raise HTTPException(404, "Agent not part of this project")

        project = (
            await session.execute(select(ClientProject).where(ClientProject.id == UUID(project_id)))
        ).scalar_one_or_none()
        if not project:
            raise HTTPException(404, "Project not found")
        if project.status != "active":
            raise HTTPException(402, "Subscription not active — activate your plan first")

        emp = catalog.get_employee(slug)
        defn = await app.state.agent_registry.get_agent(slug)
        if not emp or not defn:
            raise HTTPException(404, "Agent definition missing")

        agent.status = "interviewing"
        await session.commit()

        return {
            "agent": {
                "slug": slug,
                "no": emp["no"],
                "title_ar": emp["title_ar"],
                "title_en": emp["title_en"],
                "dept": emp["dept"],
                "intro_ar": emp["intro_ar"],
                "intro_en": emp["intro_en"],
                "recommendation": defn.description,
            },
            "questions": emp["questions"],
        }


@app.post("/api/portal/projects/{project_id}/agents/{slug}/run")
async def portal_run_agent(project_id: str, slug: str, request: PortalAnswers, http_request: Request):
    key = _portal_run_key(project_id, slug, request, http_request)
    if key is None:  # no key: every call is a deliberate new run
        return await _portal_run_agent(project_id, slug, request, http_request)
    # The session check runs before any replay so a key never leaks a result
    # across tenants.
    from src.core.portal_auth import require_portal_project

    async with app.state.session_factory() as _s:
        await require_portal_project(_s, http_request, project_id)
    lock = _portal_run_locks.setdefault(key, asyncio.Lock())
    async with lock:
        now = time.monotonic()
        for k, (at, _) in list(_portal_run_replays.items()):
            if now - at > PORTAL_RUN_IDEMPOTENCY_WINDOW_SECONDS:
                _portal_run_replays.pop(k, None)
                if k != key and not _portal_run_locks.get(k, lock).locked():
                    _portal_run_locks.pop(k, None)
        cached = _portal_run_replays.get(key)
        if cached:
            return {**cached[1], "replayed": True}
        response = await _portal_run_agent(project_id, slug, request, http_request)
        _portal_run_replays[key] = (time.monotonic(), response)
        return response


async def _portal_run_agent(project_id: str, slug: str, request: PortalAnswers, http_request: Request):
    from src.models import ClientAgent, ClientProject
    from sqlalchemy import select
    from uuid import UUID
    from src.core.portal_auth import require_portal_project

    async with app.state.session_factory() as session:
        await require_portal_project(session, http_request, project_id)
        result = await session.execute(
            select(ClientAgent).where(
                ClientAgent.project_id == UUID(project_id),
                ClientAgent.slug == slug,
            )
        )
        agent = result.scalar_one_or_none()
        if not agent:
            raise HTTPException(404, "Agent not part of this project")

        project = (
            await session.execute(select(ClientProject).where(ClientProject.id == UUID(project_id)))
        ).scalar_one_or_none()
        if not project:
            raise HTTPException(404, "Project not found")
        if project.status != "active":
            raise HTTPException(402, "Subscription not active — activate your plan first")

        agent_def = await app.state.agent_registry.get_agent(slug)
        if not agent_def:
            raise HTTPException(404, "Agent definition missing")

        agent.answers = request.answers
        agent.status = "running"
        await session.commit()

        tmpl = agent_def.prompt_templates.get("default")
        if not tmpl:
            raise HTTPException(404, "Prompt template not found")

        from src.services import agent_brief, catalog as _catalog

        variables = agent_brief.build_variables(tmpl.template_text, request.answers, project.client_name)
        rendered = app.state.prompt_engine.render(tmpl.template_text, variables)
        brief = agent_brief.brief_block(
            request.answers, (_catalog.EMPLOYEES.get(slug) or {}).get("questions"), project.client_name
        )

        from src.services import agent_tools as _tools, agent_runtime
        tool_context = await _tools.run_context(session, slug, project, request.answers)

        locale = http_request.cookies.get(_LOCALE_COOKIE, "ar")
        lang_instruction = (
            "Respond in natural, clear Saudi Arabic dialect (اللهجة السعودية البيضاء) unless the user"
            " explicitly asks for formal Arabic (الفصحى). Structure your answer clearly with headings."
            if locale == "ar" else
            "Respond in clear, fluent business English. Use proper terminology and"
            " structure your answer clearly with headings."
        )
        base_system = (
            rendered.system_prompt + "\n\n" + agent_brief.SAUDI_CONTEXT + "\n\n" + lang_instruction
        ).strip()
        from src.services import prompt_refiner

        _answers_text = "\n".join(
            f"{k}: {v}" for k, v in (request.answers or {}).items() if isinstance(v, (str, int, float)) and str(v).strip()
        )
        refined = await prompt_refiner.refine(
            _answers_text, provider=app.state.model_provider, audience="client",
            lang="en" if locale == "en" else "ar", context=project.client_name or "", allow_questions=False,
        )
        if refined["brief"]:
            brief = brief + "\n\n— Structured brief —\n" + refined["brief"]
        try:
            response = await agent_runtime.execute(
                app.state.model_provider,
                agent_def,
                prompt=rendered.user_prompt + brief,
                system_prompt=base_system,
                tool_context=tool_context,
                locale=locale,
                client_name=project.client_name,
                metadata={"project_id": str(project.id), "agent_slug": slug},
                quality_gate=True,
            )
        except Exception:
            agent.status = "failed"
            await session.commit()
            raise

        agent.result = response.content
        agent.status = "done"
        agent.result_emailed_at = None
        await session.commit()

        emailed = await _email_agent_result(project, slug, response.content)
        if emailed:
            from datetime import datetime as _dt, timezone as _tz

            agent.result_emailed_at = _dt.now(_tz.utc)
            await session.commit()

        payload = {"result": response.content, "status": "done", "emailed": emailed,
                   "emailed_to": project.email if emailed else None}
        docpack_payload = await _maybe_docpack(slug, request.answers, project, http_request)
        if docpack_payload is not None:
            payload["docpack"] = docpack_payload
        return payload


async def _maybe_docpack(slug: str, answers: dict | None, project, http_request: Request) -> dict | None:
    """Build a DocPack when one of the five file agents was explicitly asked.

    A failure here must not fail the text result the client is already waiting on.
    """
    from src.services.agent_tools import docpack_tool
    from src.utils.rate_limit import docpack_api_limiter
    from src.utils.net import client_ip

    if not docpack_tool.allowed(slug) or not docpack_tool.requested(answers):
        return None
    ok, _retry = docpack_api_limiter.check(f"{client_ip(http_request)}:/api/docpack")
    if not ok:
        return None
    try:
        brief = "\n".join(
            f"{key}: {value}"
            for key, value in (answers or {}).items()
            if key != "docpack" and value not in (None, "")
        )
        pack = await docpack_tool.build(
            slug=slug,
            brief=brief,
            model_provider=docpack_tool.usable_provider(getattr(app.state, "model_provider", None)),
            client_name=getattr(project, "client_name", "") or "",
        )
        pack_emailed = False
        if getattr(project, "email", None):
            pack_emailed = await docpack_tool.email_pack(project.email, pack)
        published = docpack_tool.publish(pack)
        published["emailed"] = pack_emailed
        for item in published["files"]:
            item["label"] = item["label_ar"]
        return published
    except Exception:
        logger.exception("docpack alongside agent run failed for %s", slug)
        return None


async def _email_agent_result(project, slug: str, content: str) -> bool:
    """Send an agent's result to the project's email. True only when the send
    succeeded; never raises (an email failure must not break the run)."""
    if not project.email or not content:
        return False
    try:
        from src.services import catalog as _cat, email_service

        name = (_cat.EMPLOYEES.get(slug) or {}).get("name") or slug
        subject = f"نتيجة عمل {name} — النرجس"
        return bool(await email_service.send_email(project.email, subject, content))
    except Exception:
        logger.exception("emailing agent result failed for project %s agent %s", project.id, slug)
        return False


async def portal_project_payload(session, project) -> dict:
    from src.models import ClientAgent
    from sqlalchemy import select
    from src.services import catalog

    result = await session.execute(
        select(ClientAgent).where(ClientAgent.project_id == project.id).order_by(ClientAgent.created_at)
    )
    rows = result.scalars().all()

    names = {}
    for row in rows:
        defn = await app.state.agent_registry.get_agent(row.slug)
        if defn:
            names[row.slug] = defn.name

    team = catalog.team_with_identity([r.slug for r in rows], names)
    for t in team:
        row = next((x for x in rows if x.slug == t["slug"]), None)
        if row:
            t["status"] = row.status
            t["done"] = bool(row.result)

    pkg = catalog.get_package(project.package) or {}
    return {
        "project_id": str(project.id),
        "package": project.package,
        "package_name": pkg.get("name", project.package),
        "package_en": pkg.get("name_en", project.package),
        "client_name": project.client_name,
        "status": project.status,
        "requires_payment": project.status != "active",
        "billing_period": getattr(project, "billing_period", None) or "monthly",
        "addon_agents": int(getattr(project, "addon_agents", 0) or 0),
        "current_period_end": project.current_period_end.isoformat() if getattr(project, "current_period_end", None) else None,
        "team": team,
    }


# ---------------- Smart Consultant (System 2: conversational solutions guide) ----------------

class ConsultMessage(BaseModel):
    role: str
    content: str


class ConsultRequest(BaseModel):
    messages: list[ConsultMessage]
    lang: Optional[str] = None


class CeoConsultRequest(BaseModel):
    problem: str
    lang: Optional[str] = None


@app.post("/api/ceo/consult", dependencies=[Depends(rate_limit_consult)])
async def ceo_consult(request: CeoConsultRequest, http_request: Request):
    """The CEO advisor: diagnose, staff with real agents, recommend a tier.

    Works without any API key (deterministic rules); a configured model chain
    only refines the wording and agent choice, and is validated against the
    catalog. The plan and its VAT-inclusive total are always computed here.
    """
    from src.services import ceo_advisor

    try:
        problem = ceo_advisor.validate_problem(request.problem)
    except ValueError:
        raise HTTPException(400, "Describe the problem in a sentence or two")
    locale = request.lang or http_request.cookies.get(_LOCALE_COOKIE, "ar")
    provider = getattr(app.state, "model_provider", None)
    from src.services import funnel

    lang = "en" if str(locale).startswith("en") else "ar"
    await funnel.track("ceo_problem_submitted", http_request, {"lang": lang})
    from src.services import prompt_refiner

    refined = await prompt_refiner.refine(problem, provider=provider, audience="visitor", lang=lang,
                                          allow_questions=False)
    result = await ceo_advisor.diagnose(problem, provider=provider, locale=locale, brief=refined["brief"])
    plan = result.get("plan") if isinstance(result, dict) else None
    if isinstance(plan, dict) and result.get("offer", True):
        await funnel.track("ceo_plan_recommended", http_request,
                           {"lang": lang, "plan": str(plan.get("key") or "")})
    return result


class DemoGenerateRequest(BaseModel):
    mode: str = "product"
    name: str = ""
    details: str = ""
    lang: Optional[str] = None


@app.post("/api/demo/generate", dependencies=[Depends(rate_limit_consult)])
async def demo_generate(body: DemoGenerateRequest, http_request: Request):
    """Public live demo: one product description or one customer reply.

    Shares the consult rate limit, so an anonymous visitor cannot burn credits.
    Falls back to a deterministic template when no model key is configured.
    """
    from src.services import saas_offer

    try:
        mode, name, details = saas_offer.validate_demo(body.mode, body.name, body.details)
    except ValueError:
        raise HTTPException(400, "Fill in the product name or the customer message")
    lang = body.lang or http_request.cookies.get(_LOCALE_COOKIE, "ar")
    provider = getattr(app.state, "model_provider", None)
    result = await saas_offer.generate_demo(mode, name, details, lang=lang, provider=provider)
    return result


class CeoTeamRunRequest(BaseModel):
    problem: str = ""
    lang: Optional[str] = None


@app.post("/api/ceo/team-run", dependencies=[Depends(rate_limit_consult), Depends(rate_limit_team_run)])
async def ceo_team_run(body: CeoTeamRunRequest, http_request: Request):
    """Public live run: the AI CEO assigns real agents, streamed as server-sent events."""
    from fastapi.responses import StreamingResponse
    from src.services import ceo_live

    lang = body.lang or http_request.cookies.get(_LOCALE_COOKIE, "ar")
    provider = getattr(app.state, "model_provider", None)

    async def events():
        async for event in ceo_live.run_team(body.problem, provider=provider, lang=lang):
            yield ceo_live.sse_line(event)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


class TeamCommandRequest(BaseModel):
    command: str = ""
    members: Optional[list[str]] = None
    lead_id: Optional[str] = None
    lang: Optional[str] = None
    # Owner's answers to the converter's clarifying questions; when present no
    # new questions are asked and the run starts.
    answers: Optional[str] = None


async def _team_client_brief(lead_id: Optional[str], lang: str) -> str:
    """A short client brief for the team: type, system, plan and what to ask for."""
    if not lead_id:
        return ""
    from uuid import UUID
    from sqlalchemy import select
    from src.models import AcquisitionLead
    from src.services.client_prep import prep_kit

    try:
        key = UUID(lead_id)
    except ValueError:
        return ""
    async with app.state.session_factory() as session:
        lead = (await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == key))).scalar_one_or_none()
        if not lead:
            return ""
        raw = lead.raw_data if isinstance(lead.raw_data, dict) else {}
        system = (raw.get("profile") or {}).get("system") if isinstance(raw.get("profile"), dict) else None
        kit = prep_kit(lead.segment, system, lead.suggested_package)
        name = lead.company_name or lead.contact_name or "—"
        status = lead.lead_status
    en = lang == "en"
    ask = "; ".join(a["en" if en else "ar"] for a in kit["ask"])
    if en:
        return (f"Client: {name}. Type: {kit['segment_en']}. Selling system: {kit['system_en']}. "
                f"Stage: {status}. Suggested plan: {kit['plan']['name_en']}. Still to collect: {ask}.")
    return (f"العميل: {name}. النوع: {kit['segment_ar']}. النظام: {kit['system_ar']}. "
            f"المرحلة: {status}. الباقة المقترحة: {kit['plan']['name_ar']}. ما زال مطلوبًا منه: {ask}.")


@app.post("/api/owner/team/command", dependencies=[Depends(require_owner_api)])
async def owner_team_command(body: TeamCommandRequest, http_request: Request):
    """Owner command center: the seven-member team runs one command, chained, streamed as SSE."""
    from fastapi.responses import StreamingResponse
    from src.services import team_command

    lang = "en" if (body.lang or http_request.cookies.get(_LOCALE_COOKIE, "ar")) == "en" else "ar"
    try:
        command = team_command.validate(body.command)
    except team_command.CommandError:
        raise HTTPException(422, "command too short")
    members = team_command.ordered_members(body.members)
    client = await _team_client_brief(body.lead_id, lang)
    provider = getattr(app.state, "model_provider", None)

    async def events():
        from src.services import prompt_refiner

        raw_answers = (body.answers or "").strip()[:2000]
        answered = bool(raw_answers)  # "—" = the owner chose to run without answering
        answers = "" if raw_answers in ("—", "-") else raw_answers
        refined = await prompt_refiner.refine(
            command + (f"\n\nإجابات المالك على الأسئلة:\n{answers}" if answers else ""),
            provider=provider, audience="owner", lang=lang, context=client, allow_questions=not answered,
        )
        if refined["questions"]:
            yield team_command_sse({"type": "clarify", "questions": refined["questions"]})
            return
        brief = refined["brief"] or (f"إجابات المالك:\n{answers}" if answers else "")
        ex = None
        try:
            async with app.state.session_factory() as session:
                ex = await team_command.start_record(session, command, ["director", *members, "quality"], body.lead_id, lang)
        except Exception:  # noqa: BLE001 - history is best effort; the run still streams
            ex = None
        if ex is not None:
            yield team_command_sse({"type": "run", "id": str(ex.id)})
        async for event in team_command.run(command, provider=provider, selected=members, client=client, lang=lang, brief=brief):
            if ex is not None:
                try:
                    async with app.state.session_factory() as session:
                        ex = await session.merge(ex)
                        await team_command.record_event(session, ex, event)
                except Exception:  # noqa: BLE001
                    pass
            yield team_command_sse(event)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def team_command_sse(event: dict) -> str:
    import json as _json
    return f"data: {_json.dumps(event, ensure_ascii=False)}\n\n"


@app.get("/api/owner/team/runs", dependencies=[Depends(require_owner_api)])
async def owner_team_runs(limit: int = 20):
    from sqlalchemy import desc, select
    from src.models import WorkflowExecution
    from src.services import team_command

    async with app.state.session_factory() as session:
        rows = (await session.execute(
            select(WorkflowExecution).where(WorkflowExecution.workflow_id == team_command.WORKFLOW_ID)
            .order_by(desc(WorkflowExecution.created_at)).limit(max(1, min(limit, 50)))
        )).scalars().all()
    return {"runs": [team_command.run_summary(r) for r in rows]}


@app.get("/api/owner/team/runs/{run_id}", dependencies=[Depends(require_owner_api)])
async def owner_team_run(run_id: str):
    from uuid import UUID
    from sqlalchemy import select
    from src.models import StepExecution, WorkflowExecution
    from src.services import team_command

    try:
        key = UUID(run_id)
    except ValueError:
        raise HTTPException(404, "Run not found")
    async with app.state.session_factory() as session:
        ex = (await session.execute(select(WorkflowExecution).where(
            WorkflowExecution.id == key, WorkflowExecution.workflow_id == team_command.WORKFLOW_ID))).scalar_one_or_none()
        if not ex:
            raise HTTPException(404, "Run not found")
        steps = (await session.execute(select(StepExecution).where(StepExecution.workflow_execution_id == key)
                                       .order_by(StepExecution.started_at))).scalars().all()
        return team_command.run_detail(ex, steps)


class SupportTicketRequest(BaseModel):
    name: str = ""
    email: str = ""
    question: str = ""
    consent: bool = False
    page: Optional[str] = None
    lang: Optional[str] = None


def _ticket_lang(body: "SupportTicketRequest", request: Request) -> str:
    # The page the visitor wrote from decides the reply language; a stale
    # locale cookie from another tab must not flip an Arabic visitor to English.
    if body.lang in ("ar", "en"):
        return body.lang
    page = (body.page or "").lower()
    if page == "/en" or page.startswith("/en/"):
        return "en"
    if page == "/ar" or page.startswith("/ar/"):
        return "ar"
    return "en" if request.cookies.get(_LOCALE_COOKIE) == "en" else "ar"


@app.post("/api/support/ticket", dependencies=[Depends(rate_limit_ticket)])
async def create_support_ticket(body: SupportTicketRequest, request: Request):
    """Human handoff from the site assistant: store a ticket, notify the owner."""
    from src.services import tickets

    lang = _ticket_lang(body, request)
    try:
        async with app.state.session_factory() as session:
            t = await tickets.create(session, name=body.name, email=body.email, question=body.question,
                                     consent=body.consent, lang=lang, page=body.page)
    except tickets.TicketError as exc:
        return JSONResponse(status_code=422, content={"ok": False, "field": exc.field})
    return {"ok": True, "reference": t.reference,
            "response_time": tickets.RESPONSE_TIME_EN if lang == "en" else tickets.RESPONSE_TIME_AR}


@app.get("/api/owner/tickets")
async def owner_list_tickets(request: Request):
    from src.core.owner_auth import check_owner
    from src.services import tickets

    if not check_owner(request):
        raise HTTPException(401, "owner only")
    async with app.state.session_factory() as session:
        return {"tickets": await tickets.list_recent(session)}


def _consult_model_metadata() -> dict:
    """Optional stronger model for the public consult only (not a secret).

    ``CONSULT_GEMINI_MODEL`` (e.g. a "pro" Gemini model) overrides the default
    flash model for this endpoint; unset keeps today's behaviour.
    """
    name = (os.getenv("CONSULT_GEMINI_MODEL") or "").strip()
    return {"gemini_model_override": name} if re.fullmatch(r"[A-Za-z0-9._\-/]{1,80}", name) else {}


def _consult_scope_line(line: str) -> str:
    """Plan feature text as the assistant may state it.

    The catalog no longer claims phone support or "official" invoices (owner
    decision, 24 Oct 2026). These rewrites stay as a guard in case old text
    reappears: support is via the site assistant and email, and invoices are
    ordinary invoices, not tax invoices.
    """
    line = re.sub(r"(?i)email and phone support", "Support via the site assistant and email (no phone support)", line)
    return re.sub(r"(?i)^official invoices$", "Ordinary invoices (not tax invoices; no VAT)", line)


_CONSULT_HANDOFF_AR = ("ما أقدر أأكد هذه المعلومة من مصادرنا الآن. أقدر أحوّلك لخدمة العملاء "
                       "ويرد عليك فريقنا بالبريد.")
_CONSULT_HANDOFF_EN = ("I can't confirm that from our sources right now. I can transfer you to customer service "
                       "and our team will reply by email.")


async def _consult_sources(history: list[dict]) -> list[dict]:
    """Top KB chunks of Al-Narjis's own KB for the latest visitor message (best effort)."""
    q = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
    if not q.strip():
        return []
    try:
        from src.services import rag

        from src.services.rag import site_kb

        async with app.state.session_factory() as session:
            hits = await rag.retrieve(session, q, project_id=None, k=3)
            await session.commit()  # lazy index backfill
        hits += await site_kb.retrieve(q, k=3)  # catalog facts (prices etc.), generated from catalog.py
        hits.sort(key=lambda h: -h["score"])
        return [h for h in hits if h["score"] >= rag.min_confidence()][:4]
    except Exception as exc:  # noqa: BLE001
        from src.utils.logger import get_logger

        get_logger(__name__).warning("consult: RAG retrieval failed (%s)", type(exc).__name__)
        return []


def _consult_visitor_numbers(history: list[dict]) -> str:
    """Numbers the visitor typed, plus their monthly (x30) form, as allowed facts.

    Echoing "50 messages a day = 1,500 a month" back is not a hallucination;
    refusing it was the main cause of over-refusal on plan questions.
    """
    from src.services.rag.generate import _AR_DIGITS, _NUM

    out: list[str] = []
    for m in history:
        if m.get("role") != "user":
            continue
        for n in _NUM.findall(str(m.get("content") or "").translate(_AR_DIGITS)):
            n = n.replace(",", "")
            out.append(n)
            try:
                if float(n) <= 100000:
                    out.append(str(int(float(n) * 30)))
            except ValueError:
                pass
    return " ".join(out)


# Small counting numbers (steps, days, list items, "24/7") are not price claims.
_CONSULT_SMALL_NUMBERS = " ".join(str(i) for i in range(0, 32))


def _consult_grounded(reply: str, hits: list[dict], packages_text: str, visitor_numbers: str = "") -> bool:
    from src.services import catalog as _cat
    from src.services.rag.generate import grounded
    # No public phone or email in the grounding facts: contact is via the site
    # assistant and work is delivered by email.
    facts = " ".join([packages_text, "https://alnarjisai.com", "/portal", "15",
                      repr(_cat.PACKAGES), repr(_cat.ADDON_AGENT), repr(_cat.USAGE_ADDONS),
                      repr(_cat.SETUP_GUARANTEE), str(_cat.MAX_ADDON_AGENTS),
                      _CONSULT_SMALL_NUMBERS, visitor_numbers])
    # Markdown list markers ("1." / "2)") at line start are not facts.
    reply = re.sub(r"(?m)^\s*\d{1,2}[.)]\s", "- ", reply)
    return grounded(reply, hits, extra_facts=facts)


@app.post("/api/consult", dependencies=[Depends(rate_limit_consult)])
async def consult_chat(request: ConsultRequest, http_request: Request):
    from src.core.model_provider import ModelRequest

    if not request.messages:
        raise HTTPException(400, "No messages")

    page_locale = request.lang if request.lang in ("ar", "en") else http_request.cookies.get(_LOCALE_COOKIE, "ar")

    history = []
    for m in request.messages[-12:]:
        role = "user" if m.role in ("user", "client") else "assistant"
        history.append({"role": role, "content": m.content})
    from src.core.karma_persona import mostly_arabic, reply_locale

    last_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
    locale = reply_locale(last_user, page_locale)
    try:
        from src.services.funnel_callback import note_consult_turn
        await note_consult_turn(app.state.session_factory, history)
    except Exception as exc:  # noqa: BLE001
        logger.warning("consult callback skipped (%s)", type(exc).__name__)

    from src.services import catalog as _catalog

    _pkgs = " | ".join(
        f"{p['name']} ({p['name_en']}): {p['price']} SAR/month"
        f"{' before VAT' if _vat_pm.vat_enabled() else ' (no VAT; operator not VAT-registered)'}, "
        + (f"plus a separate one-time setup fee of {int(p.get('setup_fee') or 0) // 100} SAR on the first "
           f"order (not part of the monthly price), charged on monthly and annual billing alike. "
           if int(p.get("setup_fee") or 0) else "no setup fee. ")
        + f"Specialist agents included: {', '.join(_catalog.EMPLOYEES[a]['title_en'] for a in _catalog.PACKAGE_TEAMS.get(k, []) if a in _catalog.EMPLOYEES and a != _catalog.CEO_SLUG)}. "
        + "; ".join(_consult_scope_line(x) for x in (p.get("scope_en") or []))
        for k, p in _catalog.PACKAGES.items()
    )
    _emps = ", ".join(
        e["title_ar"] for e in _catalog.EMPLOYEES.values()
    )
    from src.core.karma_persona import build_consult_system_prompt, enforce_reply_policy, extract_lead
    system_prompt = build_consult_system_prompt(
        locale=locale,
        packages_text=_pkgs,
        employees_text=_emps,
    )

    # RAG: ground the assistant in Al-Narjis's own KB (project_id NULL only; never a tenant's docs).
    from src.ai.sanitize import sanitize_public_text

    rag_hits = await _consult_sources(history)
    if rag_hits:
        system_prompt += (
            "\n\nSOURCES (Al-Narjis knowledge base; state facts, numbers, policies and links ONLY from these "
            "sources or the REAL PRODUCT list above; if they do not cover the question, say so and offer "
            "«تحويل لخدمة العملاء»):\n"
            + "\n".join(
                f"[{i + 1}] {sanitize_public_text(str(h.get('title') or ''))}: "
                f"{sanitize_public_text(str(h.get('text') or ''))}"
                for i, h in enumerate(rag_hits)
            )
        )

    model_request = ModelRequest(
        prompt="\n".join(f"{m['role']}: {m['content']}" for m in history) + "\n\nassistant:",
        system_prompt=system_prompt,
        temperature=0.2,
        max_tokens=1200,
        metadata=_consult_model_metadata(),
    )

    try:
        response = await app.state.model_provider.complete_with_fallback("gemini", model_request)
        lead_data, reply = extract_lead(response.content)
        if lead_data:
            from src.services import karma_lead as _karma_lead
            await _karma_lead.capture_consult_lead(app.state.session_factory, lead_data)
        content = sanitize_public_text(reply or response.content.strip())
        content = enforce_reply_policy(
            content, locale=locale,
            sources=" ".join(f"{h.get('title') or ''} {h.get('text') or ''}" for h in rag_hits))
        if content and not _consult_grounded(content, rag_hits, _pkgs, _consult_visitor_numbers(history)):
            # A number or link that is in neither the KB sources nor the real
            # price list is a hallucination: never show it, hand off instead.
            from src.utils.logger import get_logger

            get_logger(__name__).warning("consult: ungrounded number/link in reply; handing off")
            return {"reply": _CONSULT_HANDOFF_AR if locale == "ar" else _CONSULT_HANDOFF_EN, "handoff": "ungrounded"}
        if content and locale == "en" and mostly_arabic(content):
            # An English visitor must never get an Arabic answer.
            return {"reply": _CONSULT_HANDOFF_EN, "handoff": "language"}
        if not content:
            # A model that answered with nothing usable is a failure, not a
            # success with an empty bubble in the transcript.
            raise RuntimeError("model returned empty content")
        return {"reply": content}
    except Exception as e:
        from src.utils.logger import get_logger

        # Failure type only. The exception text is not logged: provider errors
        # routinely echo the submitted key back in the response body.
        get_logger(__name__).error(
            "consult: every provider in the fallback chain failed (%s)",
            type(e).__name__,
        )
        # 503 rather than 200. The old contract answered 200 with an apology
        # string, which made a total outage indistinguishable from a working
        # conversation to every monitor, every uptime check and every log-based
        # alert. The body shape is unchanged -- {"reply": ...} -- so consult.html,
        # which renders data.reply without checking the status, keeps working.
        return JSONResponse(
            status_code=503,
            content={
                "reply": (
                    "المستشار الذكي غير متاح الآن. راسلنا على AlNarjisai@gmail.com "
                    "ويرد عليك الفريق بالبريد."
                    if locale == "ar"
                    else
                    "The smart consultant is temporarily unavailable. Email "
                    "AlNarjisai@gmail.com and the team will reply by email."
                ),
                "error": "consult_unavailable",
                "retryable": True,
            },
        )


@app.post("/api/workflows/{slug}/run", dependencies=[Depends(require_owner_api)])
async def run_workflow(slug: str, request: WorkflowRunRequest):
    from src.models import Workflow as DBWorkflow
    from sqlalchemy import select

    async with app.state.session_factory() as session:
        result = await session.execute(select(DBWorkflow).where(DBWorkflow.slug == slug))
        workflow = result.scalar_one_or_none()

    if not workflow:
        raise HTTPException(404, "Workflow not found")

    from src.automation.workflow_engine import WorkflowDefinition
    definition = WorkflowDefinition.model_validate(workflow.definition)

    result = await app.state.workflow_engine.execute(definition, request.input_data)
    return {
        "workflow_id": str(result.workflow_id),
        "success": result.success,
        "final_context": result.final_context,
        "error": result.error,
        "steps_completed": result.steps_completed,
        "steps_failed": result.steps_failed,
    }


@app.get("/api/schedules", dependencies=[Depends(require_owner_api)])
async def list_schedules():
    from src.models import Schedule
    from sqlalchemy import select, desc

    next_map = {str(j["id"]): j.get("next_run_time") for j in app.state.scheduler.get_jobs()}
    async with app.state.session_factory() as session:
        rows = (await session.execute(select(Schedule).order_by(desc(Schedule.created_at)))).scalars().all()
        out = []
        for s in rows:
            try:
                out.append({
                    "id": str(s.id),
                    "name": s.name,
                    "target_type": s.target_type,
                    "target_id": str(s.target_id),
                    "trigger": s.cron_expression or (f"interval:{s.interval_seconds}s" if s.interval_seconds else ("once" if s.run_once_at else "manual")),
                    "is_active": s.is_active,
                    "next_run_time": next_map.get(str(s.id)),
                    "run_count": s.run_count,
                    "max_runs": s.max_runs,
                    "created_at": s.created_at.isoformat() if s.created_at else None,
                })
            except Exception:
                continue
        return {"schedules": out}


@app.post("/api/schedules", dependencies=[Depends(require_owner_api)])
async def create_schedule(request: ScheduleCreateRequest):
    from uuid import UUID
    from src.automation.scheduler import ScheduleConfig
    from datetime import datetime

    config = ScheduleConfig(
        name=request.name,
        target_type=request.target_type,
        target_id=UUID(request.target_id),
        payload=request.payload,
        cron_expression=request.cron_expression,
        interval_seconds=request.interval_seconds,
        run_once_at=datetime.fromisoformat(request.run_once_at) if request.run_once_at else None,
        timezone=request.timezone,
        max_runs=request.max_runs,
    )
    schedule_id = await app.state.scheduler.add_schedule(config)
    return {"schedule_id": str(schedule_id)}


@app.delete("/api/schedules/{schedule_id}", dependencies=[Depends(require_owner_api)])
async def delete_schedule(schedule_id: str):
    from uuid import UUID
    success = await app.state.scheduler.remove_schedule(UUID(schedule_id))
    if not success:
        raise HTTPException(404, "Schedule not found")
    return {"success": True}


@app.get("/api/schedules/{schedule_id}", dependencies=[Depends(require_owner_api)])
async def get_schedule(schedule_id: str):
    from uuid import UUID
    from src.models import Schedule
    from sqlalchemy import select

    async with app.state.session_factory() as session:
        sched = (await session.execute(select(Schedule).where(Schedule.id == UUID(schedule_id)))).scalar_one_or_none()
    if not sched:
        raise HTTPException(404, "Schedule not found")
    try:
        target_id = str(sched.target_id)
    except Exception:
        raise HTTPException(404, "Schedule not found")
    next_run = None
    for job in app.state.scheduler.get_jobs():
        if job["id"] == str(sched.id):
            next_run = job.get("next_run_time")
            break
    return {
        "id": str(sched.id),
        "name": sched.name,
        "target_type": sched.target_type,
        "target_id": target_id,
        "payload": sched.payload,
        "trigger": sched.cron_expression or (f"interval:{sched.interval_seconds}s" if sched.interval_seconds else ("once" if sched.run_once_at else "manual")),
        "is_active": sched.is_active,
        "next_run_time": next_run,
        "run_count": sched.run_count,
        "max_runs": sched.max_runs,
        "created_at": sched.created_at.isoformat() if sched.created_at else None,
    }


@app.post("/api/schedules/{schedule_id}/{action}", dependencies=[Depends(require_owner_api)])
async def schedule_action(schedule_id: str, action: str):
    from uuid import UUID
    if action in ("enable", "resume"):
        ok = await app.state.scheduler.enable_schedule(UUID(schedule_id))
    elif action in ("disable", "pause"):
        ok = await app.state.scheduler.disable_schedule(UUID(schedule_id))
    else:
        raise HTTPException(400, "Unknown schedule action")
    if not ok:
        raise HTTPException(404, "Schedule not found or inactive in registry")
    return {"success": True}


@app.get("/api/queue/stats", dependencies=[Depends(require_owner_api)])
async def queue_stats():
    return app.state.queue_worker.get_queue_stats()


@app.post("/api/queue/enqueue", dependencies=[Depends(require_owner_api)])
async def enqueue_task(
    agent_slug: str,
    input_data: dict,
    prompt_template: str = "default",
    priority: int = 50,
):
    from src.automation.queue_worker import TaskPriority
    task_id = await app.state.queue_worker.enqueue_agent(
        agent_slug=agent_slug,
        input_data=input_data,
        prompt_template=prompt_template,
        priority=TaskPriority(priority),
    )
    return {"task_id": task_id}


@app.get("/api/executions", dependencies=[Depends(require_owner_api)])
async def list_executions(limit: int = 50, offset: int = 0):
    from src.models import WorkflowExecution
    from sqlalchemy import select, desc

    async with app.state.session_factory() as session:
        result = await session.execute(
            select(WorkflowExecution)
            .order_by(desc(WorkflowExecution.created_at))
            .limit(limit)
            .offset(offset)
        )
        executions = result.scalars().all()
        return {"executions": [e.to_dict() for e in executions]}


@app.get("/api/executions/{execution_id}", dependencies=[Depends(require_owner_api)])
async def get_execution(execution_id: str):
    from src.models import WorkflowExecution, StepExecution
    from sqlalchemy import select
    from uuid import UUID

    async with app.state.session_factory() as session:
        result = await session.execute(select(WorkflowExecution).where(WorkflowExecution.id == UUID(execution_id)))
        execution = result.scalar_one_or_none()
        if not execution:
            raise HTTPException(404, "Execution not found")

        steps_result = await session.execute(
            select(StepExecution).where(StepExecution.workflow_execution_id == UUID(execution_id))
        )
        steps = steps_result.scalars().all()

    return {
        "execution": execution.to_dict(),
        "steps": [s.to_dict() for s in steps],
    }


@app.post("/api/executions/{execution_id}/retry", dependencies=[Depends(require_owner_api)])
async def retry_execution(execution_id: str):
    from uuid import UUID
    from src.models import WorkflowExecution
    from src.automation.workflow_engine import WorkflowDefinition
    from sqlalchemy import select

    async with app.state.session_factory() as session:
        exec_row = (await session.execute(
            select(WorkflowExecution).where(WorkflowExecution.id == UUID(execution_id))
        )).scalar_one_or_none()
        if not exec_row:
            raise HTTPException(404, "Execution not found")
        if exec_row.status == "running":
            raise HTTPException(409, "Execution is still running")
        wf = await _get_workflow(session, exec_row.workflow_id)
        if not wf:
            raise HTTPException(404, "Workflow not found")
        input_data = dict(exec_row.trigger_payload or {})
        ctx = exec_row.context or {}
        for key, value in ctx.items():
            if isinstance(value, (str, int, float, bool)) and key not in input_data:
                input_data[key] = value
        exec_row.status = "retried"
        await session.commit()

    definition = WorkflowDefinition.model_validate(wf.definition)
    result = await app.state.workflow_engine.execute(definition, input_data)
    return {
        "execution_id": str(result.workflow_id),
        "status": "completed" if result.success else "failed",
        "steps_completed": result.steps_completed,
        "steps_failed": result.steps_failed,
        "final_context": result.final_context,
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_text()
            await websocket.send_text(f"Echo: {data}")
    except Exception:
        pass


@app.get("/api/promo")
async def promo_status():
    from src.services import payments as pm
    return {"promo": pm.promo_info()}


PHONE_INVALID_MESSAGE = (
    "رقم الجوال غير صحيح. اكتبه بالشكل 05XXXXXXXX أو ‎+9665XXXXXXXX."
)
PHONE_MOBILE_REQUIRED_MESSAGE = (
    "رقم الجوال مطلوب لتفعيل الوصول المبكر، ويجب أن يكون جوالًا سعوديًا صحيحًا "
    "(05XXXXXXXX أو ‎+9665XXXXXXXX)."
)


@app.post("/api/leads")
async def create_lead(request: Request, background_tasks: BackgroundTasks):
    """Public website capture — writes one canonical CRM record.

    Phone quality gate: a supplied number must be a real number, and the
    early-access programme additionally requires a reachable Saudi mobile
    (``05XXXXXXXX`` / ``+9665XXXXXXXX``). Nothing is written, no welcome email
    and no owner alert happen for a rejected number.
    """
    body = await request.json()
    from src.models import AcquisitionLead, LeadEvent
    from src.services.lead_attribution import lead_attribution
    from src.services.lead_normalize import (
        is_reachable_mobile,
        is_valid_phone,
        normalize_email,
        normalize_phone,
    )
    from src.services.lead_priority import score_lead
    from src.services.lead_segmentation import classify, suggest_package

    from src.services.hot_lead import deliver_alert, stamp_hot, trial_requested

    name = (body.get("name") or "").strip()
    raw_phone = (body.get("phone") or "").strip()
    email = normalize_email(body.get("email"))
    message = (body.get("message") or "").strip() or None
    package = (body.get("package") or "").strip() or None

    demo_request = body.get("request_type") == "free_demo"
    if demo_request:
        # This checkbox covers the requested WhatsApp demo only.
        if body.get("consent") is not True or not normalize_phone(raw_phone) or not name:
            raise HTTPException(400, "A business name, phone and consent are required for a demo")
        email = None

    if raw_phone and not is_valid_phone(raw_phone):
        raise HTTPException(400, PHONE_INVALID_MESSAGE)
    if package == "early_access" and not is_reachable_mobile(raw_phone):
        raise HTTPException(400, PHONE_MOBILE_REQUIRED_MESSAGE)
    phone = normalize_phone(raw_phone)

    segment, _reason = classify(name)
    priority = score_lead(company_name=name, phone=phone, email=email, segment=segment)
    attribution = lead_attribution(body)

    from src.services.funnel_callback import open_website_case

    async with app.state.session_factory() as session:
        opened = await open_website_case(
            session,
            name=name or None,
            email=email,
            phone=raw_phone,
            message=message,
            package=package,
            segment=segment,
            segment_reason=_reason,
            priority=priority.priority,
            priority_score=priority.score,
            priority_reason=priority.reasons,
            consent_marketing=not demo_request and body.get("consent") is True,
            attribution=attribution,
        )
        lead = opened["lead"]
        if lead is None:
            raise HTTPException(400, "أدخل الاسم أو الجوال أو البريد")
        hot_text = None
        if demo_request:
            from src.services.suppression import contact_block_reason

            if not opened["conflict"] and not await contact_block_reason(session, lead, phone):
                hot_text = stamp_hot(lead, "free_demo", excerpt=message or "")
        elif trial_requested(" ".join(part for part in (message, package) if part)):
            hot_text = stamp_hot(lead, "trial", excerpt=message or package or "")
        await session.commit()
        lead_id = lead.id
        lead_email = None if demo_request else lead.email
        lead_name = lead.contact_name or lead.company_name
        created = bool(opened["created"])

    _name = body.get("name") or "عميل جديد"
    _phone = body.get("phone") or "—"
    _email = email or "—"
    _agent = message or package or "—"
    alert_text = (
        "🚨 تسجيل وصول مبكر جديد — Al-Narjis AI\n"
        f"👤 العميل: {_name}\n"
        f"📞 الجوال: {_phone}\n"
        f"📧 البريد: {_email}\n"
        f"🤖 الطلب: {_agent}"
    )

    # The visitor is answered the moment the record is committed. Welcome email,
    # follow-up scheduling and the owner alert run after the response so a slow
    # SMTP or Telegram call can never stall the public form.
    if hot_text:
        alert_text = hot_text
    if demo_request:
        if hot_text:
            background_tasks.add_task(deliver_alert, hot_text)
    elif created:
        background_tasks.add_task(
            _lead_side_effects, lead_id, lead_email, lead_name, alert_text
        )
    elif hot_text:
        background_tasks.add_task(deliver_alert, hot_text)

    return {
        "success": True,
        "lead_id": str(lead_id),
        "email_queued": bool(lead_email) and created,
        "deduped": not created,
        "hot": bool(hot_text),
    }


class HotLeadSignal(BaseModel):
    kind: str = "whatsapp_click"
    name: str = ""
    phone: str = ""
    email: str = ""
    message: str = ""
    page: str = ""


@app.post("/api/hot-leads")
async def hot_lead_signal(request: Request, body: HotLeadSignal, background_tasks: BackgroundTasks):
    """Consultation WhatsApp click, or a trial ask that already has a phone or email.

    No contact means an owner alert only: a click is not turned into a fake lead.
    """
    from src.services.hot_lead import (
        allow_public_signal,
        anonymous_click_alert,
        deliver_alert,
        stamp_hot,
        trial_requested,
    )
    from src.utils.net import client_ip

    kind = body.kind if body.kind in {"whatsapp_click", "trial"} else "whatsapp_click"
    if request.cookies.get("narjs_consent") == "denied":
        return {"ok": True, "alerted": False, "lead_id": None, "hot": False}
    if not allow_public_signal(client_ip(request)):
        return {"ok": True, "alerted": False, "lead_id": None, "hot": False}
    message = (body.message or "").strip()[:500]
    page = (body.page or "").strip()[:120]
    if kind == "trial" and not trial_requested(message):
        return {"ok": True, "alerted": False, "lead_id": None, "hot": False}
    excerpt = message or "السلام عليكم، أبغى استشارة عن النرجس"
    if page:
        excerpt = f"{excerpt} ({page})"
    alert = None
    lead_id = None
    phone = (body.phone or "").strip()
    email = (body.email or "").strip()
    if phone or email:
        from src.services.funnel_identity import resolve_lead

        async with app.state.session_factory() as session:
            resolved = await resolve_lead(
                session,
                email=email or None,
                phone=phone or None,
                name=(body.name or "").strip() or None,
                source="whatsapp_click" if kind == "whatsapp_click" else "website",
                message=message or None,
            )
            lead = resolved["lead"]
            if lead is not None:
                alert = stamp_hot(
                    lead,
                    "trial" if kind == "trial" or trial_requested(message) else "whatsapp_click",
                    excerpt=excerpt,
                )
                await session.commit()
                lead_id = str(lead.id)
    if alert is None and kind == "whatsapp_click" and lead_id is None:
        alert = anonymous_click_alert(excerpt)
    if alert:
        background_tasks.add_task(deliver_alert, alert)
    return {"ok": True, "alerted": bool(alert), "lead_id": lead_id, "hot": lead_id is not None}


class ConsultCallbackRequest(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    message: str = ""
    consent: bool = False


@app.post("/api/consult/callback", dependencies=[Depends(rate_limit_consult)])
async def consult_callback(body: ConsultCallbackRequest, background_tasks: BackgroundTasks):
    """Owner follow-up for an identified consult visitor. Sends nothing."""
    from src.services.funnel_callback import open_callback
    from src.services.funnel_identity import canonical_email, canonical_phone, resolve_lead

    if not (canonical_email(body.email) or canonical_phone(body.phone)):
        raise HTTPException(422, "أدخل بريداً إلكترونياً أو جوالاً صحيحاً")

    async with app.state.session_factory() as session:
        resolved = await resolve_lead(
            session, email=body.email, phone=body.phone,
            name=body.name, source="consult_assistant",
            message=(body.message or "").strip() or None,
        )
        lead = resolved["lead"]
        if lead is None:
            raise HTTPException(422, "أدخل بريداً أو جوالاً")
        callback = await open_callback(
            session, lead, source="consult_assistant",
            consent_marketing=body.consent is True,
        )
        from src.services.hot_lead import deliver_alert, stamp_hot, trial_requested

        hot_text = None
        if trial_requested(body.message):
            hot_text = stamp_hot(lead, "trial", excerpt=body.message)
        await session.commit()
        lead_id = lead.id
        created = bool(resolved["created"])
    if hot_text:
        background_tasks.add_task(deliver_alert, hot_text)
    return {"success": True, "lead_id": str(lead_id), "created": created, "callback": callback, "hot": bool(hot_text)}


@app.get("/api/owner/funnel/daily", dependencies=[Depends(require_owner_api)])
async def owner_funnel_daily(day: Optional[str] = None):
    """Owner-only aggregate data, excluding names and message bodies."""
    from datetime import datetime
    from src.services.funnel_metrics import daily_kpis

    parsed = None
    if day:
        try:
            parsed = datetime.fromisoformat(day + "T00:00:00+00:00")
        except ValueError:
            raise HTTPException(422, "day must be YYYY-MM-DD")
    async with app.state.session_factory() as session:
        return await daily_kpis(session, day=parsed)


@app.post("/api/leads/{lead_id}/demo-viewed")
async def mark_demo_viewed(lead_id: str):
    """Public package page records that a captured lead opened its demo."""
    from uuid import UUID

    from sqlalchemy import select

    from src.models import AcquisitionLead, LeadEvent

    try:
        uid = UUID(lead_id)
    except ValueError:
        raise HTTPException(400, "Invalid id") from None

    async with app.state.session_factory() as session:
        lead = (
            await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == uid))
        ).scalar_one_or_none()
        if lead is None:
            raise HTTPException(404, "Lead not found")
        session.add(LeadEvent(lead_id=lead.id, event_type="demo_viewed", channel="website"))
        await session.commit()
    return {"success": True}


async def _schedule_lead_followups(lead_id, email: str, name: str):
    from datetime import datetime, timedelta, timezone as _dt_tz
    from zoneinfo import ZoneInfo
    from src.automation.scheduler import ScheduleConfig

    try:
        scheduler = app.state.scheduler
    except Exception:
        scheduler = None
    if scheduler is None or not email:
        return

    now_ry = datetime.now(_dt_tz.utc).astimezone(ZoneInfo("Asia/Riyadh")).replace(tzinfo=None)
    steps = [1, 2, 3]
    hours = {1: 1, 2: 24, 3: 72}
    for step in steps:
        try:
            await scheduler.add_schedule(ScheduleConfig(
                name=f"Lead follow-up {str(lead_id)[:8]} step {step}",
                target_type="lead_email",
                target_id=lead_id,
                payload={
                    "step": step,
                    "email": email,
                    "name": name or "عميلنا العزيز",
                    "lead_id": str(lead_id),
                },
                run_once_at=now_ry + timedelta(hours=hours[step]),
                timezone="Asia/Riyadh",
            ))
        except Exception as e:
            logger.warning("Could not schedule lead follow-up step %s: %s", step, e)


async def _lead_side_effects(lead_id, email, name, alert_text: str) -> None:
    """Best-effort post-capture work: runs after the visitor already has a 200."""
    if email:
        try:
            from src.services import email_service

            sent = await email_service.send_welcome(email, name or "عميلنا العزيز")
            if sent:
                from src.services.lead_contact_record import record_acknowledged_email

                async with app.state.session_factory() as session:
                    await record_acknowledged_email(session, lead_id, kind="welcome")
                    await session.commit()
        except Exception as e:
            logger.warning("Lead welcome email failed for %s: %s", lead_id, type(e).__name__)
        try:
            await _schedule_lead_followups(lead_id, email, name)
        except Exception as e:
            logger.warning("Lead follow-up scheduling failed for %s: %s", lead_id, e)

    try:
        from src.services.telegram_sender import send_owner_alert

        await send_owner_alert(alert_text)
    except Exception as e:
        logger.warning("Owner alert failed for lead %s: %s", lead_id, e)


@app.post("/api/email/test", dependencies=[Depends(require_owner_api)])
async def email_test(request: Request):
    from src.services import email_service

    body = await request.json()
    to = body.get("to", "")
    if not to:
        raise HTTPException(400, "Provide 'to' email")

    if not email_service.is_configured():
        return {
            "configured": False,
            "message": "SMTP not configured. Set SMTP_USERNAME, SMTP_PASSWORD (Gmail App Password), SMTP_FROM in .env",
        }

    ok = await email_service.send_welcome(to, "اختبار التجربة")
    return {"configured": True, "sent": ok}


@app.get("/api/leads", dependencies=[Depends(require_owner_api)])
async def list_leads(limit: int = 100, offset: int = 0):
    from src.models import AcquisitionLead
    from sqlalchemy import select, desc

    async with app.state.session_factory() as session:
        result = await session.execute(
            select(AcquisitionLead).order_by(desc(AcquisitionLead.created_at)).limit(limit).offset(offset)
        )
        leads = result.scalars().all()
        return {"leads": [
            {
                "id": str(l.id),
                "name": l.company_name,
                "company": l.company_name,
                "phone": l.phone,
                "email": l.email,
                "package": l.suggested_package,
                "message": l.notes,
                "status": l.lead_status,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            } for l in leads
        ]}


@app.get("/api/owner/visits", dependencies=[Depends(require_owner_api)])
async def owner_visits(period: Literal["today", "24h", "7d"] = "24h"):
    from src.services.owner_summary import visit_summary

    async with app.state.session_factory() as session:
        data = await visit_summary(session, period)
    return JSONResponse(data, headers={"Cache-Control": "private, no-store"})


@app.get("/api/owner/overview", dependencies=[Depends(require_owner_api)])
async def owner_overview(response: Response):
    from src.models import AcquisitionLead, Payment, ClientProject
    from src.services.owner_summary import customer_sar, SITE_SOURCES
    from sqlalchemy import select, func, desc

    response.headers["Cache-Control"] = "private, no-store"
    async with app.state.session_factory() as session:
        lead_counts = dict((await session.execute(
            select(AcquisitionLead.lead_status, func.count()).group_by(AcquisitionLead.lead_status)
        )).all())
        inbound = AcquisitionLead.source.in_(SITE_SOURCES)
        site_requests = await session.scalar(select(func.count()).select_from(AcquisitionLead).where(inbound))
        payment_by_status = dict((await session.execute(
            select(Payment.status, func.count()).where(customer_sar()).group_by(Payment.status)
        )).all())
        paid_total = (await session.execute(
            select(func.coalesce(func.sum(Payment.amount), 0)).where(customer_sar(), Payment.status == "paid")
        )).scalar_one()

        projects = (await session.execute(
            select(func.count()).select_from(ClientProject)
        )).scalar_one()
        active_projects = (await session.execute(
            select(func.count()).select_from(ClientProject).where(ClientProject.status == "active")
        )).scalar_one()

        recent_payments_rows = (await session.execute(
            select(Payment).where(customer_sar()).order_by(desc(Payment.created_at)).limit(10)
        )).scalars().all()
        recent_leads_rows = (await session.execute(
            select(AcquisitionLead).where(inbound).order_by(desc(AcquisitionLead.created_at)).limit(10)
        )).scalars().all()

    return {
        "leads": {
            "total": sum(lead_counts.values()),
            "site_requests": site_requests,
            "by_status": {k: v for k, v in sorted(lead_counts.items())},
        },
        "payments": {
            "total": sum(payment_by_status.values()),
            "by_status": {k: v for k, v in sorted(payment_by_status.items())},
            "revenue_halalas": paid_total,
            "revenue_sar": round(paid_total / 100, 2),
        },
        "projects": {"total": projects, "active": active_projects},
        "recent_payments": [
            {
                "id": str(p.id),
                "package": p.package,
                "amount_sar": p.amount / 100,
                "currency": p.currency,
                "status": p.status,
                "customer": p.customer_name or p.customer_email or "-",
                "created_at": p.created_at.isoformat() if p.created_at else None,
            } for p in recent_payments_rows
        ],
        "recent_leads": [
            {
                "id": str(l.id),
                "name": l.company_name,
                "phone": l.phone,
                "package": l.suggested_package,
                "status": l.lead_status,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            } for l in recent_leads_rows
        ],
    }


@app.post("/api/leads/{lead_id}/status", dependencies=[Depends(require_owner_api)])
async def update_lead_status(lead_id: str, request: Request):
    from src.models import LEAD_STATUSES, AcquisitionLead, LeadEvent
    from sqlalchemy import select
    from uuid import UUID

    body = await request.json()
    new_status = body.get("status")
    if new_status not in LEAD_STATUSES:
        raise HTTPException(400, f"Unknown status: {new_status}")
    async with app.state.session_factory() as session:
        result = await session.execute(select(AcquisitionLead).where(AcquisitionLead.id == UUID(lead_id)))
        lead = result.scalar_one_or_none()
        if not lead:
            raise HTTPException(404, "Lead not found")
        before = lead.lead_status
        lead.lead_status = new_status
        session.add(LeadEvent(
            lead_id=lead.id, event_type="status_change",
            status_before=before, status_after=new_status,
        ))
        await session.commit()
    return {"success": True}


@app.get("/health")
async def health(request: Request, deep: bool = False, ai: bool = False):
    """Liveness for Render (cheap). ``?deep=1`` adds db + external checks (see /health/deep).

    ``?ai=1`` adds /api/ai/ask readiness for an owner session only: env-var
    presence as booleans, and whether pgvector and the public KB index are
    ready. Anyone else gets the plain liveness body. No secret values, no
    embedder name, and no handoff reason.
    """
    if ai:
        from src.core.owner_auth import check_owner

        if not check_owner(request):
            return {"status": "healthy", "version": APP_VERSION}
        from src.ai.status import snapshot

        body = {"status": "healthy", "version": APP_VERSION}
        body["ai_ask"] = await snapshot(getattr(app.state, "session_factory", None))
        return body
    if not deep:
        return {"status": "healthy", "version": APP_VERSION}
    from src.core.owner_auth import check_owner

    if not check_owner(request):
        return {"status": "healthy"}
    from src.services import ops_monitor

    result = await ops_monitor.deep_health(app.state.session_factory)
    result["version"] = APP_VERSION
    return JSONResponse(result, status_code=503 if result["status"] == "unhealthy" else 200)


@app.get("/health/deep")
async def health_deep(request: Request):
    return await health(request, deep=True)


# ---------------- Payments (Moyasar card checkout; PayPal optional) ----------------

class PaymentCreateRequest(BaseModel):
    package: str
    method: str = "invoice"
    customer_name: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_email: Optional[str] = None
    promo: Optional[str] = None
    lead_id: Optional[str] = None
    project_id: Optional[str] = None
    billing_period: str = "monthly"  # "monthly" | "annual" (pay 10 months, get 12)
    addons: int = 0                  # extra agents on top of the tier, 299 SAR/month each (an integer count)
    conversation_packs: int = 0      # +1,000 conversations / month, 99 SAR each
    voice_packs: int = 0             # +100 voice minutes / month, 99 SAR each
    # Mandatory: buyer ticked policies.REFUND_CONSENT_AR (setup-fee exception included).
    refund_consent: bool = False
    lead_token: Optional[str] = None


def _require_refund_consent(consent) -> None:
    """422 unless the buyer ticked policies.REFUND_CONSENT_AR (checkout and invoice links)."""
    from src.services import policies

    if consent is not True:
        raise HTTPException(422, {
            "error": "refund_consent_required",
            "message_ar": "يجب الموافقة على: " + policies.REFUND_CONSENT_AR,
            "message_en": "You must agree to: " + policies.REFUND_CONSENT_EN,
        })


def _record_refund_consent(payment) -> None:
    """Stamp consent time + policy version once; the first acceptance is the record."""
    from datetime import datetime as _dt, timezone as _tz

    from src.services import policies

    if payment.refund_consent_at is None:
        payment.refund_consent_at = _dt.now(_tz.utc)
        payment.refund_consent_version = policies.POLICY_VERSION


class InvoiceConsentRequest(BaseModel):
    # Mandatory: buyer ticked policies.REFUND_CONSENT_AR (setup-fee exception included).
    refund_consent: bool = False


def _request_locale(request: Request) -> str:
    return request.cookies.get("narjis_lang") or "ar"


# --------------------------------------------------------------------------- funnel analytics

BEACON_MAX_BYTES = 1024


@app.post("/api/events", status_code=204)
async def funnel_beacon(request: Request):
    """Public first-party beacon for landing_view / ceo_consult_open only.

    Always 204 (also on bad input, DNT or a refused banner) so it can never
    break a page; 429 when one client floods; 413 for oversized bodies.
    """
    import json

    from fastapi import Response

    from src.services import funnel
    from src.utils.net import client_ip
    from src.utils.rate_limit import beacon_limiter

    ok, retry_after = beacon_limiter.check(f"{client_ip(request)}:beacon")
    if not ok:
        return Response(status_code=429, headers={"Retry-After": str(retry_after)})
    try:
        if int(request.headers.get("content-length") or 0) > BEACON_MAX_BYTES:
            return Response(status_code=413)
        raw = await request.body()
        if len(raw) > BEACON_MAX_BYTES:
            return Response(status_code=413)
        data = json.loads(raw or b"{}")
    except Exception:  # noqa: BLE001 - bad beacon input is ignored
        return Response(status_code=204)
    if isinstance(data, dict) and data.get("event") in funnel.CLIENT_EVENTS:
        props = data.get("props") if isinstance(data.get("props"), dict) else {}
        await funnel.track(data["event"], request, props)
    return Response(status_code=204)


@app.get("/api/owner/errors", dependencies=[Depends(require_owner_api)])
async def owner_error_summary(limit: int = 50):
    """Deduplicated, scrubbed server and integration failures (newest first)."""
    from src.services import error_monitor

    async with app.state.session_factory() as session:
        return await error_monitor.summary(session, limit)


@app.get("/api/owner/funnel", dependencies=[Depends(require_owner_api)])
async def owner_funnel_report(days: int = 30):
    from src.services import funnel

    async with app.state.session_factory() as session:
        return await funnel.funnel_report(session, days)


# Declared before /api/payments/{payment_id} so the literal path wins.
@app.get("/api/payments/capabilities")
async def payment_capabilities():
    """Which payment methods are real right now. Booleans and public details only."""
    from src.services import payments as pm

    return await pm.capabilities_async()


@app.get("/api/owner/payments/readiness", dependencies=[Depends(require_owner_api)])
async def owner_payment_readiness():
    """Owner view of the same thing, plus what is missing to switch card on."""
    from src.services import payments as pm

    return await pm.readiness_async()


def _payment_return_qs(payment) -> str:
    """Query string for gateway return URLs: the id plus a signed, short-lived
    token that authorizes GET /api/payments/{id} and /capture for that buyer."""
    from src.core.portal_auth import make_payment_token

    return f"id={payment.id}&pt={make_payment_token(payment.id)}"


def _public_base_url(request: Request) -> str:
    """Origin for URLs handed to a gateway: PUBLIC_BASE_URL, else the request
    origin with the proxy's X-Forwarded-Proto honoured (TLS ends at the proxy)."""
    configured = (settings.public_base_url or "").strip().rstrip("/")
    if configured:
        return configured
    base = str(request.base_url).rstrip("/")
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto == "https" and base.startswith("http://"):
        base = "https://" + base[len("http://"):]
    return base


# A double click on "pay" used to create two orders.
# Replays inside the window get the first response back. In-process only: with
# several workers a replay can still land on another process.
PAYMENT_IDEMPOTENCY_WINDOW_SECONDS = 120.0
_payment_replays: dict[str, tuple[float, dict]] = {}
_payment_locks: dict[str, asyncio.Lock] = {}


def _payment_replay_key(request: Request, body: "PaymentCreateRequest") -> Optional[str]:
    header = (request.headers.get("idempotency-key") or "").strip()
    if header:
        return "key:" + header[:128]
    who = (body.customer_phone or body.customer_email or "").strip().lower()
    if not who:
        return None
    token_tag = ""
    if (body.lead_token or "").strip():
        import hashlib
        token_tag = hashlib.sha256(body.lead_token.strip().encode()).hexdigest()[:12]
    return "|".join(("cust", who, body.package, body.method.lower(), (body.promo or "").strip().upper(), body.project_id or "", body.lead_id or "", token_tag, body.billing_period.lower(), str(body.addons), str(body.conversation_packs), str(body.voice_packs)))


@app.post("/api/payments")
async def create_payment(request: Request, body: PaymentCreateRequest):
    key = _payment_replay_key(request, body)
    if key is None:
        return await _create_payment(request, body)
    lock = _payment_locks.setdefault(key, asyncio.Lock())
    async with lock:
        now = time.monotonic()
        for k, (at, _) in list(_payment_replays.items()):
            if now - at > PAYMENT_IDEMPOTENCY_WINDOW_SECONDS:
                _payment_replays.pop(k, None)
                if k != key and not _payment_locks.get(k, lock).locked():
                    _payment_locks.pop(k, None)
        cached = _payment_replays.get(key)
        if cached:
            return {**cached[1], "replayed": True}
        response = await _create_payment(request, body)
        _payment_replays[key] = (time.monotonic(), response)
        return response


async def _create_payment(request: Request, body: PaymentCreateRequest):
    from src.services import payments as pm

    from src.services import policies

    from src.core.owner_auth import check_owner

    # The owner dashboard raises bank-transfer invoices for a lead; the buyer is
    # not present, so that path records no consent (refund_consent_at stays NULL).
    owner_invoice = body.method.lower() == "invoice" and check_owner(request)
    if not owner_invoice:
        _require_refund_consent(body.refund_consent)
    locale = _request_locale(request)
    from src.services import funnel

    _funnel_props = {"plan": body.package, "method": body.method, "lang": locale}
    if not owner_invoice:
        await funnel.track("checkout_started", request, _funnel_props)
    include_vat = pm.vat_enabled()
    base = _public_base_url(request)
    from src.services import catalog as _cat_vp

    if body.conversation_packs and not _cat_vp.USAGE_ADDONS["conversations"].get("purchasable", True):
        raise HTTPException(400, "Conversation packs are not for sale")
    if body.voice_packs and not _cat_vp.USAGE_ADDONS["voice_minutes"].get("purchasable", True):
        raise HTTPException(400, "Voice-minute packs are not available yet (voice agent coming soon)")
    if body.project_id:
        # The project decides what is bought: package and add-on agents come
        # from the server-side project row, never from the client body.
        from uuid import UUID as _PUUID

        from sqlalchemy import select as _psel

        from src.models import ClientProject as _CPm

        try:
            _proj_uuid = _PUUID(body.project_id)
        except ValueError:
            raise HTTPException(422, "project_id must be a valid UUID")
        async with app.state.session_factory() as _s:
            _proj = (await _s.execute(_psel(_CPm).where(_CPm.id == _proj_uuid))).scalar_one_or_none()
        if _proj is None:
            raise HTTPException(404, "project not found")
        body = body.model_copy(update={"package": _proj.package, "addons": int(_proj.addon_agents or 0)})
    try:
        base_amount = pm.package_amount(body.package, body.billing_period, body.addons)
        packs_amount = pm.usage_packs_amount(body.conversation_packs, body.voice_packs, body.billing_period)
    except pm.PaymentError as exc:
        raise HTTPException(400, str(exc))

    # Refuse a method before any row exists so a rejected checkout cannot leave
    # an orphan payment that a later webhook could mark paid.
    method = body.method.lower()
    if method == "applepay":
        raise HTTPException(400, "Apple Pay is not available.")
    if method in pm.CARD_METHODS and not pm.moyasar_collects_money():
        raise HTTPException(503, pm.CHECKOUT_UNAVAILABLE_AR)
    if method == "paypal" and not pm.customer_paypal_enabled():
        raise HTTPException(400, "PayPal is not available. Pay by card through Moyasar.")
    if method == "invoice" and not owner_invoice:
        raise HTTPException(400, "Bank transfer is not available. Pay by card through Moyasar.")
    if method not in pm.CARD_METHODS and method not in ("paypal", "invoice"):
        raise HTTPException(400, "Unknown payment method.")
    if not owner_invoice:
        await funnel.track("payment_attempted", request, _funnel_props)

    async with app.state.session_factory() as session:
        from uuid import UUID as _UUID

        lead_uuid = None
        owner_lead = None
        if body.lead_id:
            try:
                proposed_lead = _UUID(body.lead_id)
            except ValueError:
                raise HTTPException(422, "lead_id must be a valid UUID")
            if owner_invoice:
                owner_lead = proposed_lead
                lead_uuid = owner_lead

        project_uuid = None
        if body.project_id:
            try:
                project_uuid = _UUID(body.project_id)
            except ValueError:
                raise HTTPException(422, "project_id must be a valid UUID")

        payment = await pm.create_payment(
            session,
            body.package,
            body.customer_name,
            body.customer_phone,
            body.customer_email,
            promo=body.promo,
            lead_id=lead_uuid,
            project_id=project_uuid,
            billing_period=body.billing_period,
            addons=body.addons,
            conversation_packs=body.conversation_packs,
            voice_packs=body.voice_packs,
            founding=None,  # founding price auto-applies while seats remain
        )
        # The order decides the price (promo or founding, never both).
        setup_halalas = pm.setup_fee_amount(body.package, body.billing_period, founding=payment.founding)
        discount_halalas = max(0, base_amount + packs_amount + setup_halalas - payment.amount)
        discount_pct = 1 if discount_halalas else 0
        founding_info = {"founding_applied": bool(payment.founding)}
        from datetime import datetime as _dt, timezone as _tz

        if body.refund_consent is True:
            payment.refund_consent_at = _dt.now(_tz.utc)
            payment.refund_consent_version = policies.POLICY_VERSION
            await session.commit()

        if (body.lead_token or "").strip() or owner_lead is not None:
            from src.services.funnel_payments import link_payment
            await link_payment(
                session, payment,
                token=(body.lead_token or "").strip() or None,
                owner=bool(owner_invoice and owner_lead is not None and not (body.lead_token or "").strip()),
                owner_lead_id=owner_lead,
            )
            await session.commit()

        if method == "paypal":
            # Every automated charge equals the total stored on the payment at
            # creation (base + VAT at the configured VAT_RATE, 0 when not
            # VAT-registered), so the charge and the invoice always agree.
            charge = pm.payment_total(payment)
            try:
                order = await pm.create_paypal_order(
                    session,
                    payment,
                    amount_halalas=charge,
                    return_url=f"{base}/payment/success?{_payment_return_qs(payment)}",
                    cancel_url=f"{base}/payment/failure?{_payment_return_qs(payment)}",
                )
                return {
                    "payment_id": str(payment.id),
                    "status": payment.status,
                    "gateway": "paypal",
                    "accepts_vat": include_vat,
                    "order_id": order["order_id"],
                    "redirect_url": order["approval_url"],
                    "amount": payment.amount,
                    "discount": discount_halalas,
                    "promo_applied": discount_pct > 0 and not payment.founding,
                    **founding_info,
                    "vat": pm.payment_vat(payment) if include_vat else 0,
                    "total": charge,
                    # PayPal cannot charge SAR: the buyer pays this USD amount.
                    "charge_currency": order["currency"],
                    "charge_amount": order["amount_usd"],
                    "sar_per_usd": settings.paypal_sar_per_usd,
                }
            except pm.PaymentError:
                await session.delete(payment)
                await session.commit()
                raise HTTPException(502, "PayPal is unavailable. Pay by card through Moyasar.")

        if method in pm.CARD_METHODS:
            try:
                data = await pm.initiate_moyasar(
                    session,
                    payment,
                    {
                        "mada": pm.source_mada(),
                        "stcpay": pm.source_stcpay(),
                        "creditcard": pm.source_credit_card(),
                    }.get(method, pm.source_credit_card()),
                    success_url=f"{base}/payment/success?{_payment_return_qs(payment)}",
                    back_url=f"{base}/payment/failure?{_payment_return_qs(payment)}",
                    callback_url=f"{base}{_MOYASAR_INVOICE_CALLBACK_PATH}",
                )
                return {
                    "payment_id": str(payment.id),
                    "status": payment.status,
                    "gateway": "moyasar",
                    "gateway_payment_id": payment.gateway_payment_id,
                    "redirect_url": data.get("checkout_url"),
                    "publishable_key": pm.get_publishable_key(),
                    "amount": payment.amount,
                    "discount": discount_halalas,
                    "promo_applied": discount_pct > 0 and not payment.founding,
                    **founding_info,
                    "vat": pm.payment_vat(payment),
                    "total": pm.payment_total(payment),
                }
            except pm.PaymentError:
                await session.delete(payment)
                await session.commit()
                raise HTTPException(502, "Card payment is unavailable. Pay by card through Moyasar when it is live.")

        # Owner-raised invoice only. Guests pay by card; there is no bank transfer.
        if not owner_invoice:
            await session.delete(payment)
            await session.commit()
            raise HTTPException(400, "Bank transfer is not available. Pay by card through Moyasar.")
        payment.status = "invoice"
        await session.commit()
        return {
            "payment_id": str(payment.id),
            "status": "invoice",
            "gateway": "invoice",
            "amount": payment.amount,
            "discount": discount_halalas,
            "promo_applied": discount_pct > 0 and not payment.founding,
            **founding_info,
            "vat": pm.payment_vat(payment),
            "total": pm.payment_total(payment),
            "invoice_total": pm.payment_total(payment),
            "invoice_url": f"/invoice/{payment.id}",
        }


@app.post("/api/payments/{payment_id}/capture")
async def capture_payment(payment_id: str, request: Request):
    from uuid import UUID
    from sqlalchemy import select
    from src.models import Payment
    from src.services import payments as pm

    locale = _request_locale(request)
    try:
        payment_uuid = UUID(payment_id)
    except ValueError:
        raise HTTPException(422, "invalid payment id")

    async with app.state.session_factory() as session:
        result = await session.execute(select(Payment).where(Payment.id == payment_uuid))
        payment = result.scalar_one_or_none()
        from src.core.portal_auth import can_access_payment

        # Same 404 for "missing" and "not yours": the UUID is no credential.
        if not payment or not await can_access_payment(session, request, payment):
            raise HTTPException(404, "Payment not found")

        if payment.gateway == "paypal" and payment.gateway_payment_id:
            # The order id comes from our own record, never from the request body.
            try:
                await pm.finalize_paypal_payment(session, payment)
            except pm.PaymentError as exc:
                raise HTTPException(502, f"PayPal: {exc}")
        else:
            payment = (await session.execute(select(Payment).where(Payment.id == UUID(payment_id)))).scalar_one()
            if payment.status != "paid":
                await pm.verify_payment(session, payment.id)

    if payment.status == "paid":
        async with app.state.session_factory() as session:
            await _apply_paid_outcome(session, payment.id, note="مؤكد عبر بوابة الدفع")

    email_sent = False
    if payment.status == "paid" and payment.customer_email:
        email_sent = await _send_invoice_once(payment, locale)

    return {
        "payment_id": str(payment.id),
        "status": payment.status,
        "gateway": payment.gateway,
        "amount": payment.amount,
        "vat": pm.payment_vat(payment),
        "total": pm.payment_total(payment),
        "invoice_url": f"/invoice/{payment.id}" if payment.status == "paid" else None,
        "email_sent": email_sent,
    }


async def _send_invoice_once(payment, locale: str) -> bool:
    """Email the paid invoice at most once. The row is claimed atomically
    (invoice_emailed_at NULL -> now) before sending, and released on failure."""
    from datetime import datetime as _dt, timezone as _tz

    from sqlalchemy import update as _upd

    from src.models import Payment as _Payment
    from src.services import email_service
    from src.services import payments as pm

    async with app.state.session_factory() as session:
        claimed = await session.execute(
            _upd(_Payment)
            .where(_Payment.id == payment.id, _Payment.invoice_emailed_at.is_(None))
            .values(invoice_emailed_at=_dt.now(_tz.utc))
        )
        await session.commit()
        if claimed.rowcount != 1:
            return False
    sent = False
    try:
        sent = await email_service.send_invoice(
            payment,
            base_halalas=payment.amount,
            total_halalas=pm.payment_total(payment),
            locale=locale,
        )
    finally:
        if not sent:
            async with app.state.session_factory() as session:
                await session.execute(
                    _upd(_Payment).where(_Payment.id == payment.id).values(invoice_emailed_at=None)
                )
                await session.commit()
    return sent


async def _apply_paid_outcome(session, payment_id: UUID, *, note: str = "") -> dict:
    """Attach the verified-payment outcome: Decision Log, LeadEvent, lead WON.

    A lead is only moved to WON after a payment is actually ``paid`` (gateway
    capture or owner-confirmed receipt). Never before.
    """
    from collections import OrderedDict
    from sqlalchemy import select as _sel
    from src.models import AcquisitionLead, Decision, LeadEvent, Payment as _Payment
    from src.services import payments as _pm

    # A callback retry or portal poll can arrive while another worker is
    # applying the same paid order. Keep the lock through all outcome writes.
    payment = (
        await session.execute(
            _sel(_Payment).where(_Payment.id == payment_id)
            .with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if not payment or payment.status != "paid":
        return {"applied": False, "reason": "payment not paid"}
    if _pm.is_moyasar_live_test(payment):
        return {"applied": False, "activated": False, "reason": "live test payment"}

    marker = f"payment_ref:{payment.id}"
    existing = (
        await session.execute(_sel(Decision.id).where(Decision.reason == marker).limit(1))
    ).scalar_one_or_none()
    if existing:
        return {"applied": True, "deduplicated": True}

    package = payment.package or "social"
    total_halalas = _pm.payment_total(payment)

    # Activate first: the success entry and the lead's WON status are written
    # only when the paid order really activated the project. A refused order
    # (mismatch -> payment in review) is logged as review and leaves the lead.
    activation = await _pm.activate_subscription(session, payment, commit=False)
    # A refusal (wrong currency/package/amount) moved the payment to review.
    # A lead-only payment with no portal project has nothing to activate and
    # still counts as won once the money is verified.
    activated = not activation.get("review") and (
        bool(activation.get("activated")) or activation.get("reason") == "no matching project"
    )
    session.add(
        Decision(
            decision=(
                f"تم استلام دفعة ({package}) بقيمة {total_halalas // 100} ر.س"
                if activated else
                f"دفعة ({package}) بقيمة {total_halalas // 100} ر.س بانتظار المراجعة — لم يُفعَّل الاشتراك"
            ),
            reason=marker,
            actor="owner",
            evidence=OrderedDict(
                payment_id=str(payment.id), package=package, amount=payment.amount, note=note,
                activation_reason=activation.get("reason"),
            ),
            expected="paid",
            actual="paid" if activated else "review",
            status="resolved" if activated else "review",
            learning=note or "تحقق يدوي من استلام الدفعة",
        )
    )

    if activated and payment.lead_id:
        lead = (
            await session.execute(
                _sel(AcquisitionLead).where(AcquisitionLead.id == payment.lead_id)
            )
        ).scalar_one_or_none()
        if lead and (lead.lead_status or "NEW") != "WON":
            before = lead.lead_status or "NEW"
            from datetime import datetime, timezone
            lead.lead_status = "WON"
            lead.outreach_status = "WON"
            lead.last_contacted_at = datetime.now(timezone.utc)
            session.add(
                LeadEvent(
                    lead_id=lead.id,
                    event_type="status_change",
                    status_before=before,
                    status_after="WON",
                    channel="payment",
                    message=f"دفعة باكية {package} مؤكدة — تحويل العميل إلى WON",
                    note=note or "تم تأكيد استلام الدفعة",
                    created_at=datetime.now(timezone.utc),
                )
            )

    await session.commit()
    if activated:
        from src.services import funnel

        await funnel.track("payment_succeeded", None, {"plan": payment.package or "", "method": payment.gateway or ""})
        if activation.get("activated") and not activation.get("already_active") and not payment.is_renewal:
            await funnel.track("project_activated", None, {"plan": payment.package or ""})
    return {"applied": True, **activation}


@app.post("/api/owner/billing/renewals/run", dependencies=[Depends(require_owner_api)])
async def owner_run_renewals(request: Request, days_before: Optional[int] = None):
    """Owner-only: run one renewal pass now (the scheduler runs it daily).

    Raises renewal invoices for subscriptions ending within ``days_before``
    days, records draft reminders (never sent automatically) and expires
    subscriptions whose 3-day grace has elapsed. Idempotent.
    """
    from src.services import renewals

    days = renewals.RENEWAL_LEAD_DAYS if days_before is None else max(0, min(int(days_before), 60))
    async with app.state.session_factory() as session:
        return await renewals.run_renewals(session, days_before=days, base_url=_public_base_url(request))


@app.post("/api/owner/billing/collections/run", dependencies=[Depends(require_owner_api)])
async def owner_run_collections(request: Request):
    """Owner-only: reminder sequence (D-5/D-1/D0/D+3), failed-payment recovery
    links and overage invoices. Customer messages stay drafts unless
    BILLING_AUTO_SEND is enabled; owner Telegram alerts are always sent."""
    from src.services import collections

    async with app.state.session_factory() as session:
        return await collections.run_collections(session, base_url=_public_base_url(request))


@app.get("/api/owner/billing/zatca/status", dependencies=[Depends(require_owner_api)])
async def owner_zatca_status():
    """Owner-only: which seller details are still missing for ZATCA phase 1."""
    from src.services import zatca

    async with app.state.session_factory() as session:
        return {**zatca.readiness(), "issued": await zatca.count_issued(session)}


@app.post("/api/owner/billing/invoices/{payment_id}/credit-note", dependencies=[Depends(require_owner_api)])
async def owner_credit_note(payment_id: str, request: Request):
    """Owner-only: issue a credit note (إشعار دائن) for a refund. Body:
    ``{"amount": <pre-VAT halalas, optional = full>, "reason": "..."}``."""
    from uuid import UUID

    from sqlalchemy import select

    from src.models import Payment
    from src.services import zatca

    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    try:
        pid = UUID(payment_id)
    except ValueError:
        raise HTTPException(404, "payment not found")
    async with app.state.session_factory() as session:
        payment = (await session.execute(select(Payment).where(Payment.id == pid))).scalar_one_or_none()
        if payment is None:
            raise HTTPException(404, "payment not found")
        try:
            note = await zatca.issue_credit_note(
                session, payment, amount=body.get("amount"), reason=str(body.get("reason") or "استرداد")[:500]
            )
        except (zatca.ZatcaError, TypeError, ValueError) as exc:
            raise HTTPException(422, str(exc))
        return zatca.to_dict(note)


# ---------------------------------------------------------------------------
#  Usage metering (per subscription, monthly) and the founding offer
# ---------------------------------------------------------------------------

def _project_uuid(project_id: str):
    from uuid import UUID as _UUID

    try:
        return _UUID(project_id)
    except (TypeError, ValueError):
        raise HTTPException(422, "project_id must be a valid UUID")


async def _load_project(session, project_id: str):
    from sqlalchemy import select as _sel

    from src.models import ClientProject

    project = (await session.execute(
        _sel(ClientProject).where(ClientProject.id == _project_uuid(project_id))
    )).scalar_one_or_none()
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


@app.get("/api/owner/usage", dependencies=[Depends(require_owner_api)])
async def owner_usage(include_inactive: bool = False):
    """Owner console: current-window usage for every subscription (over-limit first)."""
    from src.services import catalog, usage

    async with app.state.session_factory() as session:
        rows = await usage.owner_usage_report(session, include_inactive=include_inactive)
        await session.commit()
    return {"customers": rows, "over_limit": sum(1 for r in rows if r["over_limit"]),
            "alert_thresholds": list(catalog.USAGE_ALERT_THRESHOLDS)}


@app.get("/api/owner/usage/{project_id}", dependencies=[Depends(require_owner_api)])
async def owner_usage_project(project_id: str):
    from src.services import usage

    async with app.state.session_factory() as session:
        project = await _load_project(session, project_id)
        row = await usage.current_usage(session, project)
        await session.commit()
        return usage.usage_summary(project, row)


class UsageEventRequest(BaseModel):
    kind: str                      # "conversation" | "voice" | "meta_fee"
    quantity: int = 1              # conversation: ignored; voice: seconds; meta_fee: halalas
    contact: Optional[str] = None  # conversation: the customer's handle/number
    channel: str = "whatsapp"
    ref: Optional[str] = None      # call id / message id: counted once


@app.post("/api/owner/usage/{project_id}/events", dependencies=[Depends(require_owner_api)])
async def owner_record_usage(project_id: str, body: UsageEventRequest):
    """Record usage from a channel that is not wired to a webhook yet (e.g. the
    voice provider's call log) or a manual correction. Never cuts service."""
    from src.services import usage

    async with app.state.session_factory() as session:
        project = await _load_project(session, project_id)
        if body.kind == "conversation":
            result = await usage.record_conversation(session, project, body.contact or "", body.channel, ref=body.ref)
        elif body.kind == "voice":
            result = await usage.record_voice(session, project, body.quantity, contact=body.contact, ref=body.ref)
        elif body.kind == "meta_fee":
            result = await usage.record_meta_fee(session, project, body.quantity, ref=body.ref)
        else:
            raise HTTPException(422, "kind must be conversation, voice or meta_fee")
        await session.commit()
        return result


class WhatsAppNumberRequest(BaseModel):
    phone_number_id: Optional[str] = None


@app.post("/api/owner/projects/{project_id}/whatsapp-number", dependencies=[Depends(require_owner_api)])
async def owner_link_whatsapp_number(project_id: str, body: WhatsAppNumberRequest):
    """Link the subscriber's own WhatsApp Cloud number (Meta phone_number_id) so
    its webhook traffic is metered against this subscription. Empty unlinks."""
    async with app.state.session_factory() as session:
        project = await _load_project(session, project_id)
        value = (body.phone_number_id or "").strip()[:64] or None
        if value and not value.isdigit():
            raise HTTPException(422, "phone_number_id must be digits")
        project.wa_phone_number_id = value
        await session.commit()
        return {"project_id": str(project.id), "wa_phone_number_id": value}


@app.get("/api/founding")
async def founding_public():
    """Public: founding seats left (pricing page / portal)."""
    from src.services import catalog, founding

    if not catalog.founding_enabled():
        return {"enabled": False}
    async with app.state.session_factory() as session:
        st = await founding.status(session)
    return {"enabled": True} | {k: st[k] for k in ("seats_total", "seats_remaining", "available", "annual_pct", "monthly_pct",
                               "monthly_commitment_months", "waives_setup_fee")}


@app.get("/api/owner/founding", dependencies=[Depends(require_owner_api)])
async def owner_founding():
    from src.services import founding

    async with app.state.session_factory() as session:
        return {"status": await founding.status(session), "customers": await founding.founding_projects(session)}


@app.post("/api/owner/founding/{project_id}/revoke", dependencies=[Depends(require_owner_api)])
async def owner_revoke_founding(project_id: str):
    """Revoke a founding seat: frees it and ends the discount on future renewals."""
    from src.services import founding

    async with app.state.session_factory() as session:
        project = await _load_project(session, project_id)
        result = await founding.revoke(session, project)
        if not result["revoked"]:
            raise HTTPException(409, result["reason"])
        return result


@app.get("/api/owner/summary", dependencies=[Depends(require_owner_api)])
async def owner_summary(response: Response):
    """Owner-only, read-only snapshot for the command center and assistant bots:
    revenue/MRR, plans, renewals due in 7 days, unpaid orders and bank transfers
    awaiting confirmation, founding seats, usage flags (80/100%), review queue,
    leads pipeline and site health. No secrets, no writes."""
    from src.services import owner_summary as _os

    async with app.state.session_factory() as session:
        data = await _os.build_summary(session)
        await session.rollback()
    response.headers["Cache-Control"] = "no-store"
    return data


@app.get("/owner/command", include_in_schema=False)
async def owner_command_center(request: Request):
    return _to_owner_panel(request)


@app.post("/api/owner/billing/backfill", dependencies=[Depends(require_owner_api)])
async def owner_backfill_subscriptions(apply: bool = False):
    """Owner-only: put legacy active subscribers (no period end) on the renewal
    cycle and staff paid add-on agents. Dry run unless ``apply=true``."""
    from src.services import renewals

    async with app.state.session_factory() as session:
        return await renewals.backfill_legacy_subscriptions(session, dry_run=not apply)


class ConfirmReceivedRequest(BaseModel):
    confirmed_by: str = "owner"
    note: Optional[str] = None


@app.post("/api/payments/{payment_id}/confirm-received", dependencies=[Depends(require_owner_api)])
async def confirm_payment_received(payment_id: str, body: ConfirmReceivedRequest, request: Request):
    """Owner-only: mark a manual (bank-transfer/invoice) payment as actually received."""
    from uuid import UUID as _UUID

    from sqlalchemy import select as _select
    from src.models import Payment as _Payment
    from src.services import payments as _pm

    try:
        payment_uuid = _UUID(payment_id)
    except ValueError:
        raise HTTPException(422, "invalid payment id")

    async with app.state.session_factory() as session:
        payment = (
            await session.execute(_select(_Payment).where(_Payment.id == payment_uuid).with_for_update())
        ).scalar_one_or_none()
        if not payment:
            raise HTTPException(404, "Payment not found")

        already_paid = payment.status == "paid"
        provider = _pm.payment_provider(payment)
        live_probe = _pm.is_moyasar_live_test(payment)
        if already_paid and (provider != "none" or live_probe):
            return {"payment_id": str(payment.id), "status": "paid", "already_paid": True}

        if payment.gateway == "paypal" and payment.gateway_payment_id:
            raise HTTPException(409, "PayPal payment must be captured through PayPal")
        if provider == "moyasar" or live_probe:
            raise HTTPException(409, "Moyasar payment must be verified through Moyasar")

        note = (body.note or "التحقق يدوي من استلام التحويل البنكي/فاتورة").strip()
        if not already_paid:
            payment.status = "paid"
            await session.flush()
        outcome = await _apply_paid_outcome(session, payment.id, note=note)
        if already_paid:
            return {"payment_id": str(payment.id), "status": payment.status, "already_paid": True}

        return {
            "payment_id": str(payment.id),
            "status": payment.status,
            "amount": payment.amount,
            "vat": _pm.payment_vat(payment),
            "total": _pm.payment_total(payment),
            "invoice_url": f"/invoice/{payment.id}",
            "outcome": outcome,
        }


@app.post(
    "/api/payments/{payment_id}/transfer-reported",
    dependencies=[Depends(rate_limit_transfer_report)],
)
async def report_transfer_sent(payment_id: str, request: Request):
    """Guest bank-transfer reports are closed. Pay by card through Moyasar."""
    del payment_id, request
    raise HTTPException(400, "Bank transfer is not available. Pay by card through Moyasar.")


@app.post(
    "/api/payments/{payment_id}/transfer-receipt",
    dependencies=[Depends(rate_limit_transfer_report)],
)
async def upload_transfer_receipt(payment_id: str, request: Request):
    """Guest transfer receipts are closed. Pay by card through Moyasar."""
    del payment_id, request
    raise HTTPException(400, "Bank transfer is not available. Pay by card through Moyasar.")


@app.get(
    "/api/owner/payments/{payment_id}/transfer-receipt",
    dependencies=[Depends(require_owner_api)],
)
async def download_transfer_receipt(payment_id: str):
    """Owner downloads the receipt a guest attached. Guests cannot read it back."""
    from uuid import UUID as _UUID

    from fastapi.responses import Response
    from sqlalchemy import select as _select

    from src.models import Payment as _Payment

    try:
        payment_uuid = _UUID(payment_id)
    except ValueError:
        raise HTTPException(422, "invalid payment id")
    async with app.state.session_factory() as session:
        payment = (
            await session.execute(_select(_Payment).where(_Payment.id == payment_uuid))
        ).scalar_one_or_none()
        if not payment or not payment.transfer_receipt:
            raise HTTPException(404, "Receipt not found")
        body = bytes(payment.transfer_receipt)
        mime = payment.transfer_receipt_mime or "application/octet-stream"
        name = payment.transfer_receipt_filename or "receipt"
    return Response(
        content=body,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.get("/invoice/{payment_id}")
async def invoice_page(request: Request, payment_id: str):
    from uuid import UUID

    from sqlalchemy import select

    from src.models import Payment
    from src.services import payments as pm
    from src.services import policies

    locale = _request_locale(request)

    # A malformed id used to raise ValueError and answer 500. Anything that is
    # not a resolvable invoice lands on the recovery page below instead, because
    # this URL is handed to a buyer at the exact moment they decide to pay.
    payment = None
    tax_invoice, credit_notes = None, []
    try:
        parsed = UUID(payment_id)
    except (ValueError, AttributeError, TypeError):
        parsed = None
    if parsed is not None:
        async with app.state.session_factory() as session:
            result = await session.execute(select(Payment).where(Payment.id == parsed))
            payment = result.scalar_one_or_none()
            if payment is not None:
                # ZATCA phase 1: a paid order gets its numbered simplified tax
                # invoice (issued once); unpaid orders render as a pro-forma.
                from src.services import zatca

                tax_invoice = await zatca.ensure_invoice(session, payment)
                credit_notes = await zatca.credit_notes_for(session, payment.id) if tax_invoice else []

    if not payment:
        return templates.TemplateResponse(
            request,
            "invoice_missing.html" if locale == "ar" else "invoice_missing_en.html",
            {"missing_ref": payment_id[:8]},
            status_code=404,
        )

    from datetime import timedelta as _td

    from src.services import zatca

    zp = zatca.preview(payment)
    template = "invoice.html" if locale == "ar" else "invoice_en.html"
    return templates.TemplateResponse(
        request,
        template,
        {
            "payment": payment,
            "tax_invoice": tax_invoice,
            "credit_notes": credit_notes,
            "seller": tax_invoice.seller if tax_invoice else zatca.seller(),
            "lines": tax_invoice.lines if tax_invoice else zp["lines"],
            "qr_svg": zatca.qr_svg(tax_invoice.qr_tlv) if tax_invoice and tax_invoice.qr_tlv else None,
            "issued_riyadh": (tax_invoice.issued_at + _td(hours=3)).strftime("%Y-%m-%d %H:%M")
            if tax_invoice and tax_invoice.issued_at else None,
            # Issued documents render from their stored figures, never the
            # current VAT_RATE (an invoice issued at 15% stays a tax invoice).
            "base": int(tax_invoice.subtotal) if tax_invoice else payment.amount,
            "vat": int(tax_invoice.vat_total) if tax_invoice else pm.payment_vat(payment),
            "total": int(tax_invoice.total) if tax_invoice else pm.payment_total(payment),
            "has_vat": (int(tax_invoice.vat_total) if tax_invoice else pm.payment_vat(payment)) > 0,
            "xfer": None,
            "consent_needed": payment.status != "paid" and payment.refund_consent_at is None,
            "refund_consent_ar": policies.REFUND_CONSENT_AR,
            "refund_consent_en": policies.REFUND_CONSENT_EN,
            "card_enabled": payment.status != "paid" and pm.moyasar_collects_money() and (
                (payment.gateway == "moyasar" and bool(payment.gateway_payment_id))
                or (payment.gateway == "invoice" and bool(settings.moyasar_api_secret))
            ),
            "paypal_enabled": payment.status not in ("paid", pm.REVIEW_STATUS)
            and payment.gateway in ("invoice", "paypal")
            and pm.customer_paypal_enabled()
            and pm.paypal_collects_money(),
            "paypal_usd": (
                f"{pm.sar_halalas_to_usd_cents(pm.payment_total(payment)) / 100:.2f}"
                if pm.paypal_collects_money() else None
            ),
        },
    )


@app.get("/api/payments/{payment_id}")
async def get_payment(payment_id: str, request: Request):
    from uuid import UUID
    from src.core.portal_auth import can_access_payment
    from src.models import Payment as _Payment
    from src.services import payments as pm

    async with app.state.session_factory() as session:
        try:
            pid = UUID(payment_id)
        except ValueError:
            raise HTTPException(404, "Payment not found")
        # Authorize before verify_payment: a stranger must not trigger a gateway call.
        row = await session.get(_Payment, pid)
        if row is None or not await can_access_payment(session, request, row):
            raise HTTPException(404, "Payment not found")
        try:
            payment = await pm.verify_payment(session, pid)
        except ValueError:
            raise HTTPException(404, "Payment not found")
        except pm.PaymentNotFound as e:
            raise HTTPException(404, str(e))
        except pm.PaymentError as e:
            # Gateway unreachable/erroring: report it, never as "not found".
            raise HTTPException(502, str(e))

        if payment.status == "paid":
            await _apply_paid_outcome(session, payment.id, note="مؤكد عبر بوابة الدفع")

    return {
        "payment_id": str(payment.id),
        "status": payment.status,
        "amount": payment.amount,
        "currency": payment.currency,
        "package": payment.package,
        "description": payment.description,
        "gateway": payment.gateway,
        "gateway_payment_id": payment.gateway_payment_id,
        "vat": pm.payment_vat(payment),
        "total": pm.payment_total(payment),
    }


@app.post(
    "/api/payments/{payment_id}/pay-card",
    dependencies=[Depends(rate_limit_transfer_report)],
)
async def pay_invoice_by_card(payment_id: str, body: InvoiceConsentRequest, request: Request):
    """Buyer pays an owner-raised invoice by card (Moyasar) from /invoice/<id>."""
    from uuid import UUID as _UUID

    from sqlalchemy import select as _select

    from src.models import Payment as _Payment
    from src.services import payments as _pm

    try:
        payment_uuid = _UUID(payment_id)
    except ValueError:
        raise HTTPException(422, "invalid payment id")
    _require_refund_consent(body.refund_consent)

    base = _public_base_url(request)
    async with app.state.session_factory() as session:
        payment = (
            await session.execute(_select(_Payment).where(_Payment.id == payment_uuid))
        ).scalar_one_or_none()
        if not payment:
            raise HTTPException(404, "Payment not found")
        if payment.status == "paid":
            raise HTTPException(409, "This invoice is already paid")
        if payment.status == _pm.REVIEW_STATUS:
            raise HTTPException(409, "This invoice is under review")
        _record_refund_consent(payment)
        await session.commit()

        if not _pm.moyasar_collects_money():
            raise HTTPException(503, _pm.CHECKOUT_UNAVAILABLE_AR)

        # Keep the invoice row locked until its hosted reference is saved.
        # Simultaneous retries then reuse the same link across workers.
        payment = (
            await session.execute(
                _select(_Payment).where(_Payment.id == payment_uuid)
                .with_for_update().execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if not payment:
            raise HTTPException(404, "Payment not found")
        if payment.status == "paid":
            raise HTTPException(409, "This invoice is already paid")
        if payment.status == _pm.REVIEW_STATUS:
            raise HTTPException(409, "This invoice is under review")
        if payment.gateway == "moyasar" and payment.gateway_payment_id:
            return {
                "payment_id": str(payment.id),
                "gateway": "moyasar",
                "redirect_url": f"https://checkout.moyasar.com/invoices/{payment.gateway_payment_id}?lang=ar",
            }
        if payment.gateway == "paypal" and payment.gateway_payment_id:
            raise HTTPException(409, "This invoice is settled through PayPal")
        try:
            data = await _pm.initiate_moyasar(
                session,
                payment,
                _pm.source_credit_card(),
                success_url=f"{base}/payment/success?{_payment_return_qs(payment)}",
                back_url=f"{base}/invoice/{payment.id}",
                callback_url=f"{base}{_MOYASAR_INVOICE_CALLBACK_PATH}",
            )
        except _pm.PaymentError:
            get_logger(__name__).warning("moyasar invoice start failed")
            raise HTTPException(502, "card payment unavailable")
        return {
            "payment_id": str(payment.id),
            "gateway": "moyasar",
            "redirect_url": data["checkout_url"],
        }


_MOYASAR_VERIFICATION_CODE = re.compile(r"^\d{6}$")
# Hosted-invoice callback_url. No secret_token; settled only from a fresh API fetch.
_MOYASAR_INVOICE_CALLBACK_PATH = "/webhooks/moyasar/invoice"
# Hidden owner probe. Not linked from the site, not in the sitemap or llms.txt.
_MOYASAR_LIVE_TEST_PATH = "/payment/moyasar-live-test"
_MOYASAR_CHECKOUT_HOSTS = frozenset({"checkout.moyasar.com"})


def _moyasar_verification_code(event: dict) -> str | None:
    """Six-digit ``data.verification_code``, or None. Nothing else is returned."""
    data = event.get("data")
    if not isinstance(data, dict):
        return None
    raw = data.get("verification_code")
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        text = str(raw)
    elif isinstance(raw, str):
        text = raw.strip()
    else:
        return None
    if _MOYASAR_VERIFICATION_CODE.fullmatch(text):
        return text
    return None


def _configured_moyasar_webhook_secret() -> bytes:
    return (settings.moyasar_webhook_secret or "").strip().encode()


def _moyasar_secret_ok(event: dict, expected: bytes) -> bool:
    """Constant-time match of the body ``secret_token``. The value is not logged."""
    supplied = event.get("secret_token")
    if not isinstance(supplied, str) or not supplied:
        return False
    try:
        return hmac.compare_digest(supplied.encode(), expected)
    except Exception:  # noqa: BLE001 — a non-bytes token is a mismatch, not a crash
        return False


@app.post("/webhooks/moyasar")
async def moyasar_webhook(request: Request):
    """Server-to-server notification from Moyasar.

    ``webhook_verification`` is Moyasar's one-time ping. It is accepted
    immediately and is not a payment, whether or not a secret is configured.
    The 6-digit code is logged once so an admin can type it into the Moyasar
    dashboard. It is not echoed in the response.

    Payment events require ``MOYASAR_WEBHOOK_SECRET``. Moyasar echoes that
    shared secret as ``secret_token`` in the JSON body. No signature header
    is documented. The token is compared with ``hmac.compare_digest``. A
    mismatch is 401 and Moyasar is not called. When the secret is missing or
    blank, every payment event is refused with 503 and a warning is logged.
    The secret is never logged. A matching event is still settled only after
    ``verify_payment`` re-fetches the order from the Moyasar API.
    """
    from src.services import payments as pm

    try:
        event = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "invalid JSON")
    if not isinstance(event, dict):
        raise HTTPException(400, "invalid payload")

    if str(event.get("type") or "") == "webhook_verification":
        code = _moyasar_verification_code(event)
        if code:
            logger.info("MOYASAR_WEBHOOK_VERIFICATION_CODE=%s", code)
        else:
            logger.info("moyasar webhook_verification received without a 6-digit code")
        return {"ok": True, "type": "webhook_verification"}

    expected = _configured_moyasar_webhook_secret()
    if not expected:
        logger.warning(
            "refusing POST /webhooks/moyasar because MOYASAR_WEBHOOK_SECRET is not configured"
        )
        raise HTTPException(503, "webhook secret is not configured")
    if not _moyasar_secret_ok(event, expected):
        raise HTTPException(401, "invalid secret_token")

    async with app.state.session_factory() as session:
        try:
            result = await pm.handle_moyasar_webhook(session, event)
        except pm.PaymentError:
            raise HTTPException(502, "could not verify with Moyasar")
        if result.get("status") == "paid":
            from uuid import UUID as _UUID

            outcome = await _apply_paid_outcome(session, _UUID(result["payment_id"]), note="webhook ميسر")
            if outcome.get("review"):
                result["status"] = pm.REVIEW_STATUS
    return result


@app.post(_MOYASAR_INVOICE_CALLBACK_PATH)
async def moyasar_invoice_callback(request: Request):
    """Hosted-invoice ``callback_url`` notification from Moyasar.

    Moyasar posts the invoice object here when an invoice we created changes.
    It carries no ``secret_token``, so the body is never trusted: it only
    names the order. The order is looked up by ``metadata.order_id`` (or the
    invoice id), the body's ``id`` must equal the invoice id we stored, and
    the status is decided by ``verify_payment`` re-fetching the invoice from
    the Moyasar API (amount and currency checked). Unknown or mismatched
    bodies are a 200 no-op so Moyasar does not retry forever.
    """
    from uuid import UUID as _UUID

    from sqlalchemy import select as _select

    from src.models import Payment as _Payment
    from src.services import payments as pm

    try:
        body = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "invalid JSON")
    if not isinstance(body, dict):
        raise HTTPException(400, "invalid payload")
    # Accept either the bare invoice object or an event-shaped wrapper.
    data = body.get("data") if isinstance(body.get("data"), dict) else body
    ref = data.get("invoice_id") or data.get("id")
    if not isinstance(ref, str) or not ref:
        return {"ok": True, "ignored": "no invoice id"}
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}

    async with app.state.session_factory() as session:
        payment = None
        order_id = metadata.get("order_id")
        if order_id:
            try:
                payment = (
                    await session.execute(_select(_Payment).where(_Payment.id == _UUID(str(order_id))))
                ).scalar_one_or_none()
            except ValueError:
                payment = None
        if payment is None:
            payment = (
                await session.execute(_select(_Payment).where(_Payment.gateway_payment_id == ref))
            ).scalars().first()
        if payment is None or payment.gateway_payment_id != ref or pm.payment_provider(payment) != "moyasar":
            return {"ok": True, "ignored": "unknown order"}
        already_paid = payment.status == "paid"
        if not already_paid:
            try:
                payment = await pm.verify_payment(session, payment.id)
            except pm.PaymentError:
                raise HTTPException(502, "could not verify with Moyasar")
        if payment.status == "paid":
            await _apply_paid_outcome(session, payment.id, note="invoice callback ميسر")
        return {"ok": True, "payment_id": str(payment.id), "status": payment.status, "already": already_paid}


@app.post(
    "/api/payments/{payment_id}/pay-paypal",
    dependencies=[Depends(rate_limit_transfer_report)],
)
async def pay_invoice_with_paypal(payment_id: str, body: InvoiceConsentRequest, request: Request):
    """Buyer pays an invoice with PayPal (charged in USD at the riyal peg).

    Same refund consent as checkout (422 without it). Returns the
    PayPal approval URL plus the USD amount that will be charged.
    """
    from uuid import UUID as _UUID

    from sqlalchemy import select as _select

    from src.models import Payment as _Payment
    from src.services import payments as pm

    try:
        payment_uuid = _UUID(payment_id)
    except ValueError:
        raise HTTPException(422, "invalid payment id")
    _require_refund_consent(body.refund_consent)
    if not pm.customer_paypal_enabled() or not pm.paypal_collects_money():
        raise HTTPException(503, "PayPal is not available.")
    base = _public_base_url(request)
    async with app.state.session_factory() as session:
        payment = (
            await session.execute(_select(_Payment).where(_Payment.id == payment_uuid))
        ).scalar_one_or_none()
        if not payment:
            raise HTTPException(404, "Payment not found")
        if payment.status in ("paid", pm.REVIEW_STATUS):
            raise HTTPException(409, "This invoice is already paid")
        _record_refund_consent(payment)
        await session.commit()
        try:
            order = await pm.create_paypal_order(
                session,
                payment,
                return_url=f"{base}/payment/success?{_payment_return_qs(payment)}",
                cancel_url=f"{base}/invoice/{payment.id}",
            )
        except pm.PaymentError as exc:
            raise HTTPException(502, f"PayPal unavailable: {str(exc)[:200]}")
        return {
            "payment_id": str(payment.id),
            "status": payment.status,
            "gateway": "paypal",
            "order_id": order["order_id"],
            "redirect_url": order["approval_url"],
            "total": pm.payment_total(payment),
            "charge_currency": order["currency"],
            "charge_amount": order["amount_usd"],
            "sar_per_usd": settings.paypal_sar_per_usd,
        }


@app.post("/webhooks/paypal")
async def paypal_webhook(request: Request):
    """PayPal webhook. Signature verified with PayPal (PAYPAL_WEBHOOK_ID); the
    order is then re-fetched and decided server-side. Replays are a 200 no-op."""
    from src.services import payments as pm

    try:
        event = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "invalid JSON")
    if not isinstance(event, dict):
        raise HTTPException(400, "invalid payload")
    try:
        verified = await pm.verify_paypal_webhook(request.headers, event)
    except pm.PaymentError as exc:
        raise HTTPException(502, f"could not verify with PayPal: {exc}")
    if not verified:
        raise HTTPException(401, "invalid PayPal signature")

    async with app.state.session_factory() as session:
        try:
            result = await pm.handle_paypal_webhook(session, event)
        except pm.PaymentError as exc:
            raise HTTPException(502, f"could not settle with PayPal: {exc}")
        if result.get("status") == "paid" and not result.get("already"):
            from uuid import UUID as _UUID

            await _apply_paid_outcome(session, _UUID(result["payment_id"]), note="webhook PayPal")
        if result.get("alert"):
            try:
                from src.services import telegram_sender

                await telegram_sender.send_owner_alert(
                    f"⚠️ PayPal {result['alert']} — payment {result['payment_id']}. راجع الاسترداد/الإلغاء يدوياً."
                )
            except Exception:  # noqa: BLE001
                pass
    return result


_LIVE_TEST_HEADERS = {
    "X-Robots-Tag": "noindex, nofollow",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}


def _moyasar_live_test_token_ok(request: Request) -> bool:
    """True only when TEST_PAYMENT_TOKEN is set and the query token matches.

    The token is hashed before the compare so the check does not leak its
    length. It is never logged.
    """
    import hashlib
    import hmac

    expected = (settings.test_payment_token or "").strip()
    if not expected:
        return False
    supplied = request.query_params.get("token")
    if not isinstance(supplied, str):
        supplied = ""
    else:
        supplied = supplied.strip()
    return hmac.compare_digest(
        hashlib.sha256(supplied.encode()).digest(),
        hashlib.sha256(expected.encode()).digest(),
    )


def _moyasar_live_test_page(request: Request, *, closed: bool, error: bool):
    from src.services import payments as pm

    return templates.TemplateResponse(
        request,
        "moyasar_live_test.html",
        {
            "closed": closed,
            "error": error,
            "amount_sar": f"{pm.MOYASAR_LIVE_TEST_HALALAS / 100:.2f}",
            "description": pm.MOYASAR_LIVE_TEST_DESCRIPTION,
            "closed_message": pm.CHECKOUT_UNAVAILABLE_AR,
        },
        status_code=502 if error else 200,
        headers=_LIVE_TEST_HEADERS,
    )


@app.get(_MOYASAR_LIVE_TEST_PATH)
async def moyasar_live_test_page(request: Request):
    """Hidden 1 SAR page. 404 unless the query token matches TEST_PAYMENT_TOKEN."""
    if not _moyasar_live_test_token_ok(request):
        raise HTTPException(404, "Not Found")
    from src.services import payments as pm

    return _moyasar_live_test_page(request, closed=not pm.moyasar_collects_money(), error=False)


@app.post(_MOYASAR_LIVE_TEST_PATH)
async def moyasar_live_test_start(request: Request):
    """Start the same hosted Moyasar invoice the guest checkout uses.

    Amount is fixed at 100 halalas. The webhook URL is ``/webhooks/moyasar``.
    No subscription is created here or when the webhook later marks it paid.
    """
    if not _moyasar_live_test_token_ok(request):
        raise HTTPException(404, "Not Found")
    from src.services import payments as pm

    if not pm.moyasar_collects_money():
        return _moyasar_live_test_page(request, closed=True, error=False)
    base = _public_base_url(request)
    async with app.state.session_factory() as session:
        payment = await pm.create_moyasar_live_test_payment(session)
        return_url = f"{base}{_MOYASAR_LIVE_TEST_PATH}/result?{_payment_return_qs(payment)}"
        try:
            data = await pm.initiate_moyasar(
                session,
                payment,
                pm.source_credit_card(),
                success_url=return_url,
                back_url=return_url,
                callback_url=f"{base}{_MOYASAR_INVOICE_CALLBACK_PATH}",
            )
        except pm.PaymentError:
            await session.delete(payment)
            await session.commit()
            return _moyasar_live_test_page(request, closed=False, error=True)
        checkout = data.get("checkout_url") if isinstance(data, dict) else None
        parts = urlsplit(checkout or "")
        if parts.scheme != "https" or parts.hostname not in _MOYASAR_CHECKOUT_HOSTS:
            await session.delete(payment)
            await session.commit()
            return _moyasar_live_test_page(request, closed=False, error=True)
    return RedirectResponse(checkout, status_code=303, headers=_LIVE_TEST_HEADERS)


@app.get(f"{_MOYASAR_LIVE_TEST_PATH}/result")
async def moyasar_live_test_result(request: Request):
    """Return page for the 1 SAR probe. Confirms status with Moyasar and stops.

    The signed payment token from the return URL is required. This does not
    call ``_apply_paid_outcome``, so a paid probe cannot activate a project.
    """
    from uuid import UUID

    from sqlalchemy import select

    from src.core.portal_auth import payment_token_valid
    from src.models import Payment
    from src.services import payments as pm

    try:
        payment_id = UUID(request.query_params.get("id") or "")
    except ValueError:
        raise HTTPException(404, "Not Found")
    async with app.state.session_factory() as session:
        payment = (
            await session.execute(select(Payment).where(Payment.id == payment_id))
        ).scalar_one_or_none()
        if payment is None or not pm.is_moyasar_live_test(payment):
            raise HTTPException(404, "Not Found")
        if not payment_token_valid(request.query_params.get("pt"), payment.id):
            raise HTTPException(404, "Not Found")
        state = payment.status
        if state not in ("paid", pm.REVIEW_STATUS, "failed"):
            try:
                payment = await pm.verify_payment(session, payment.id)
                state = payment.status
            except pm.PaymentError:
                state = "unconfirmed"
        shown_id = str(payment.id)
    if state == "paid":
        outcome = "paid"
    elif state == "failed":
        outcome = "failed"
    elif state == pm.REVIEW_STATUS:
        outcome = "review"
    elif state == "unconfirmed":
        outcome = "unconfirmed"
    else:
        outcome = "pending"
    return templates.TemplateResponse(
        request,
        "moyasar_live_test_result.html",
        {
            "outcome": outcome,
            "payment_id": shown_id,
            "amount_sar": f"{pm.MOYASAR_LIVE_TEST_HALALAS / 100:.2f}",
            "description": pm.MOYASAR_LIVE_TEST_DESCRIPTION,
        },
        headers=_LIVE_TEST_HEADERS,
    )


@app.get("/payment/success")
async def payment_success(request: Request, id: Optional[str] = None):
    return templates.TemplateResponse(request, "payment_status.html", {"result": "success", "payment_id": id})


@app.get("/payment/failure")
async def payment_failure(request: Request, id: Optional[str] = None):
    return templates.TemplateResponse(request, "payment_status.html", {"result": "failure", "payment_id": id})
