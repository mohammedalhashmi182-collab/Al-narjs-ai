from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    environment: str = Field(default="development", alias="ENVIRONMENT")
    owner_team_preview: bool = Field(default=False, alias="OWNER_TEAM_PREVIEW")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_json: bool = Field(default=False, alias="LOG_JSON")
    timezone: str = Field(default="UTC", alias="TIMEZONE")

    database_url: str = Field(
        default="sqlite+aiosqlite:///ai_agent_system.db",
        alias="DATABASE_URL",
    )
    database_echo: bool = Field(default=False, alias="DATABASE_ECHO")

    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    ollama_default_model: str = Field(default="deepseek-r1", alias="OLLAMA_DEFAULT_MODEL")
    ollama_timeout: float = Field(default=120.0, alias="OLLAMA_TIMEOUT")
    ollama_max_connections: int = Field(default=10, alias="OLLAMA_MAX_CONNECTIONS")

    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    openai_default_model: str = Field(default="gpt-4o-mini", alias="OPENAI_DEFAULT_MODEL")

    groq_api_key: str | None = Field(default=None, alias="GROQ_API_KEY")
    # Free-tier Groq model. llama-3.1-70b-versatile is retired.
    groq_default_model: str = Field(default="qwen/qwen3.8-27b", alias="GROQ_DEFAULT_MODEL")
    # Scoped tool token: read and insert on the pipeline only. Never a real value here.
    orchestration_api_token: str | None = Field(default=None, alias="ORCHESTRATION_API_TOKEN")

    anthropic_api_key: str | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    anthropic_default_model: str = Field(default="claude-3-5-sonnet-20241022", alias="ANTHROPIC_DEFAULT_MODEL")

    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    gemini_base_url: str = Field(default="https://generativelanguage.googleapis.com/v1beta/openai", alias="GEMINI_BASE_URL")
    gemini_default_model: str = Field(default="gemini-3.6-flash", alias="GEMINI_DEFAULT_MODEL")

    moonshot_api_key: str | None = Field(default=None, alias="MOONSHOT_API_KEY")
    moonshot_base_url: str = Field(default="https://api.moonshot.ai/v1", alias="MOONSHOT_BASE_URL")
    moonshot_default_model: str = Field(default="kimi-k2.7-code", alias="MOONSHOT_DEFAULT_MODEL")

    # OpenRouter — OpenAI-compatible aggregator (optional; set OPENROUTER_API_KEY to enable).
    # Registered as a resilience fallback for the gemini chain, so generation keeps working
    # when Gemini/Moonshot are down. Falls back at priority 30 (after moonshot, before raising).
    openrouter_api_key: str | None = Field(default=None, alias="OPENROUTER_API_KEY")
    openrouter_base_url: str = Field(default="https://openrouter.ai/api/v1", alias="OPENROUTER_BASE_URL")
    openrouter_default_model: str = Field(default="openai/gpt-4o-mini", alias="OPENROUTER_DEFAULT_MODEL")

    code_executor_timeout: int = Field(default=30, alias="CODE_EXECUTOR_TIMEOUT")

    secret_key: str = Field(alias="SECRET_KEY")
    algorithm: str = Field(default="HS256", alias="ALGORITHM")
    access_token_expire_minutes: int = Field(default=30, alias="ACCESS_TOKEN_EXPIRE_MINUTES")
    refresh_token_expire_days: int = Field(default=7, alias="REFRESH_TOKEN_EXPIRE_DAYS")

    cors_origins: Annotated[list[str], NoDecode] = Field(default=["https://alnarjisai.com", "https://www.alnarjisai.com", "https://karmaai.online", "https://www.karmaai.online", "http://localhost:3000", "http://localhost:8000"], alias="CORS_ORIGINS")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> Any:
        """Accept a JSON array or a comma-separated string (as in .env.example)."""
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    pass
            return [part.strip() for part in text.split(",") if part.strip()]
        return value

    domain: str = Field(default="alnarjisai.com", alias="DOMAIN")
    www_domain: str = Field(default="www.alnarjisai.com", alias="WWW_DOMAIN")

    scheduler_timezone: str = Field(default="UTC", alias="SCHEDULER_TIMEZONE")
    scheduler_max_instances: int = Field(default=1, alias="SCHEDULER_MAX_INSTANCES")

    queue_worker_concurrency: int = Field(default=4, alias="QUEUE_WORKER_CONCURRENCY")
    queue_max_retries: int = Field(default=3, alias="QUEUE_MAX_RETRIES")
    queue_retry_delay: float = Field(default=5.0, alias="QUEUE_RETRY_DELAY")

    # Moyasar (ميسر) hosted checkout. Read from the environment only; never hardcode.
    # MOYASAR_API_SECRET is the secret key (sk_live_…). MOYASAR_PUBLISHABLE_KEY is
    # the publishable key (pk_live_…). MOYASAR_WEBHOOK_SECRET is the dashboard
    # shared secret echoed as secret_token. Payment events are refused when it
    # is empty. Test-prefixed keys do not open guest checkout.
    # TEST_PAYMENT_TOKEN gates the hidden 1 SAR live probe.
    moyasar_api_secret: str | None = Field(default=None, alias="MOYASAR_API_SECRET")
    moyasar_publishable_key: str | None = Field(default=None, alias="MOYASAR_PUBLISHABLE_KEY")
    moyasar_webhook_secret: str | None = Field(default=None, alias="MOYASAR_WEBHOOK_SECRET")
    test_payment_token: str | None = Field(default=None, alias="TEST_PAYMENT_TOKEN")
    payment_success_url: str = Field(default="/payment/success", alias="PAYMENT_SUCCESS_URL")
    payment_failure_url: str = Field(default="/payment/failure", alias="PAYMENT_FAILURE_URL")
    # Canonical public origin, e.g. https://alnarjisai.com. Gateway return URLs are
    # built from it so they are never http:// behind the TLS-terminating proxy.
    public_base_url: str | None = Field(default=None, alias="PUBLIC_BASE_URL")

    # PayPal (international checkout)
    paypal_client_id: str | None = Field(default=None, alias="PAYPAL_CLIENT_ID")
    paypal_client_secret: str | None = Field(default=None, alias="PAYPAL_CLIENT_SECRET")
    paypal_mode: str = Field(default="sandbox", alias="PAYPAL_MODE")  # sandbox | live
    paypal_webhook_id: str | None = Field(default=None, alias="PAYPAL_WEBHOOK_ID")
    # PayPal does not settle SAR: the VAT-inclusive SAR total is charged in USD
    # at the fixed riyal peg (3.75 SAR per USD).
    paypal_sar_per_usd: float = Field(default=3.75, alias="PAYPAL_SAR_PER_USD")
    # Unused by guest checkout. Bank transfer and the IBAN QR are not offered.
    # Kept so an older environment file still loads.
    payment_iban: str | None = Field(default=None, alias="PAYMENT_IBAN")
    payment_account_name: str | None = Field(default=None, alias="PAYMENT_ACCOUNT_NAME")
    payment_bank_name: str | None = Field(default=None, alias="PAYMENT_BANK_NAME")
    payment_bank_name_en: str | None = Field(default=None, alias="PAYMENT_BANK_NAME_EN")

    # Launch promo (single code, percentage off first charge) — disabled when PROMO_CODE empty
    promo_code: str | None = Field(default=None, alias="PROMO_CODE")
    promo_percent: int = Field(default=50, alias="PROMO_PERCENT")
    promo_expires: str | None = Field(default=None, alias="PROMO_EXPIRES")  # ISO date, e.g. 2026-09-10

    # Privacy-friendly analytics: set IDs to inject tags, else nothing is loaded.
    # A Meta Pixel ID is a public client-side identifier (it appears in every
    # page's HTML by design), not a secret — unlike a Conversions API token,
    # which must never be committed or rendered. Keep the default so production
    # attribution cannot silently stop when an env var goes missing; override
    # with META_PIXEL_ID per environment.
    meta_pixel_id: str | None = Field(default="1097204086820069", alias="META_PIXEL_ID")
    meta_ad_account_id: str | None = Field(default=None, alias="META_AD_ACCOUNT_ID")
    gtag_id: str | None = Field(default=None, alias="GTAG_ID")

    # VAT as a fraction 0..1 (e.g. 0.15). 0 = not VAT-registered; out-of-range values are ignored (0).
    vat_rate: float = Field(default=0.0, alias="VAT_RATE")  # 0 = operator not VAT-registered

    # ZATCA phase-1 seller identity printed on every simplified tax invoice.
    # SELLER_VAT_NUMBER must be the 15-digit VAT registration number (starts
    # and ends with 3). While it is unset the invoice prints a visible
    # placeholder and /api/owner/billing/zatca/status flags it.
    # The legal operator is a freelance-document holder. SELLER_CR_NUMBER keeps
    # its env-var name and stores the freelance document number (not a CR).
    seller_name_ar: str = Field(default="النرجس", alias="SELLER_NAME_AR")
    seller_name_en: str = Field(default="Al-Narjs", alias="SELLER_NAME_EN")
    seller_vat_number: str | None = Field(default=None, alias="SELLER_VAT_NUMBER")
    seller_cr_number: str = Field(default="FL-272182297", alias="SELLER_CR_NUMBER")
    seller_address_ar: str = Field(
        default="",
        alias="SELLER_ADDRESS_AR",
    )
    # Collections: customer-facing reminders/overage invoices are drafts for
    # owner review unless this is explicitly enabled (owner alerts always go).
    billing_auto_send: bool = Field(default=False, alias="BILLING_AUTO_SEND")

    # Owner dashboard gate — must be set via env, never a built-in default
    owner_password: str = Field(alias="OWNER_PASSWORD")

    # Customer acquisition (Al-Narjis AI lead system)
    whatsapp_business_number: str = Field(default="0552978753", alias="WHATSAPP_BUSINESS_NUMBER")
    leads_excel_path: str | None = Field(default=None, alias="LEADS_EXCEL_PATH")
    sales_campaign_size: int = Field(default=200, alias="SALES_CAMPAIGN_SIZE")

    # Email (SMTP) — Gmail example
    smtp_host: str = Field(default="smtp.gmail.com", alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT")
    smtp_username: str = Field(default="", alias="SMTP_USERNAME")
    smtp_password: str = Field(default="", alias="SMTP_PASSWORD")
    smtp_from: str = Field(default="", alias="SMTP_FROM")
    mail_reply_to: str = Field(default="", alias="MAIL_REPLY_TO")
    brevo_api_key: str = Field(default="", alias="BREVO_API_KEY")

    # Revenue execution (maximum-revenue mode): daily operational target in SAR.
    revenue_target_sar: int = Field(default=10000, alias="REVENUE_TARGET")

    # --- RETIRED: WhatsApp / 360dialog ------------------------------------------
    # Telegram is the only messaging channel (docs/design-system.md). No code path
    # reads these any more: the WhatsApp router, sender and webhook were removed.
    # The env-var NAMES are kept in place on purpose so no deployed environment or
    # secret store breaks, and so the change stays reversible. Removing the fields
    # and the matching Render/dashboard variables is a separate, explicit step
    # (CLAUDE.md rule 6 — settings env-var names and render.yaml need owner sign-off).

    # WhatsApp Business Cloud API — retired, auto-send is gone.
    whatsapp_token: str | None = Field(default=None, alias="WHATSAPP_TOKEN")
    whatsapp_phone_number_id: str | None = Field(default=None, alias="WHATSAPP_PHONE_ID")

    # WhatsApp inbound webhook — retired; the app no longer verifies Meta signatures.
    whatsapp_app_secret: str | None = Field(default=None, alias="WHATSAPP_APP_SECRET")
    whatsapp_webhook_verify_token: str | None = Field(default=None, alias="WHATSAPP_WEBHOOK_VERIFY_TOKEN")

    # Anti-spam governance values — retired with the sender they governed.
    whatsapp_daily_auto_limit: int = Field(default=200, alias="WHATSAPP_DAILY_AUTO_LIMIT")
    whatsapp_lead_cooldown_hours: int = Field(default=12, alias="WHATSAPP_LEAD_COOLDOWN_HOURS")

    # 360dialog gateway — retired with the Cloud-API-compatible sender it fronted.
    dialog_api_key: str | None = Field(default=None, alias="DIALOG_API_KEY")
    dialog_base_url: str = Field(default="https://waba.360dialog.io", alias="DIALOG_BASE_URL")
    dialog_phone_id: str | None = Field(default=None, alias="DIALOG_PHONE_ID")

    # Public live voice (xAI Voice Agents). The API key never reaches the browser.
    # The server mints a short-lived client secret. XAI_VOICE_AGENT_ID is the
    # published agent from console.x.ai → Voice Agents. Both empty disables the call.
    xai_api_key: str = Field(default="", alias="XAI_API_KEY")
    xai_voice_agent_id: str = Field(default="", alias="XAI_VOICE_AGENT_ID")
    xai_voice_daily_call_limit: int = Field(default=100, alias="XAI_VOICE_DAILY_CALL_LIMIT")
    xai_voice_ip_daily_call_limit: int = Field(default=10, alias="XAI_VOICE_IP_DAILY_CALL_LIMIT")
    xai_voice_ip_burst_limit: int = Field(default=8, alias="XAI_VOICE_IP_BURST_LIMIT")

    # Telegram Bot API — parallel inbound/outbound channel (no approval queue).
    # Sending needs TELEGRAM_TOKEN; the webhook stays disabled until
    # TELEGRAM_WEBHOOK_SECRET is set (it is sent as the X-Telegram-Bot-Api-Secret-Token
    # header Telegram requires when calling setWebhook).
    telegram_token: str | None = Field(default=None, alias="TELEGRAM_TOKEN")
    telegram_webhook_secret: str | None = Field(default=None, alias="TELEGRAM_WEBHOOK_SECRET")
    telegram_owner_chat_id: str | None = Field(default=None, alias="TELEGRAM_OWNER_CHAT_ID")

    # Facebook Messenger (Meta Page). Inert until all three are set.
    meta_page_access_token: str | None = Field(default=None, alias="META_PAGE_ACCESS_TOKEN")
    meta_app_secret: str | None = Field(default=None, alias="META_APP_SECRET")
    messenger_verify_token: str | None = Field(default=None, alias="MESSENGER_VERIFY_TOKEN")
    meta_graph_version: str = Field(default="v21.0", alias="META_GRAPH_VERSION")

    # Smart-reply automation. Channel modes live in the DB (owner console);
    # this only seeds a channel the owner has never touched. Keep it "review".
    automation_default_mode: str = Field(default="review", alias="AUTOMATION_DEFAULT_MODE")
    automation_followup_hours: str = Field(default="24,72,168", alias="AUTOMATION_FOLLOWUP_HOURS")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
