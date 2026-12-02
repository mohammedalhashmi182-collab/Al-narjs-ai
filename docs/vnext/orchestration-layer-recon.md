# طبقة الربط (Orchestration layer): استكشاف المرحلة 0

التاريخ: 2 ديسمبر 2026 · نقطة الأساس: `main` عند `f08f744` (Owner outbox 6/7) · النوع: استكشاف فقط، بلا تغيير في الكود.

هذا المستند يجيب عن ثلاثة أسئلة قبل بناء أي شيء من «Master Orchestration Prompt»: ما الموجود فعلًا، وما يُعاد استخدامه، وأين الفجوات. الخلاصة أن نصف المطلوب تقريبًا موجود باسم آخر، وأن أي جدول جديد يجب أن يمر عبر القرارات المذكورة في القسم 6.

## 1. الخلاصة

- **طابور الموافقة موجود ويعمل:** `ReplyDraft` مع `/api/owner/automation/drafts/{id}/approve|edit|reject`، ونقطة دخول واحدة `outbox.queue_message` لا ترسل شيئًا. وضع «auto» أُزيل بقرار المالك، فالإرسال اليوم بموافقة دائمًا. لا حاجة لطابور ثانٍ؛ يكفي توسيعه لأنواع جديدة (proposal, post).
- **الناقص فعلًا:** جدول لفرص العمل الخارجية (مستقل، خمسات، اعتماد…)، وآلة حالات لها مع سجل أحداث، وقائمة منع على مستوى القائمة (لا على مستوى عميل واحد)، وتقرير يومي محدد بتاريخ، وبروتوكول التسليم عبر GitHub Issues، وملفات `config/orchestration/`.
- **عائق المرحلة 0:** لا توجد طريقة مصادقة للأدوات الخارجية غير كوكي المالك. الاستدعاء يعمل، لكنه يتطلب كلمة مرور المالك. القرار للمالك (القسم 4).

## 2. تعارضات بين البرومبت وقواعد المستودع

القاعدة: الأشد تقييدًا يسري، ويُبلَّغ المالك. هذه نقاط تحتاج قرارًا أو PR مستقل:

| # | البرومبت | المستودع اليوم | المقترح |
|---|---|---|---|
| 1 | لا ألوان ولا أشكال ثابتة | `CLAUDE.md` (Visual identity) و`CONTRIBUTING.md` ما زالا يفرضان `#FF5A36` وخط Cairo | **مُعالج في PR #211 المفتوح** (`docs/owner-no-fixed-design-rules`)، فلم يُكرر هنا. يبقى بعده أن `tests/test_design_system.py` و`tests/test_brand_colours.py` يفرضان الألوان آليًا؛ تخفيفهما PR مستقل بعد قرار المالك |
| 2 | روابط الدفع عبر Moyasar/PayPal | `docs/runbooks.md`: الدفع بالبطاقة (Moyasar) أُزيل، والمتاح PayPal والتحويل البنكي اليدوي | فريق الإغلاق يستخدم مسار `/api/owner/automation/pipeline/{lead_id}/payment-link` الحالي فقط، أيًا كانت البوابة المفعلة |
| 3 | لا ادعاء ربط مع سلة أو زد | `CLAUDE.md` قسم Partner & Token Rules يقول "Integrations: Salla & Zid apps/webhooks" | تصحيح السطر في PR وثائقي، لأن الوكلاء يقرؤون `CLAUDE.md` |
| 4 | قائمة 97 والقائمة القديمة محظورة | `acquisition_leads` فيها سجلات مستوردة، و`/api/acquisition/import` يستورد قوائم | قائمة المنع (القسم 5.3) تُحمَّل من ملف يقدمه المالك وتسبق أي إرسال |
| 5 | لا الصيغة المختصرة القديمة للاسم | `agents/base/orchestrator.yaml` فيه «النرجس AI» مرة واحدة، و`tests/test_agent_intelligence.py` **يشترط وجودها** | PR مستقل يغيّر النص والاختبار معًا |
| 6 | `CLAUDE.md`: "Plan First" لأي تعديل يمس أكثر من ملف | هذا الـ PR ملف واحد | الـ PRs التالية تبدأ بخطة مرقمة في الوصف |

