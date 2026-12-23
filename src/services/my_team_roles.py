"""Operational My Team handlers. Customer registries and careers are outside this module."""
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select

from src.core.pii_mask import mask
from src.models import ClientProject, Payment
from src.models.engagement import CustomerEngagement
from src.services import payments, zatca


def done(lesson, artifact, next_role=None):
    return "completed", lesson, artifact, next_role


def hold(lesson, **data):
    return "blocked", lesson, {"escalation_to": "owner", **data}, None


async def confirmed_scope(session, work, lead_id=None):
    source = work.get("source", {})
    if source.get("engagement_ref"):
        scope = await session.get(CustomerEngagement, UUID(source["engagement_ref"]))
        if lead_id and scope and scope.lead_id != lead_id:
            return None
    elif lead_id:
        rows = (await session.scalars(select(CustomerEngagement).where(
            CustomerEngagement.lead_id == lead_id, CustomerEngagement.stage == "ready").limit(2))).all()
        scope = rows[0] if len(rows) == 1 else None
    else:
        return None
    return scope if scope and scope.stage == "ready" else None


async def commercial(session, work):
    role = work["role"]
    reference = work.get("payment_ref", "")
    if not reference.startswith("payment:"):
        if role == "BILL-IC3":
            return "waiting", "بانتظار اختيار الباقة وسداد العميل عبر ميسر.", {
                "gateway":"moyasar", "catalog":"/ar/pricing", "awaiting":"verified_payment"}, None
        return hold("مرجع الدفع الموثق مطلوب قبل التسوية أو التنفيذ.")
    payment = await session.get(Payment, UUID(reference[8:]))
    if (role == "BILL-IC3" and payment and work.get("origin") == "hosted_invoice"
            and payment.gateway == "moyasar" and payment.gateway_payment_id and payment.status != "paid"):
        if payment.status not in ("pending", "initiated", "created"):
            return hold("تحتاج حالة مطالبة الدفع إلى مراجعة.", payment_status=payment.status)
        return "waiting", "رابط ميسر صادر، والتحصيل بانتظار العميل.", {
            "payment_ref":reference, "checkout_url": f"https://checkout.moyasar.com/invoices/{payment.gateway_payment_id}",
            "awaiting":"verified_payment"}, None
    project_id = work.get("project_ref")
    if (not payment or payments.payment_provider(payment) != "moyasar" or payment.status != "paid"
            or payment.currency != "SAR" or not payment.project_id or str(payment.project_id) != project_id):
        return hold("تعذّرت مطابقة سداد ميسر بالمشروع.", awaiting="payment_match")
    invoice = await zatca.invoice_for(session, payment.id)
    project = await session.get(ClientProject, payment.project_id)
    if (not invoice or invoice.total != payments.payment_total(payment) or not project
            or project.status != "active" or payments.is_moyasar_live_test(payment)):
        return hold("تحتاج الفاتورة أو حالة الاشتراك إلى مطابقة.", awaiting="invoice_and_subscription")
    artifact = {"payment_ref": reference, "invoice_number": invoice.invoice_number,
                "project_ref": project_id, "total_halalas": invoice.total, "currency": payment.currency}
    if role == "BILL-IC3":
        return done("طابقت السداد بالفاتورة والاشتراك النشط.", artifact, "FIN-IC4")
    if role == "FIN-IC4":
        return done("تمت مطابقة القيد الداخلي والفاتورة. تُراجع تسوية الحساب البنكي من كشفها.", artifact)
    scope = await confirmed_scope(session, work, payment.lead_id)
    if not scope:
        return hold("السداد موثّق. نحتاج نطاق عميل معتمداً ومربوطاً بهذه الدفعة لتجهيز التسليم.", **artifact)
    goal = mask(str(scope.brief.get("idea") or ""))[0]
    audience = mask(str(scope.brief.get("audience") or ""))[0]
    if not goal or not audience:
        return hold("النطاق المسجّل ينقصه الهدف أو الجمهور.", **artifact)
    artifact.update(kind="delivery_draft", scope_ref=str(scope.id),
                    system_prompt=f"اخدم {audience} ضمن الهدف المعتمد «{goal}». استند إلى معرفة المشروع المأذونة. أحل السؤال غير الموثق إلى الدعم.",
                    integration_steps=["تحديد نظام العميل ونقطة الربط المفوّضة", "اختبار حدث بعينة في بيئة العميل التجريبية", "مطابقة الحدث بالنتيجة قبل التفعيل"],
                    acceptance=["إجابة بمصدر من المشروع", "إحالة سؤال لا يغطيه المصدر"], deployed=False)
    return done("جهّزت تعليمات الوكيل وخطوات الربط واختبارات قبول التسليم.", artifact, "IC6")


