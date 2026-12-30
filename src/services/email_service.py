 1 file changed, 9 insertions(+)
from __future__ import annotations

import asyncio
import base64
import time
import json
import os
import smtplib
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr
from typing import Optional

import httpx

from src.config.settings import settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

_BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"


def _gmail_api_ready() -> bool:
    return all(os.environ.get(k) for k in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_REFRESH_TOKEN"))


def is_configured() -> bool:
    return bool(settings.smtp_username and (settings.smtp_password or settings.brevo_api_key)) or _gmail_api_ready()


def _uses_gmail_api() -> bool:
    """Free HTTPS path through the Al Narjis Gmail account (no SMTP, no app password): used when SMTP is not set."""
    return _gmail_api_ready() and not (settings.smtp_username and (settings.smtp_password or settings.brevo_api_key))


def _send_gmail_api_sync(msg: EmailMessage) -> None:
    tok = httpx.post("https://oauth2.googleapis.com/token", timeout=30, data={
        "client_id": os.environ["GOOGLE_OAUTH_CLIENT_ID"], "client_secret": os.environ["GOOGLE_OAUTH_CLIENT_SECRET"],
        "refresh_token": os.environ["GOOGLE_OAUTH_REFRESH_TOKEN"], "grant_type": "refresh_token"})
    tok.raise_for_status()
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    r = httpx.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", timeout=30,
                   headers={"Authorization": "Bearer " + tok.json()["access_token"]}, json={"raw": raw})
    r.raise_for_status()


def _uses_http() -> bool:
    return bool(settings.brevo_api_key)


def _build_message(
    to: str,
    subject: str,
    body: str,
    html: Optional[str] = None,
    attachments: Optional[list[tuple[str, bytes, str]]] = None,
) -> EmailMessage:
    msg = EmailMessage()
    from_name = "النرجس للذكاء الاصطناعي | Al Narjis AI"
    from_addr = settings.smtp_from or settings.smtp_username or os.environ.get("GOOGLE_OAUTH_SENDER", "") or "AlNarjisai@gmail.com"
    msg["From"] = formataddr((from_name, from_addr))
    msg["To"] = to
    msg["Subject"] = subject
    if settings.mail_reply_to:
        msg["Reply-To"] = settings.mail_reply_to
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    for name, payload, mime in attachments or []:
        maintype, _, subtype = (mime or "application/octet-stream").partition("/")
        msg.add_attachment(payload, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=name)
    return msg


def _send_http_sync(
    to: str,
    subject: str,
    body: str,
    html: Optional[str],
    attachments: Optional[list[tuple[str, bytes, str]]] = None,
) -> None:
    from_name = "النرجس للذكاء الاصطناعي | Al Narjis AI"
    payload = {
        "sender": {"email": settings.smtp_from or settings.smtp_username, "name": from_name},
        "to": [{"email": to}],
        "subject": subject,
        "textContent": body,
    }
    if html:
        payload["htmlContent"] = html
    if settings.mail_reply_to:
        payload["replyTo"] = {"email": settings.mail_reply_to}
    if attachments:
        payload["attachment"] = [
            {"name": name, "content": base64.b64encode(data).decode("ascii")}
            for name, data, _mime in attachments
        ]
    req = urllib.request.Request(
        _BREVO_SEND_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "api-key": settings.brevo_api_key,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status != 201:
            raise RuntimeError(f"Brevo HTTP {resp.status}")


def _send_sync(
    msg: EmailMessage,
    to: str,
    subject: str,
    body: str,
    html: Optional[str],
    attachments: Optional[list[tuple[str, bytes, str]]] = None,
) -> None:
    if _uses_gmail_api():
        _send_gmail_api_sync(msg)
        return
    if _uses_http():
        _send_http_sync(to, subject, body, html, attachments)
        return
    host = settings.smtp_host or "smtp.gmail.com"
    port = settings.smtp_port or 587
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30) as server:
            server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(msg)


