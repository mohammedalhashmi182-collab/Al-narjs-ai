"""Free, public contact channels found on a lead's own website.

Owner rule (5 Dec 2026): the team may reach a lead through any free, legal channel.
For a lead with a website this module looks only at what the site publishes itself:

* a contact email shown on the home page or a contact page, or
* a plain contact form (name / email / message) that needs no CAPTCHA, login, file
  upload or consent box.

Nothing is guessed, no address is invented, robots.txt is respected and every
request goes through the SSRF-safe fetcher. One message per site, ever.
"""
from __future__ import annotations

import html as _html
import re
from html.parser import HTMLParser
from typing import Any, Optional
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

import httpx

from src.services import client_brand
from src.services.narjis_os import crawler, hunter

MAX_PAGES = 4
_CONTACT_HINT = re.compile(r"contact|reach|get-?in-?touch|enquir|inquir|support|تواصل|اتصل|راسلنا|contacto|kontakt|about", re.I)
_CAPTCHA = re.compile(r"recaptcha|hcaptcha|turnstile|captcha|g-recaptcha", re.I)
_BAD_FORM = re.compile(r"search|login|log-in|signin|sign-in|register|subscribe|newsletter|password|checkout|cart|comment", re.I)
_JUNK_DOMAINS = ("sentry.io", "wixpress.com", "example.com", "domain.com", "email.com", "yourdomain", "godaddy.com",
                 "sentry-next.wixpress.com", "schema.org", "w3.org")
_PREFERRED_LOCALS = ("info", "contact", "hello", "hi", "sales", "support", "office", "enquiries", "inquiries", "admin")
_MAILTO = re.compile(r"mailto:([^\"'?\s>]+)", re.I)
_HREF = re.compile(r"""href=["']([^"'#][^"']*)["']""", re.I)


class _Forms(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[dict] = []
        self._cur: Optional[dict] = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "form":
            self._cur = {"action": a.get("action", ""), "method": (a.get("method") or "get").lower(),
                         "enctype": a.get("enctype", ""), "id": a.get("id", "") + " " + a.get("class", ""), "fields": []}
        elif self._cur is not None and tag in ("input", "textarea", "select", "button"):
            self._cur["fields"].append({"tag": tag, "name": a.get("name", ""), "type": (a.get("type") or "text").lower(),
                                        "value": a.get("value", ""), "required": "required" in a or a.get("aria-required") == "true",
                                        "placeholder": a.get("placeholder", "")})

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._cur is not None:
            self.forms.append(self._cur)
            self._cur = None


def parse_forms(page_html: str) -> list[dict]:
    p = _Forms()
    try:
        p.feed(page_html)
        p.close()
    except Exception:  # noqa: BLE001 - broken markup: no forms
        return []
    return p.forms


def _text_of(page_html: str) -> str:
    """Readable page text. trafilatura when installed; the tag-stripped HTML otherwise."""
    try:
        import trafilatura  # type: ignore

        out = trafilatura.extract(page_html, include_links=False, include_comments=False, favor_recall=True)
        if out:
            return out
    except Exception:  # noqa: BLE001
        pass
    return re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page_html, flags=re.S | re.I)


def _site_host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def rank_emails(candidates: list[str], site_host: str) -> list[str]:
    """Best first: the site's own domain, then generic business mailboxes."""
    clean = [e for e in candidates if not any(j in e.split("@", 1)[-1] for j in _JUNK_DOMAINS)]

    def key(e: str) -> tuple:
        local, _, dom = e.partition("@")
        own = dom == site_host or dom.endswith("." + site_host) or site_host.endswith("." + dom)
        return (not own, local not in _PREFERRED_LOCALS, candidates.index(e))

    return sorted(clean, key=key)


def emails_on_page(page_html: str) -> list[str]:
    found = [unquote(m.group(1)).strip().lower() for m in _MAILTO.finditer(page_html)]
    found = [e for e in found if "@" in e]
    found += hunter.all_emails(page_html)
    found += hunter.all_emails(_text_of(page_html))
    ok = []
    for e in found:
        if e not in ok and hunter.all_emails(e):
            ok.append(e)
    return ok


def _usable_form(form: dict, page_html: str) -> bool:
    """A form we may fill honestly: POST, has a message box, nothing we can't answer."""
    if form["method"] != "post" or _BAD_FORM.search(form["id"] + " " + form["action"]):
        return False
    fields = form["fields"]
    if not any(f["tag"] == "textarea" for f in fields):
        return False
    for f in fields:
        t, name = f["type"], f["name"].lower()
        if t in ("file", "password") or _BAD_FORM.search(name):
            return False
        if f["required"] and (t in ("checkbox", "radio") or f["tag"] == "select"):
            return False
        if f["required"] and f["tag"] == "input" and t not in ("hidden", "submit", "email", "text"):
            if t != "tel":
                return False
        if f["required"] and t == "text" and not _fill_kind(f):
            return False
        if f["required"] and t == "tel":
            return False
    return True