## 3. الموجود وما يُعاد استخدامه

### الجداول (`src/models`)

| الحاجة في البرومبت | الموجود | الحكم |
|---|---|---|
| طابور موافقة `ApprovalItem` | `ReplyDraft` (`automation_reply_drafts`): channel, recipient, kind, draft_text, final_text, status (pending/…)، meta JSON، send_result، decided_at | **يُعاد استخدامه.** يُضاف `proposal` و`post` إلى `DRAFT_KINDS`، وتُحفظ qa_score وqa_flags وpolicy_verdict في `meta` بدل أعمدة جديدة |
| أذونات قنوات دائمة | `ChannelSetting` (`automation_channel_settings`): mode ∈ (`off`, `review`). «auto» أُزيل عمدًا | **قرار مالك.** الإذن الدائم يعيد شيئًا ألغاه المالك؛ لا يُبنى قبل موافقة صريحة |
| فرص عمل خارجية | `Opportunity` (`company_opportunities`) = فرص نمو داخلية، مفتاح dedupe بالعنوان | **لا يصلح.** يلزم جدول `market_opportunities` جديد (مبرر في القسم 5.1) |
| مسار الصفقة | `LeadPipeline`: stages (`new`, `qualified`, `offer_sent`, `payment_link_sent`, `paid`, `lost`) مع history JSON، وهو للعملاء الواردين | يُعاد استخدامه بعد `won` (التحويل إلى عميل)، لا قبله |
| سجل أحداث | `Decision` (`company_decisions`): سجل إلحاقي يكتبه `governance.authorize` | يكفي لقرارات الحوكمة. لانتقالات الفرص يُقترح جدول أحداث صغير (القسم 5.2) |
| جهات التواصل والمنع | `AcquisitionLead` (`acquisition_leads`) فيه `opt_out` و`lead_status = DO_NOT_CONTACT`، ويُحترمان في `channel_handoff`, `sales_routes`, `funnel_callback`, `company_task_runner` | المنع اليوم لكل عميل موجود فقط؛ لا يمنع جهة غير موجودة في القاعدة |
| رسائل صادرة/واردة | `OutboundMessage`, `InboundMessage` | تبقى كما هي؛ لا تُفهرس محادثات واتساب في جداول جديدة |
| منشورات | `SocialPostDraft` مع approve/publish | يُعاد استخدامه لفريق التواصل |

### الخدمات

- `outbox.queue_message`: نقطة دخول وحيدة لكل رسالة، لا ترسل. `ensure_sendable` يمنع الاعتماد على قناة غير مربوطة ويذكر أسماء المتغيرات الناقصة دون قيمها.
- `draft_qa.score_and_tag`: يفحص الأسعار (من `catalog.py` فقط)، وادعاءات سلة/زد، والضمانات، والحقول الفارغة. حد التعليم `FLAG_THRESHOLD = 70`. كل مسودة جديدة تمر به.
- `agent_runtime.execute(..., quality_gate=True)`: يمرر المخرجات على `quality_gate` و`evaluation_loop` حسب `agent_profiles`.
- `governance.authorize`: مستويات استقلال 0 إلى 3، والمستوى 3 = موافقة المالك. هذا مكان حكم `policy_guardian` الطبيعي.
- `opportunity_engine`: dedupe بالمفتاح؛ النمط نفسه يُنسخ لـ `dedupe_key` في الفرص الخارجية.
- التقارير: `owner_summary.build_summary` (لقطة حالية، `/api/owner/summary`)، و`ceo_engine.daily` (كرون 09:30)، و`weekly_reports` (لكل عميل مع اعتماد)، و`/api/owner/funnel/daily`.
- `telegram_sender`: معطّل كليًا بدون `TELEGRAM_TOKEN`.

### الفرق

`outbox.TEAM_ORDER` يعرّف سبعة أدوار للوحة: director, sales, projects, execution, support, billing, quality. هذا تقسيم مختلف عن الفرق الست في البرومبت. ملف `config/orchestration/teams.yaml` المقترح يربط الاثنين ولا يستبدل أحدهما.

### الوكلاء