async def send_email(
    to: str,
    subject: str,
    body: str,
    html: Optional[str] = None,
    attachments: Optional[list[tuple[str, bytes, str]]] = None,
) -> bool:
    if not is_configured():
        logger.warning("SMTP not configured — email not sent")
        return False
    if rate_limited():
        logger.info("email paused: provider rate limit backoff still active")
        return False

    try:
        msg = _build_message(to, subject, body, html, attachments)
        await asyncio.to_thread(_send_sync, msg, to, subject, body, html, attachments)
        logger.info("Email sent")
        return True
    except Exception as e:
        status = _status_of(e)
        if status in (429, 421, 450, 451, 452):
            rate_limit_hit(status)
            logger.warning("email provider rate-limited (status=%s): pausing outgoing email for a while", status)
        else:
            detail = ""
            if isinstance(e, smtplib.SMTPResponseException):
                detail = f" smtp_code={e.smtp_code} {bytes(e.smtp_error or b'')[:160]!r}"
            elif status:
                detail = f" status={status}"
            if isinstance(e, urllib.error.HTTPError):
                try:
                    body = e.read().decode("utf-8", "replace")[:300]
                    key = settings.brevo_api_key or ""
                    if key:
                        body = body.replace(key, "[k]")
                    detail += f" body={body}"
                except Exception:  # noqa: BLE001
                    pass
            logger.error("Email failed: %s%s", type(e).__name__, detail)
        return False


