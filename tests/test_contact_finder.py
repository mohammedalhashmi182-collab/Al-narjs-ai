"""Published-contact discovery: only verified own sites, only published business emails."""
import pytest

from src.services.narjis_os import contact_finder as cf


def test_distinctive_tokens_drop_legal_words_and_cut_tail():
    assert cf.distinctive_tokens("شركة خطوة جمل للتجارة") == ["خطوه", "جمل"]
    assert cf.distinctive_tokens("مؤسسة مسار البن لتقديم ال") == ["مسار"]
    assert cf.distinctive_tokens("شركة الرجاء المحدودة") == ["الرجاء"]


def test_candidates_skip_directories_and_social():
    results = [
        {"url": "https://www.instagram.com/camelstep/", "title": "خطوة جمل"},
        {"url": "https://manhom.com/شركات/خطوة", "title": "خطوة جمل"},
        {"url": "https://camelstep.com/products/x", "title": "خطوة جمل: الصفحة الرئيسية"},
        {"url": "https://sa.linkedin.com/company/camel-step", "title": "خطوة جمل"},
    ]
    assert cf.own_site_candidates(results, ["خطوه", "جمل"]) == ["https://camelstep.com"]


def test_personal_mailboxes_are_not_business_contacts():
    assert cf.business_email_ok("info@camelstep.com")
    assert not cf.business_email_ok("camelstep@gmail.com")
    assert not cf.business_email_ok("x@hotmail.com")
    assert not cf.business_email_ok("not-an-email")


def test_name_and_phone_verification():
    assert cf.name_on_page(["خطوه", "جمل"], "<h1>خطوة جمل</h1>")
    assert not cf.name_on_page(["خطوه", "جمل"], "<h1>متجر آخر</h1>")
    assert cf.phone_on_page("+966557932978", "اتصل بنا: 055 793 2978")
    assert not cf.phone_on_page("+966557932978", "055 000 0000")


async def test_find_for_uses_only_a_verified_site():
    pages = {"https://camelstep.com": "<html>خطوة جمل للقهوة المختصة - الرياض</html>",
             "https://other.sa": "<html>شركة مختلفة تماما</html>"}

    async def fake_search(client, q, limit=6):
        return []

    async def fake_discover(site):
        return {"email": "Info@CamelStep.com", "form": None}

    async def fake_page(client, url):
        return pages.get(url, "")

    orig = cf._page_text
    cf._page_text = fake_page
    try:
        res = await cf.find_for("شركة خطوة جمل للتجارة", "", client=None, site_client=None, discover=fake_discover,
                                results=[{"url": "https://other.sa/", "title": "x"},
                                         {"url": "https://camelstep.com/", "title": "خطوة جمل"}])
        assert res["email"] == "info@camelstep.com" and res["verified_by"] == "name"
        res = await cf.find_for("شركة خطوة جمل للتجارة", "", client=None, site_client=None, discover=fake_discover,
                                results=[{"url": "https://other.sa/", "title": "x"}])
        assert res["email"] == "" and res["site"] == ""

        async def gmail_discover(site):
            return {"email": "camel@gmail.com", "form": None}

        res = await cf.find_for("شركة خطوة جمل للتجارة", "", client=None, site_client=None, discover=gmail_discover,
                                results=[{"url": "https://camelstep.com/", "title": "خطوة جمل"}])
        assert res["email"] == "" and res["site"] == "https://camelstep.com"
    finally:
        cf._page_text = orig


def test_crm_email_carries_prices_site_whatsapp_and_opt_out():
    from src.services import crm_autopilot as crm

    body = crm.compose_email("السلام عليكم ورحمة الله، الإخوة الكرام.\nمعكم فريق النرجس.\n"
                             "هل يناسبكم أن نرسل لكم نموذجًا يوضح طريقة العمل؟\n— فريق النرجس للذكاء الاصطناعي، الرياض")
    for needle in ("399", "790", "1,490", "https://alnarjisai.com", "0540799266", crm.OPT_OUT_AR):
        assert needle in body
    assert "نموذجًا" not in body
    assert "مجان" not in body and "خصم" not in body


def test_junk_addresses_are_rejected():
    assert not cf.business_email_ok("intl-segmenter@11.7.10")


def test_same_brand_abroad_is_not_accepted_on_name_alone():
    assert not cf.saudi_signal("https://www.pralinegroup.com/", "PRALINE GROUP · BANGKOK · EST . 2012")
    assert cf.saudi_signal("https://itqanfood.sa/", "")
    assert cf.saudi_signal("https://example.com/", "فروعنا في الرياض وجدة")