39 ملفًا في `agents/base`، كلها على `gemini:gemini-3.6-flash`. 17 منها فيها كتلة `x_narjis` (code, dept, authority, delivers_to, receives_from)، و22 بلا هوية مؤسسية، منها كل وكلاء المحتوى والتسويق الأساسيين. التعيين في `teams.yaml` يجب ألا يفترض وجود `x_narjis`.

### مسارات المالك القائمة

كل مسارات `/api/owner/*` و`/api/agents/*` محمية بكوكي المالك. أهمها لطبقة الربط: `/api/owner/automation/{drafts,pipeline,social,channels,followups/run}`، و`/api/owner/outbox`، و`/api/owner/summary`، و`/api/owner/team/command`، و`/api/acquisition/leads/{id}/do-not-contact`، و`/api/company/queue`.

## 4. اختبار المرحلة 0: استدعاء وكيل من خارج المتصفح

نُفذ محليًا بعميل HTTP عادي (`fastapi.testclient`) وقيم اختبار مؤقتة (`SECRET_KEY`, `OWNER_PASSWORD` وهمية)، وبمفتاح Gemini الموجود في بيئة الجهاز. لم يُلمس الإنتاج.

| الخطوة | النتيجة |
|---|---|
| `POST /api/agents/text_improver/run` بلا كوكي | 401 |
| `POST /login` بكلمة خاطئة | **200** مع `{"error": "wrong_password"}` |
| `POST /login` بالكلمة الصحيحة | 303 وكوكي `narjis_owner` |
| `GET /api/owner/agents/status` بالكوكي | 200 |
| تشغيل وكيل غير موجود | 404 |
| تشغيل `text_improver` بالكوكي | 200، النموذج `gemini-3.6-flash`، 1,874 توكن، **115 ثانية** |

ما يعنيه ذلك:

1. **المصادقة كوكي فقط**، موقع بـ HMAC وصالح 12 ساعة، ويُصدر مقابل كلمة مرور المالك. لا يوجد مفتاح آلي (API key) للأدوات.
2. **كلمة المرور الخاطئة ترجع 200** بدل 401. الأدوات الآلية قد تفهمها نجاحًا. إصلاح بسيط في PR مستقل.
3. **التشغيل يأخذ قرابة دقيقتين** بسبب مراجعات الجودة المتتالية. أي أداة (Grok Bot أو OpenCode) تحتاج مهلة طويلة، والأفضل مستقبلًا تشغيل غير متزامن: إنشاء مهمة ثم قراءة نتيجتها.

خيارات المصادقة للأدوات (قرار المالك):

| الخيار | الوصف | التقييم |
|---|---|---|
| أ | الأداة تسجل الدخول بكلمة مرور المالك | الأسهل، لكنه يعطي الأداة صلاحيات المالك كاملة بما فيها الاعتماد والإرسال. **لا يُنصح به** |
| ب | متغير بيئة جديد لرمز محدود الصلاحية (مثل `ORCHESTRATION_API_TOKEN`) يُقبل في ترويسة `Authorization` على مسارات `/api/owner/pipeline/*` للقراءة والإدخال فقط، بلا اعتماد ولا إرسال | **المقترح.** يحتاج اسم متغير جديد في `settings.py`، فيكون PR بعنوان `[needs-owner-approval]` |
| ج | الأدوات تعمل من متصفح المالك المسجل دخوله (كما يفعل Grok Bot اليوم) | يعمل الآن بلا تغيير، لكنه يربط كل شيء بجلسة متصفح |

## 5. الفجوات وما يُبنى

### 5.1 `market_opportunities`

جدول جديد مبرر: `Opportunity` مخصص لفرص النمو الداخلية وله دلالة مختلفة في لوحة الشركة، و`AcquisitionLead` يمثل جهات تواصل لا إعلانات مشاريع. الحقول كما في البرومبت، مع `dedupe_key` فريد بنفس أسلوب `opportunity_engine`. الهجرة في `alembic/versions` تمر عبر PR بعنوان `[needs-owner-approval]`.

### 5.2 آلة الحالات وسجل الأحداث