def _status_of(exc: BaseException) -> int | None:
    status = getattr(exc, "code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(exc, smtplib.SMTPResponseException):
        status = exc.smtp_code
    return status if isinstance(status, int) else None


# Provider-side rate limits (429 / SMTP 4xx "try later"): stop trying for a while so the provider is not
# hammered. Backoff grows 15 -> 30 -> 60 minutes; it lives in memory only (a restart clears it).
_RATE_BACKOFF_MIN = (15, 30, 60)
_rate_state = {"until": 0.0, "hits": 0}


def rate_limit_hit(status: int | None = None) -> None:
    idx = min(_rate_state["hits"], len(_RATE_BACKOFF_MIN) - 1)
    _rate_state["hits"] += 1
    _rate_state["until"] = time.time() + _RATE_BACKOFF_MIN[idx] * 60


def rate_limited() -> bool:
    return time.time() < _rate_state["until"]


_PRICING_LINK = "https://alnarjisai.com/pricing"


def _pricing_html() -> str:
    return f"""
    <div style="margin:20px 0;text-align:center;">
      <a href="{_PRICING_LINK}" style="display:inline-block;background:#e6c665;color:#0a0b0e;text-decoration:none;padding:10px 26px;border-radius:8px;font-weight:bold;">اطلع على الباقات</a>
    </div>
    """


def _welcome_html(name: str) -> str:
    return f"""
    <div dir="rtl" style="font-family:Tahoma,Arial,sans-serif;max-width:560px;margin:auto;border:1px solid #e3dcc8;border-radius:14px;overflow:hidden;">
      <div style="background:#0b3d2e;color:#e6c665;text-align:center;padding:22px;">
        <div style="font-size:20px;font-weight:bold;color:#fff;">النرجس للذكاء الاصطناعي</div>
        <div style="font-size:12px;letter-spacing:2px;color:#e6c665;">AL-NARJIS AI · RIYADH</div>
      </div>
      <div style="padding:26px;color:#3f3526;font-size:15px;line-height:1.9;">
        <p>أهلاً <b>{name}</b>،</p>
        <p>استلمنا طلبك. الباقات والأسعار منشورة على الموقع، ويبدأ التجهيز بعد تأكيد الدفع:</p>
        <ul>
          <li>خطوة 1: افتح <b>alnarjisai.com</b> واختر الباقة المناسبة.</li>
          <li>خطوة 2: راجع الأسعار في <a href="{_PRICING_LINK}">صفحة الباقات</a>.</li>
          <li>خطوة 3: نبدأ تجهيز فريقك بعد تأكيد الدفع.</li>
        </ul>
        {_pricing_html()}
        <p style="color:#0b3d2e;font-weight:bold;">— فريق النرجس</p>
      </div>
    </div>
    """


async def send_welcome(to: str, name: str) -> bool:
    return await send_email(
        to=to,
        subject="أهلاً بك في النرجس للذكاء الاصطناعي",
        body=f"""أهلاً {name}،

شكراً لاختيارك النرجس للذكاء الاصطناعي. الدعم عبر البريد AlNarjisai@gmail.com، وتسليم العمل يتم بالبريد.

— فريق النرجس
Al Narjis AI · Riyadh""",
        html=_welcome_html(name),
    )


_FOLLOWUP_COPY = {
    1: {
        "subject": "وصلنا طلبك ولم نكمل اختيارك بعد",
        "title": "وصلنا طلبك ولم نكمل اختيارك بعد",
        "cta": "اطلع على الباقات",
    },
    2: {
        "subject": "فريق النرجس بانتظارك 👋",
        "title": "الباقات ما زالت متاحة على الموقع",
        "cta": "راجع الباقات",
    },
    3: {
        "subject": "تذكير أخير من النرجس",
        "title": "إذا ناسبك الوقت، الباقات جاهزة على الموقع",
        "cta": "افتح صفحة الأسعار",
    },
}


def _followup_html(step: int, name: str) -> str:
    copy = _FOLLOWUP_COPY.get(step, _FOLLOWUP_COPY[1])
    cta = copy["cta"]
    link = _PRICING_LINK
    return f"""
    <div dir="rtl" style="font-family:Tahoma,Arial,sans-serif;max-width:560px;margin:auto;border:1px solid #e3dcc8;border-radius:14px;overflow:hidden;">
      <div style="background:#0b3d2e;color:#e6c665;text-align:center;padding:22px;">
        <div style="font-size:20px;font-weight:bold;color:#fff;">النرجس للذكاء الاصطناعي</div>
        <div style="font-size:12px;letter-spacing:2px;color:#e6c665;">AL-NARJIS AI · RIYADH</div>
      </div>
      <div style="padding:26px;color:#3f3526;font-size:15px;line-height:1.9;">
        <p>أهلاً <b>{name}</b>،</p>
        <p>{copy['title']}.</p>
        <p>الباقات والأسعار منشورة على الموقع، ويبدأ تجهيز الفريق بعد تأكيد الدفع.</p>
        {_pricing_html()}
        <div style="text-align:center;margin:26px 0;">
          <a href="{link}" style="background:#c8a45e;color:#0a0b0e;text-decoration:none;padding:14px 34px;border-radius:10px;font-weight:bold;font-size:16px;">{cta}</a>
        </div>
        <p style="color:#0b3d2e;font-weight:bold;">— فريق النرجس</p>
      </div>
    </div>
    """


def followup_text(step: int, name: str) -> tuple[str, str]:
    """Plain-text (subject, body) of a lead follow-up, for the owner's outbox."""
    copy = _FOLLOWUP_COPY.get(step, _FOLLOWUP_COPY[1])
    body = (
        f"أهلاً {name}،\n\n{copy['title']}.\n"
        "الباقات والأسعار منشورة على الموقع، ويبدأ تجهيز الفريق بعد تأكيد الدفع.\n"
        f"{copy['cta']}: {_PRICING_LINK}\n\n— فريق النرجس"
    )
    return copy["subject"], body


async def send_followup(step: int, to: str, name: str) -> bool:
    copy = _FOLLOWUP_COPY.get(step, _FOLLOWUP_COPY[1])
    return await send_email(
        to=to,
        subject=copy["subject"],
        body=f"""أهلاً {name}،

{copy['title']}.

الباقات والأسعار منشورة على الموقع، ويبدأ تجهيز الفريق بعد تأكيد الدفع.
اطلع عليها الآن: https://alnarjisai.com/pricing

— فريق النرجس
Al Narjis AI · Riyadh""",
        html=_followup_html(step, name),
    )


def _invoice_html(payment, base_halalas: int, vat_halalas: int, total_halalas: int, locale: str) -> str:
    from src.services import catalog

    _pkg = catalog.get_package(payment.package or "")
    package_name = f"{_pkg['name']} / {_pkg['name_en']}" if _pkg else (payment.package or "")

    def fmt(halalas: int) -> str:
        return f"{halalas / 100:,.2f} SAR"

    ar = locale == "ar"
    label_org = "النرجس" if ar else "Al-Narjs"
    cr = "وثيقة عمل حر رقم FL-272182297" if ar else "Freelance document No. FL-272182297"
    label_inv = "فاتورة / Invoice" if ar else "Invoice"
    label_pkg = "الباقة / Package" if ar else "Package"
    _pct = round(vat_halalas * 100 / base_halalas) if base_halalas else 0
    label_subtotal = ("المبلغ قبل الضريبة / Subtotal" if vat_halalas else "المبلغ / Subtotal") if ar else "Subtotal"
    label_vat = f"ضريبة القيمة المضافة {_pct}% / VAT {_pct}%" if ar else f"VAT {_pct}%"
    label_total = "الإجمالي / Total" if ar else "Total"
    label_num = "فاتورة رقم" if ar else "Invoice No."

    vat_row = (
        f'<tr><td style="padding:8px 12px;color:#6b7280;">{label_vat}</td>'
        f'<td align="right" style="padding:8px 12px;">{fmt(vat_halalas)}</td></tr>'
    ) if vat_halalas else ""

    return f"""
    <div dir="{ 'rtl' if ar else 'ltr' }" style="font-family:Tahoma,Arial,sans-serif;max-width:600px;margin:auto;border:1px solid #d8d0bd;border-radius:14px;overflow:hidden;">
      <div style="background:#0a0b0e;color:#e6c98a;text-align:center;padding:22px;">
        <div style="font-size:20px;font-weight:bold;color:#fff;">النرجس للذكاء الاصطناعي</div>
        <div style="font-size:11px;letter-spacing:2px;color:#c8a45e;">AL-NARJIS AI · RIYADH</div>
      </div>
      <div style="padding:26px;color:#2b2620;font-size:14px;line-height:1.8;">
        <div style="display:flex;justify-content:space-between;font-weight:bold;border-bottom:2px solid #0a0b0e;padding-bottom:10px;">
          <span>{label_inv}</span>
          <span style="color:#6b7280;">{label_num} {str(payment.id)[:8].upper()}</span>
        </div>
        <p><b>{label_org}</b><br/>
           {cr}<br/>Riyadh, Kingdom of Saudi Arabia</p>
        <table style="width:100%;border-collapse:collapse;margin-top:12px;">
          <tr style="background:#f4f1e8;">
            <th align="left" style="padding:8px 12px;">{label_pkg}</th>
            <th align="right" style="padding:8px 12px;">{label_subtotal}</th>
          </tr>
          <tr>
            <td style="padding:8px 12px;">{package_name}</td>
            <td align="right" style="padding:8px 12px;">{fmt(base_halalas)}</td>
          </tr>
          {vat_row}
          <tr style="border-top:2px solid #0a0b0e;">
            <td style="padding:10px 12px;font-weight:bold;">{label_total}</td>
            <td align="right" style="padding:10px 12px;font-weight:bold;color:#0b3d2e;">{fmt(total_halalas)}</td>
          </tr>
        </table>
        <p style="color:#6b7280;font-size:12px;margin-top:16px;">
          {'شكراً لثقتك بالنرجس للذكاء الاصطناعي.' if ar else 'Thank you for choosing Al Narjis AI.'}
          {' 🧾' if not ar else ''}
        </p>
      </div>
    </div>
    """


async def send_invoice(payment, base_halalas: int, total_halalas: int, locale: str = "ar", to: Optional[str] = None) -> bool:
    if not payment.customer_email and not to:
        return False
    vat = total_halalas - base_halalas
    subject = "فاتورتك من النرجس للذكاء الاصطناعي" if locale == "ar" else "Your invoice from Al Narjis AI"
    return await send_email(
        to=to or payment.customer_email,
        subject=subject,
        body=f"Al Narjis AI · Invoice {str(payment.id)[:8].upper()} · {total_halalas / 100:,.2f} SAR",
        html=_invoice_html(payment, base_halalas, vat, total_halalas, locale),
    )