async def support(session, work):
    from src.services.rag import embeddings, generate, site_kb, store
    question = work["brief"]
    project_ref = work.get("project_ref")
    if work["role"] == "TS-IC4":
        project = await session.get(ClientProject, UUID(project_ref)) if project_ref else None
        return hold("التشخيص يحتاج دليلًا من رحلة العميل المتأثرة.", symptom=question,
                    project_status=project.status if project else None,
                    next_check="استعد العارض في بيئة المشروع وافحص نتيجة العملية قبل إغلاق التذكرة.")
    if any(word in question.casefold() for word in ("شكوى", "غير راض", "مو راضي", "مستاء", "زعلان", "استياء", "complaint", "unhappy", "dissatisfied")):
        return hold("رُصد عدم رضا. يحتاج المالك إلى متابعة العميل.", reason="dissatisfaction")
    if not project_ref and work.get("source", {}).get("knowledge_scope") != "company_public":
        return hold("مصدر المعرفة المفوّض للعميل غير مرتبط بهذه المهمة.", reason="missing_knowledge_scope")
    embedder = embeddings.HashEmbedder()
    if project_ref:
        from src.models.agent_tools import KnowledgeDoc
        from src.services.rag.arabic import terms
        # Use the current authorized documents. Do not rebuild the customer's vector index
        # with a different embedder or answer from chunks left over after an edit.
        project_id = UUID(project_ref)
        query_terms = terms(question)
        hits = []
        documents = await session.scalars(select(KnowledgeDoc).where(KnowledgeDoc.project_id == project_id))
        for doc in documents:
            for chunk in store.chunk_text(doc.content):
                score = store.coverage(query_terms, f"{doc.title} {chunk}")
                if score >= 0.5:
                    hits.append({"title":doc.title,"text":chunk,"coverage":score,"score":score,
                                 "doc_ref":str(doc.id)})
        hits.sort(key=lambda hit:hit["score"],reverse=True)
        hits = hits[:3]
    else:
        hits = await site_kb.retrieve(question, embedder=embedder)
    answer = await generate.answer(question, hits, allow_llm=False)
    if not answer.text or not hits or hits[0].get("coverage", 0) < 0.5:
        return hold("قاعدة المعرفة لا تغطي السؤال بما يكفي لإعداد رد.", reason="insufficient_evidence")
    hit = hits[0]
    return done("أُعدّ رد من المصدر المعتمد.", {"kind":"support_reply", "owner_ready":True, "draft": answer.text, "citation": hit["title"],
                "source_ref": hit.get("doc_ref",hit["title"]), "source_digest": sha256(hit["text"].encode()).hexdigest(), "sent": False})