def _fill_kind(f: dict) -> str:
    probe = (f["name"] + " " + f["placeholder"]).lower()
    if f["type"] == "email" or re.search(r"e-?mail|البريد", probe):
        return "email"
    if f["tag"] == "textarea":
        return "message"
    if re.search(r"subject|topic|الموضوع|asunto", probe):
        return "subject"
    if re.search(r"name|nombre|الاسم|company|الشركة", probe):
        return "name"
    return ""


def build_payload(form: dict, *, name: str, email: str, subject: str, message: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for f in form["fields"]:
        if not f["name"] or f["type"] in ("checkbox", "radio", "file", "image", "reset"):
            continue
        if f["type"] in ("hidden", "submit") or f["tag"] == "button":
            if f["type"] != "submit" or f["value"]:
                data[f["name"]] = f["value"]
            continue
        kind = _fill_kind(f)
        data[f["name"]] = {"email": email, "message": message, "subject": subject, "name": name}.get(kind, "")
    return data


async def discover(site: str, *, client: Optional[httpx.AsyncClient] = None) -> dict[str, Any]:
    """{"email", "contact_url", "form", "pages"}: the public contact channels of ``site``.

    ``email`` and ``form`` are empty strings/None when the site publishes nothing usable.
    """
    out: dict[str, Any] = {"email": "", "contact_url": "", "form": None, "pages": 0}
    try:
        start = client_brand.normalize_url(site)
    except client_brand.BrandFetchError:
        return out
    own = client is None
    client = client or httpx.AsyncClient(timeout=client_brand.TIMEOUT, follow_redirects=False,
                                         headers={"User-Agent": crawler.UA, "Accept-Language": "ar,en;q=0.8"})
    host = _site_host(start)
    emails: list[str] = []
    try:
        rp = await crawler._robots(client, start)
        queue, seen = [start], set()
        while queue and out["pages"] < MAX_PAGES:
            target = queue.pop(0)
            key = urldefrag(target)[0].rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            if rp is not None and not (rp.can_fetch("AlNarjisBot", target) and rp.can_fetch("*", target)):
                continue
            try:
                final, body, ctype = await client_brand._get(client, target, client_brand.MAX_HTML)
            except client_brand.BrandFetchError:
                continue
            if "html" not in (ctype or "").lower() or _site_host(final) != host:
                continue
            page = body.decode("utf-8", "replace")
            out["pages"] += 1
            emails += [e for e in emails_on_page(page) if e not in emails]
            contactish = bool(_CONTACT_HINT.search(urlsplit(final).path)) and urlsplit(final).path not in ("", "/")
            if contactish and not out["contact_url"]:
                out["contact_url"] = final
            if out["form"] is None and not _CAPTCHA.search(page):
                for form in parse_forms(page):
                    if _usable_form(form, page):
                        out["form"] = {"action": urljoin(final, form["action"] or final), "fields": form["fields"],
                                       "method": "post", "page": final}
                        break
            if not contactish:
                for href in _HREF.findall(page):
                    nxt = urldefrag(urljoin(final, _html.unescape(href)))[0]
                    parts = urlsplit(nxt)
                    if (parts.scheme in ("http", "https") and _site_host(nxt) == host and _CONTACT_HINT.search(parts.path)
                            and not re.search(r"\.(pdf|jpg|png|zip)$", parts.path, re.I) and nxt not in queue):
                        queue.append(nxt)
            if out["pages"] == 1 and not any("contact" in q.lower() for q in queue):
                queue.append(urljoin(start, "/contact"))
        ranked = rank_emails(emails, host)
        out["email"] = ranked[0] if ranked else ""
    finally:
        if own:
            await client.aclose()
    return out


def sender_identity() -> tuple[str, str]:
    from src.config.settings import settings

    return "Al Narjis AI", (settings.smtp_from or settings.smtp_username or "AlNarjisai@gmail.com")


async def submit_form(form: dict, msg: dict, *, client: Optional[httpx.AsyncClient] = None) -> dict[str, Any]:
    """POST one honest message to a public contact form. Returns {"ok", "status"}."""
    name, email = sender_identity()
    if not email:
        return {"ok": False, "status": "no_reply_address"}
    data = build_payload(form, name=name, email=email, subject=msg["subject"], message=msg["body"])
    own = client is None
    client = client or httpx.AsyncClient(timeout=client_brand.TIMEOUT, follow_redirects=False,
                                         headers={"User-Agent": crawler.UA})
    try:
        parts = urlsplit(form["action"])
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return {"ok": False, "status": "bad_action"}
        try:
            await client_brand._assert_public(parts.hostname)
        except client_brand.BrandFetchError as exc:
            return {"ok": False, "status": str(exc)}
        resp = await client.post(form["action"], data=data, headers={"Referer": form.get("page") or form["action"]})
        return {"ok": resp.status_code < 400, "status": resp.status_code}
    except httpx.HTTPError as exc:
        return {"ok": False, "status": type(exc).__name__}
    finally:
        if own:
            await client.aclose()