لا توجد آلة حالات للفرص الخارجية. تُبنى كخدمة نقية (قاموس انتقالات مسموحة) مع اختبارات، وجدول أحداث إلحاقي صغير `pipeline_events`. شرط `sent` يتحقق من وجود `ReplyDraft` معتمد مرتبط بالفرصة، فلا يُبنى نظام موافقة ثانٍ.

### 5.3 قائمة المنع

المنع الحالي لكل عميل (`opt_out`). الناقص: جدول `suppression_entries` يخزن **بصمة** (hash) للجوال والبريد والنطاق بعد التطبيع، لا القيم نفسها، ويُحمَّل من ملف يرفعه المالك عبر مسار محمي، ولا يُرفع الملف إلى GitHub. `outbox.queue_message` و`ensure_sendable` يرفضان أي مستلم مطابق.

### 5.4 التقرير اليومي

`owner_summary` لقطة لحظية، و`ceo_engine.daily` حلقة تشغيل. الناقص تقرير محدد بتاريخ (توقيت الرياض) يجمع: فرص مرصودة، عروض أُعدت، أُرسلت، ردود، صفقات، تحصيل فعلي من جدول `payments`، وما ينتظر قرار المالك، مع «لا بيانات» لكل حقل فارغ. يُعاد استخدام دوال `owner_summary` ولا تُكرر.

### 5.5 بروتوكول التسليم

لا يوجد في `.github` غير `workflows/`. يُضاف `docs/vnext/handoff-protocol.md` و`.github/ISSUE_TEMPLATE/agent-task.yml` و`.github/labels.yml` كملفات وصف فقط، بلا أتمتة تدفع أو تدمج. لا توجد Issues بوسوم اليوم، فالوسوم تحتاج إنشاءً يدويًا أو سكربتًا يشغله المالك.

### 5.6 `config/orchestration/`

غير موجود. `teams.yaml` و`channels.yaml` و`prompts/` مع اختبار يتحقق أن كل slug موجود في `agents/base`.

## 6. قرارات تنتظر المالك قبل البناء

1. طريقة مصادقة الأدوات: الخيار ب (رمز محدود) أم غيره.
2. هل يُسمح أصلًا بالإذن الدائم لقناة؟ المالك ألغى «auto» سابقًا، والبرومبت يعيده بسقف يومي. الافتراضي حتى القرار: لا إذن دائم.
3. الموافقة على هجرة `market_opportunities` و`pipeline_events` و`suppression_entries`.
4. ملف قائمة المنع: يرفعه المالك بنفسه عبر المسار المحمي، ولا يمر عبر أي أداة.
5. دمج PR #211 أولًا، ثم PR تخفيف اختبارات الألوان.

## 7. ترتيب الـ PRs المقترح بعد هذا

| # | المحتوى | يحتاج موافقة؟ |
|---|---|---|
| 1 | هذا المستند | لا |
| 2 | الاسم: «النرجس AI» ← «النرجس للذكاء الاصطناعي» في `orchestrator.yaml` مع تعديل الاختبار، وكلمة المرور الخاطئة 401 | لا |
| 3 | الهجرات والنماذج: `market_opportunities`, `pipeline_events`, `suppression_entries` | نعم |
| 4 | خدمات: آلة الحالات، الإدخال مع dedupe، قائمة المنع في `outbox` + اختبارات | لا (بعد 3) |
| 5 | مسارات `/api/owner/pipeline/*` + 401 بلا مصادقة | لا |
| 6 | رمز الأدوات المحدود (الخيار ب) | نعم |
| 7 | التقرير اليومي | لا |
| 8 | بروتوكول Issues والوسوم والقوالب + `config/orchestration` | لا |

## 8. مخاطر

- **تراكم PRs مفتوحة:** نحو 30 PR مفتوح، كثير منها يلمس `landing.html` و`main.py`. كل PR جديد يُبنى على `main` الحالي ويبقى صغيرًا لتقليل التعارض.
- **زمن التشغيل:** دقيقتان لكل تشغيل وكيل مع مراجعة الجودة. الحجم اليومي محدود بهذا الزمن وبحدود المنصات، لا بأرقام مفترضة.
- **ذاكرة Render:** خدمات الخلفية (scheduler, queue worker بأربعة عمال) تعمل داخل نفس العملية؛ أي مهام جديدة تُجدول بحذر.