async def handle(session, work):
    role = work["role"]
    brief = work["brief"]
    prior = work.get("prior_artifact") or {}
    source = work.get("source", {})
    if role == "M4" and source.get("output") in ("demo", "agent"):
        return done("استلمت طلب العرض الأولي ووجّهته للتجهيز.", {"output":source["output"]}, "DEPLOY-IC4")
    if role == "DEPLOY-IC4" and source.get("output") in ("demo", "agent"):
        from src.services.my_team_offers import offer
        return done("جهّزت تجربة العرض الأولي.", offer(brief, source), "IC6")
    if role == "IC2" and source.get("output") == "marketing":
        from src.services.my_team_offers import outreach
        return done("كتبت مادة اليوم للمراجعة.", outreach(source), "IC6")
    if role == "IC6" and prior.get("kind") in ("presales", "owner_outreach"):
        if prior["kind"] == "presales":
            if prior.get("brief") != brief or len(prior.get("fields", [])) != 2 or not prior.get("client"):
                return hold("العرض لا يطابق موجز العميل.")
        elif not prior.get("message") or prior.get("sender") != "owner":
            return hold("مسودة التسويق ينقصها نص أو مرسل.")
        return done("العرض جاهز لإرسال المالك.", {**prior, "owner_ready":True})
    if role in ("BILL-IC3", "FIN-IC4", "DEPLOY-IC4"):
        return await commercial(session, work)
    if role in ("TS-IC4", "SUCCESS-IC3"):
        if prior.get("kind") == "reviewed_delivery":
            return done("جهّزت متابعة ما بعد التسليم.", {"scope_ref": prior["scope_ref"],
                        "follow_up": "هل حققت العينة معيار القبول؟ اذكر خطوة واحدة تحتاج تعديلاً.", "sent": False})
        return await support(session, work)
    if role == "M4":
        if any(x in brief.lower() for x in ("دعم", "شكوى", "support", "complaint", "غير راض")):
            receiver = "SUCCESS-IC3"
        elif any(x in brief.lower() for x in ("انقطاع", "عطل", "outage")):
            receiver = "TS-IC4"
        elif any(x in brief.lower() for x in ("تقرير أسبوع", "تقرير النمو", "نسبة الإغلاق", "weekly report")):
            receiver = "GROWTH-IC5"
        elif any(x in brief.lower() for x in ("تسوية مالية", "مطابقة مالية", "reconciliation")):
            receiver = "FIN-IC4"
        elif any(x in brief.lower() for x in ("إصدار فاتورة", "رابط دفع", "فاتورة ميسر", "payment link")):
            receiver = "BILL-IC3"
        else:
            receiver = "IC2"
        return done("حددت مسؤول الخطوة التالية.", {"request": brief, "assigned_to": receiver}, receiver)
    if role == "IC2":
        return done("أعددت موجز التأهيل من الطلب الوارد.", {"need": brief, "discovery_question":
                    f"بخصوص «{brief[:180]}»، ما النتيجة التي ستعتمدونها لقبول أول تجربة؟"}, "IC4")
    if role == "IC4":
        scope = await confirmed_scope(session, work)
        proposal = {"kind": "scope_draft", "scope": brief, "confirmed_engagement": str(scope.id) if scope else None,
                    "catalog": "/ar/pricing", "quote_sar": None, "delivery_date": None,
                    "acceptance": "مراجعة عينة تحقق النتيجة المذكورة في النطاق وتسجيل الملاحظات."}
        return done("جهّزت مسودة العرض وربطتها بمرجع الباقات.", proposal, "IC6")
    if role == "IC6":
        if prior.get("kind") == "delivery_draft" and prior.get("scope_ref") and prior.get("acceptance") and prior.get("system_prompt"):
            return done("راجعت وجود النطاق وتعليمات التنفيذ واختبار القبول.", {"kind":"reviewed_delivery",
                        "scope_ref":prior["scope_ref"], "released":False, "owner_ready":True, "draft":prior["system_prompt"], "acceptance":prior["acceptance"]}, "SUCCESS-IC3")
        if (prior.get("kind") != "scope_draft" or prior.get("scope") != brief or not prior.get("acceptance")
                or prior.get("catalog") != "/ar/pricing" or prior.get("quote_sar") is not None
                or prior.get("delivery_date") is not None):
            return hold("تعذّرت مراجعة النطاق أو مصدر الشروط التجارية.")
        return done("تطابق النطاق مع الطلب ومصدر الباقات، وله معيار قبول.", {**prior, "reviewed":True, "owner_ready":True, "draft": f"النطاق المقترح: {brief}\nمعيار القبول: {prior['acceptance']}"}, "PM-IC4")
    if role == "PM-IC4":
        if not prior.get("reviewed"):
            return hold("ينقص الملف نطاق راجعه مسؤول الجودة.")
        return done("أعددت ملف المشروع ومعيار قبوله وأحلته للفوترة.", {"scope":prior["scope"], "acceptance":prior["acceptance"],
                    "scope_ref":prior.get("confirmed_engagement"), "payment_gateway":"moyasar"}, "BILL-IC3")
    raise ValueError("Unknown role")


# Elite internal team map (owner request, 23 Dec 2026): the 11 internal roles cover
# AI researchers, senior developers, IT & infrastructure engineers, top closers,
# opportunity hunters and innovators. Details live on each role card
# (elite_track_*, skills_ar, deliverables_ar, quality_standards_ar).
def elite_team() -> list[dict]:
    from src.services.owner_team_center import role_cards

    return [{"id": c.get("id") or c.get("role"), "ar": c.get("ar"), "en": c.get("en"),
             "elite_track_ar": c.get("elite_track_ar"), "elite_track_en": c.get("elite_track_en"),
             "skills_ar": list(c.get("skills_ar") or []), "deliverables_ar": list(c.get("deliverables_ar") or []),
             "quality_standards_ar": list(c.get("quality_standards_ar") or []),
             **{k: c.get(k) for k in ("purpose_ar", "specialization_ar", "kpis_ar", "requests_ar", "trigger_ar", "qa_ar",
                                      "autonomy_ar", "execution_mode_ar")}}
            for c in role_cards()]
