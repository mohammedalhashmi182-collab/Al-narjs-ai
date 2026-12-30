# -*- coding: utf-8 -*-
"""Growth-plan articles, 30 Dec 2026: four Arabic SEO articles for company, store and clinic owners.

Same editorial rules as blog_articles_1: no invented statistics, no client names or results.
Figures are quoted from the public sources named in each article.
"""

ARTICLES: list[dict] = [{'slug': 'ai-adoption-saudi-private-sector',
  'title_ar': 'تبني الذكاء الاصطناعي في منشآت القطاع الخاص السعودي: أين تقف الشركات اليوم؟',
  'title_en': 'AI Adoption in Saudi Private-Sector Businesses: Where Do Companies Stand Today?',
  'desc_ar': 'أرقام منشورة عن تبني الذكاء الاصطناعي في منشآت القطاع الخاص السعودي، وطريقة عملية يبدأ بها '
             'صاحب الشركة أو المتجر أو العيادة.',
  'desc_en': 'Published figures on AI adoption in Saudi private-sector businesses, and a practical way for '
             'company, store and clinic owners to start.',
  'category_ar': 'دليل المالك',
  'category_en': "Owner's Guide",
  'date': '2026-12-30',
  'reading_minutes': 6,
  'keywords': ['الذكاء الاصطناعي في السعودية',
               'تبني الذكاء الاصطناعي',
               'ذكاء اصطناعي للشركات السعودية',
               'أتمتة الأعمال في الرياض'],
  'body_ar': [{'h': 'مقدمة',
               'p': ['صار الذكاء الاصطناعي موضوع حديث يومي بين أصحاب الشركات والمتاجر والعيادات في السعودية. '
                     'السؤال اللي يتكرر مو «هل الذكاء الاصطناعي مهم؟»، بل «هل يناسب نشاطي؟ ومن وين أبدأ؟». '
                     'هذا المقال يجمع أرقامًا منشورة من مصادر عامة عن وضع تبني الذكاء الاصطناعي في المنشآت '
                     'السعودية، ويشرح وش تعني هالأرقام لصاحب النشاط الصغير والمتوسط، بدون مبالغة وبدون '
                     'وعود.']},
              {'h': 'وش تقول الأرقام المنشورة؟',
               'p': ['بحسب ما نقلته صحيفة الاقتصادية عن بيانات الهيئة العامة للإحصاء، بلغت نسبة منشآت القطاع '
                     'الخاص التي تستخدم تقنيات الذكاء الاصطناعي في أعمالها 33.1% خلال عام 2025، مقارنة '
                     'بـ27.6% في عام 2024. يعني تقريبًا منشأة من كل ثلاث منشآت صارت تستخدم هالتقنيات بشكل أو '
                     'بآخر. وذكرت الصحيفة كذلك أن متوسط استخدام الشركات للذكاء الاصطناعي في دول منظمة '
                     'التعاون الاقتصادي والتنمية بلغ 20.2%، أي أن النسبة في السعودية أعلى من هذا المتوسط.',
                     'المصدر: صحيفة الاقتصادية، «الذكاء الاصطناعي في السعودية يتفوق على المعدل العالمي»، 30 '
                     'يونيو 2026.',
                     'والبيان الأصلي صادر عن الهيئة العامة للإحصاء ضمن «إحصاءات نفاذ واستخدام تقنية '
                     'المعلومات والاتصالات للمنشآت لعام 2025م».',
                     'وأشارت الاقتصادية إلى أن استخدام الذكاء الاصطناعي يشمل مجالات متعددة، أبرزها خدمة '
                     'العملاء، وتحليل البيانات، والتسويق، والأتمتة، ودعم اتخاذ القرار. وهذي بالضبط المجالات '
                     'اللي تشغل أصحاب الأنشطة اليومية.']},
              {'h': 'نمو الأنشطة المرتبطة بالذكاء الاصطناعي',
               'p': ['من جهة ثانية، أعلنت وزارة التجارة أن إجمالي السجلات التجارية القائمة تجاوز 1.8 مليون '
                     'سجل، وأن السجلات التجارية المصدرة للشركات نمت بنسبة 20% خلال 2025 بإصدار 192 ألف سجل. '
                     'وذكرت الوزارة أن نشاط تقنيات الذكاء الاصطناعي نما بنسبة 34% ليصل إلى 19,042 سجلًا '
                     'تجاريًا، وأن قطاع التجارة الإلكترونية نما بنسبة 9% ليصل إلى 43,854 سجلًا.',
                     'المصدر: وزارة التجارة، 6 يناير 2026.',
                     'هالأرقام تخص عدد السجلات في أنشطة معينة، وما تعني أن كل هالمنشآت تستخدم الذكاء '
                     'الاصطناعي في تشغيلها. لكنها تدل على أن السوق نفسه يتوسع، وأن المنافسة بين مقدمي '
                     'الخدمات والأنشطة تزيد.']},
              {'h': 'وش يعني هذا لصاحب النشاط؟',
               'p': ['أول ملاحظة: ثلث المنشآت تقريبًا يستخدم الذكاء الاصطناعي، وهذا يعني أن ثلثين تقريبًا لم '
                     'يبدأ بعد. فصاحب النشاط اللي ما بدأ مو متأخر لحاله، لكنه يحتاج يعرف وين يبدأ.',
                     'ثاني ملاحظة: الاستخدامات الأكثر ذكرًا هي خدمة العملاء وتحليل البيانات والتسويق '
                     'والأتمتة. هذي مهام موجودة في أغلب الشركات والمتاجر والعيادات، وما تحتاج تغيير كامل في '
                     'طريقة العمل عشان تبدأ فيها.',
                     'ثالث ملاحظة: كثرة الأدوات ممكن تربك صاحب النشاط. الأفضل يبدأ بمهمة وحدة واضحة، بدل ما '
                     'يحاول يأتمت كل شي مرة وحدة.']},
              {'h': 'كيف تبدأ بشكل عملي؟',
               'p': [],
               'ul': ['اختر مهمة وحدة تتكرر كل يوم، مثل الرد على أسئلة العملاء أو ترتيب المواعيد أو تجميع '
                      'تقرير.',
                      'قِس الوضع الحالي قبل أي تغيير: كم رسالة توصل؟ كم ياخذ الرد من وقت؟ كم مهمة تتأجل؟',
                      'جرّب الحل على هالمهمة فقط، وببيانات تجريبية أو غير حساسة في البداية.',
                      'قارن النتيجة بعد التجربة بنفس المؤشر اللي قسته قبلها.',
                      'إذا كانت النتيجة واضحة، قرر التوسع أو الاشتراك بناءً على أرقامك أنت، مو على وعود '
                      'عامة.']},
              {'h': 'وين تدخل النرجس؟',
               'p': ['النرجس للذكاء الاصطناعي منصة سعودية فيها رئيس تنفيذي افتراضي و39 وكيل متخصص. تشرح له '
                     'احتياج نشاطك، فيقترح عليك فريق الوكلاء المناسب وطريقة العمل قبل البدء. مثلًا: موظف '
                     'خدمة العملاء للاستفسارات، ومدير المتجر الإلكتروني لأسئلة المتجر، ومحلل البيانات '
                     'للتقارير، ومدير إدارة الوقت للمواعيد.',
                     'والتجربة المجانية 3 أيام تكون على حالة استخدام وحدة، مع قياس قبل التجربة وبعدها، '
                     'وبعدها تقرر الاشتراك في الباقة الرسمية المناسبة: البداية 399 ريال، النمو 790 ريال، '
                     'الشركات 1,490 ريال شهريًا.']},
              {'h': 'ملاحظة على قراءة الأرقام',
               'p': ['نسبة 33.1% تخص منشآت القطاع الخاص المشمولة في إحصاءات الهيئة العامة للإحصاء، وهي نسبة '
                     'استخدام معلنة من المنشآت نفسها. ولا تعني أن كل منشأة تستخدم الذكاء الاصطناعي بنفس '
                     'العمق أو في نفس المهام. لذلك الأفضل لكل صاحب نشاط أن يقيس وضعه هو، بدل الاعتماد على '
                     'المتوسط العام.']},
              {'h': 'كيف تختار المهمة الأولى؟',
               'p': ['المهمة الأولى المناسبة غالبًا تكون: متكررة يوميًا، واضحة البداية والنهاية، ونتيجتها '
                     'تنقاس برقم. مثلًا الرد على الأسئلة المتكررة ينقاس بمتوسط زمن الرد، وتجميع التقرير '
                     'ينقاس بالوقت اللي ياخذه. أما المهام اللي تعتمد على حكم شخصي معقد أو قرارات حساسة، '
                     'فالأفضل تأجيلها لما تتضح طريقة العمل.',
                     'ومن المفيد كمان إنك تسأل فريقك: وش المهمة اللي تتكرر عليكم كل يوم وتتمنون يخف الضغط '
                     'فيها؟ غالبًا الإجابة تكون هي أفضل نقطة بداية.']},
              {'h': 'خلاصة',
               'p': ['الأرقام المنشورة تقول إن تبني الذكاء الاصطناعي في منشآت القطاع الخاص السعودي ارتفع من '
                     '27.6% إلى 33.1% بين 2024 و2025. الفرصة موجودة، لكن النجاح يعتمد على اختيار مهمة واضحة '
                     'وقياسها. ابدأ بمشكلة وحدة، وقِس قبل وبعد، وبعدها اتخذ قرارك.',
                     'تبي تشوف النتيجة على نشاطك؟ اطلب التجربة المجانية 3 أيام من صفحة الباقات، أو تواصل '
                     'معنا ونحدد معك حالة الاستخدام المناسبة.']}],
  'faq': [{'q': 'هل أحتاج فريق تقني؟',
           'a': 'لا يشترط في البداية. الأهم أن تحدد المهمة وتشرحها بوضوح، وأن يكون عندك شخص يراجع المخرجات.'},
          {'q': 'هل الذكاء الاصطناعي يستبدل الموظفين؟',
           'a': 'الاستخدام الأفضل في المهام المتكررة هو أن يساعد الفريق ويرتب الشغل، ويبقى القرار والمراجعة '
                'عند صاحب النشاط وموظفيه.'},
          {'q': 'كيف أعرف إن التجربة نجحت؟',
           'a': 'لما تقارن نفس المؤشر قبل التجربة وبعدها، مثل متوسط زمن الرد أو عدد المهام اللي تم إنجازها، '
                'وتشوف فرق واضح تقدر تعتمد عليه.'},
          {'q': 'وش يصير بعد التجربة؟',
           'a': 'تنعرض عليك النتيجة والقيود، ثم تختار الباقة الرسمية المناسبة إذا كانت النتيجة مناسبة لك، '
                'بدون أي خصم على الأسعار الرسمية.'}],
  'body_en': [{'h': 'Introduction',
               'p': ['Artificial intelligence has become a daily topic among owners of companies, stores and '
                     'clinics in Saudi Arabia. The question that keeps coming up is not whether AI matters, '
                     'but whether it fits my business and where to start. This article gathers published '
                     'figures from public sources about AI adoption in Saudi businesses, and explains what '
                     'they mean for small and medium business owners, without exaggeration and without '
                     'promises.']},
              {'h': 'What do the published figures say?',
               'p': ['According to figures from the General Authority for Statistics as reported by Al '
                     'Eqtisadiah newspaper, 33.1% of private-sector businesses used AI technologies in their '
                     'work in 2025, compared with 27.6% in 2024. That is roughly one business in three. The '
                     'newspaper also reported that average business use of AI in OECD countries reached '
                     '20.2%, so the Saudi figure is higher than that average.',
                     'Source: Al Eqtisadiah newspaper, 30 June 2026. The original release is the General '
                     'Authority for Statistics report on ICT access and usage by businesses for 2025.',
                     'Al Eqtisadiah noted that AI use covers several areas, most notably customer service, '
                     'data analysis, marketing, automation and decision support. These are exactly the areas '
                     'that occupy business owners every day.']},
              {'h': 'Growth in AI-related activities',
               'p': ['The Ministry of Commerce announced that active commercial registrations passed 1.8 '
                     'million, and that commercial registrations issued to companies grew 20% in 2025 with '
                     '192 thousand registrations. The ministry said AI technology activity grew 34% to reach '
                     '19,042 registrations, and e-commerce grew 9% to reach 43,854 registrations.',
                     'Source: Ministry of Commerce, 6 January 2026.',
                     'These figures count registrations in certain activities. They do not mean all of these '
                     'businesses use AI in their operations. They do show that the market itself is '
                     'expanding and that competition is increasing.']},
              {'h': 'What does this mean for a business owner?',
               'p': ['First: about a third of businesses use AI, which means about two thirds have not '
                     'started yet. An owner who has not started is not behind alone, but needs to know where '
                     'to begin.',
                     'Second: the most cited uses are customer service, data analysis, marketing and '
                     'automation. These tasks exist in most companies, stores and clinics, and starting with '
                     'them does not require changing the whole way of working.',
                     'Third: too many tools can confuse an owner. It is better to start with one clear task '
                     'than to try to automate everything at once.']},
              {'h': 'How do you start in practice?',
               'p': ['Five simple steps are enough to begin:'],
               'ul': ['Choose one task that repeats every day, such as answering customer questions, '
                      'arranging appointments or compiling a report.',
                      'Measure the current situation before any change: how many messages arrive, how long a '
                      'reply takes, how many tasks are delayed.',
                      'Try the solution on that task only, with test or non-sensitive data at first.',
                      'Compare the result after the trial using the same measure you took before it.',
                      'If the result is clear, decide on expansion or subscription based on your own '
                      'numbers, not on general promises.']},
              {'h': 'Where does Al Narjis fit in?',
               'p': ['Al Narjis AI is a Saudi platform with a virtual CEO and 39 specialist agents. You '
                     'explain your business need, and it suggests the right team of agents and the way of '
                     'working before you start. For example: the customer service agent for inquiries, the '
                     'online store manager for store questions, the data analyst for reports, and the time '
                     'management manager for appointments.',
                     'The 3-day free trial covers one use case, with measurement before and after, and then '
                     'you decide whether to subscribe to the suitable official plan: Start 399 SAR, Growth '
                     '790 SAR, or Companies 1,490 SAR per month.']},
              {'h': 'A note on reading the figures',
               'p': ['The 33.1% figure covers the private-sector businesses included in the statistics of '
                     'the General Authority for Statistics, and it is a usage rate reported by the '
                     'businesses themselves. It does not mean every business uses AI with the same depth or '
                     'for the same tasks. So each owner is better off measuring their own situation instead '
                     'of relying on the general average.']},
              {'h': 'How do you choose the first task?',
               'p': ['A suitable first task is usually repeated daily, clear in its start and end, and '
                     'measurable with a number. For example, answering repeated questions can be measured by '
                     'average reply time, and compiling a report by the time it takes. Tasks that depend on '
                     'complex personal judgment or sensitive decisions are better postponed until the way of '
                     'working is clear.',
                     'It also helps to ask your team: which task repeats every day that you wish took less '
                     'effort? The answer is often the best place to start.']},
              {'h': 'Summary',
               'p': ['Published figures say AI adoption in Saudi private-sector businesses rose from 27.6% '
                     'to 33.1% between 2024 and 2025. The opportunity is there, but success depends on '
                     'choosing a clear task and measuring it. Start with one problem, measure before and '
                     'after, then make your decision.',
                     'Want to see the result in your own business? Request the 3-day free trial from the '
                     'plans page, or contact us and we will help you pick the right first use case.']}],
  'faq_en': [{'q': 'Do I need a technical team?',
              'a': 'Not at the start. The important thing is to define the task clearly and to have someone '
                   'review the outputs.'},
             {'q': 'Does AI replace employees?',
              'a': 'In repeated tasks, the best use is to help the team and organize the work, while '
                   'decisions and review stay with the owner and staff.'},
             {'q': 'How do I know the trial worked?',
              'a': 'Compare the same measure before and after the trial, such as average reply time or the '
                   'number of completed tasks, and look for a clear difference you can rely on.'},
             {'q': 'What happens after the trial?',
              'a': 'You see the result and its limits, then choose the suitable official plan if the result '
                   'works for you, with no discount on official prices.'}],
  'links_ar': [{'href': '/pricing', 'label': 'الباقات وطلب التجربة المجانية 3 أيام'},
               {'href': '/contact', 'label': 'تواصل معنا'},
               {'href': '/consult', 'label': 'اسأل المستشار الذكي'}],
  'links_en': [{'href': '/pricing', 'label': 'Plans and the 3-day free trial request'},
               {'href': '/contact', 'label': 'Contact us'},
               {'href': '/consult', 'label': 'Ask the Smart Consultant'}]},
 {'slug': 'online-stores-saudi-customer-questions',
  'title_ar': 'المتاجر الإلكترونية في السعودية: العميل متصل دائمًا، فكيف يلحق المتجر على أسئلته؟',
  'title_en': 'Online Stores in Saudi Arabia: Customers Are Always Connected, So How Does a Store Keep Up '
              'with Their Questions?',
  'desc_ar': 'أرقام منشورة عن استخدام الإنترنت والتسوق الإلكتروني في السعودية، والتحديات اليومية لصاحب '
             'المتجر، وطريقة عملية لقياس الردود وتحسينها.',
  'desc_en': 'Published figures on internet use and online shopping in Saudi Arabia, the daily challenges of '
             'store owners, and a practical way to measure and improve replies.',
  'category_ar': 'تشغيل المتاجر',
  'category_en': 'Store Operations',
  'date': '2026-12-30',
  'reading_minutes': 6,
  'keywords': ['المتاجر الإلكترونية في السعودية',
               'خدمة عملاء المتاجر',
               'رد على استفسارات العملاء',
               'متجر سلة وزد'],
  'body_ar': [{'h': 'مقدمة',
               'p': ['المتجر الإلكتروني في السعودية يبيع لعميل متعود على الإنترنت، ويتوقع رد سريع ومعلومة '
                     'واضحة. هذا المقال يستعرض أرقامًا منشورة عن استخدام الإنترنت والتسوق الإلكتروني في '
                     'المملكة، وعن نمو سجلات التجارة الإلكترونية، ثم يناقش التحديات التشغيلية اللي تواجه '
                     'صاحب المتجر، وطريقة عملية للتعامل معها.']},
              {'h': 'العميل السعودي متصل',
               'p': ['بحسب تقرير «إنترنت السعودية 2025» الصادر عن هيئة الاتصالات والفضاء والتقنية، كما نقلته '
                     'صحيفة عكاظ، بلغت نسبة انتشار استخدام الإنترنت في المملكة 99.6%، ويشتري 76.9% من السكان '
                     'المنتجات والخدمات عبر الإنترنت. وذكر التقرير أن 95.3% من المتسوقين فضّلوا المواقع '
                     'المحلية، وأن الفترة بين التاسعة والحادية عشرة مساءً هي ذروة الاستخدام اليومي.',
                     'المصدر: صحيفة عكاظ، 26 يوليو 2026.',
                     'ومن جهتها، يشير تقرير دولي منشور عن الإنترنت في السعودية إلى أن عدد مستخدمي الإنترنت '
                     'في المملكة بلغ 34.4 مليون في نهاية 2025، وأن عدد هويات مستخدمي وسائل التواصل الاجتماعي '
                     'بلغ 38.6 مليون في أكتوبر 2025.']},
              {'h': 'المتاجر نفسها تزيد',
               'p': ['أعلنت وزارة التجارة أن قطاع التجارة الإلكترونية سجل نموًا بنسبة 9% في سجلاته التجارية '
                     'خلال 2025، ليصل إلى 43,854 سجلًا.',
                     'يعني صاحب المتجر ما ينافس على المنتج والسعر فقط، بل على تجربة العميل كاملة: سرعة الرد، '
                     'وضوح المعلومات، والمتابعة بعد السؤال.']},
              {'h': 'التحديات التشغيلية في المتجر',
               'p': ['من واقع المهام اليومية في المتاجر، تتكرر ثلاث مشكلات:'],
               'ul': ['الأسئلة المتكررة: وين طلبي؟ بكم؟ متوفر؟ متى يوصل؟ هالأسئلة تجي طول اليوم، وكثير منها '
                      'بعد نهاية الدوام، خصوصًا في ساعات الذروة المسائية.',
                      'أوصاف المنتجات: الوصف الناقص أو المنسوخ يخلي العميل يتردد، ويكتب ليسأل بدل ما يشتري.',
                      'متابعة المهتمين: عميل يسأل عن منتج ثم يختفي، وما أحد يرجع له.'],
               'after': ['هذي ملاحظات تشغيلية عامة، وليست أرقامًا مقاسة لمتجر معين. كل متجر يقدر يقيسها '
                         'بنفسه.']},
              {'h': 'كيف يقيس صاحب المتجر وضعه؟',
               'p': ['قبل أي حل، سجّل لمدة أسبوع:'],
               'ul': ['عدد الرسائل والاستفسارات اليومية.',
                      'متوسط الوقت بين وصول السؤال والرد عليه.',
                      'عدد الأسئلة اللي تتكرر بنفس الصيغة.',
                      'عدد العملاء اللي سألوا وما تم الرجوع لهم.'],
               'after': ['هالأرقام البسيطة تعطيك صورة واضحة عن حجم المشكلة، وتكون هي خط الأساس لأي تجربة.']},
              {'h': 'كيف تساعد وكلاء النرجس؟',
               'p': ['في النرجس، يقترح الرئيس التنفيذي الافتراضي فريق وكلاء حسب احتياج المتجر:'],
               'ul': ['مدير المتجر الإلكتروني: يرتب مهام المتجر وأسئلته.',
                      'موظف خدمة العملاء: يجهز الردود على الأسئلة المتكررة لتكون جاهزة للمراجعة.',
                      'كاتب وصف المنتجات: يكتب أوصاف واضحة بأسلوب المتجر.',
                      'وكيل اكتساب العملاء المحتملين ومسؤول إقناع المبيعات: يرتبون قائمة المهتمين ورسائل '
                      'المتابعة، وصاحب المتجر يراجعها قبل الإرسال.'],
               'after': ['وتوضح صفحة الشراكات في موقع النرجس أن خدمة تجار سلة وزد بالوكلاء والربط متاحة. أما '
                         'ربط واتساب للأعمال بمحادثات العملاء فما زال قيد التطوير، لذلك لا نقدمه كخدمة '
                         'جاهزة.']},
              {'h': 'التجربة المجانية 3 أيام للمتجر',
               'p': ['التجربة تكون على حالة استخدام وحدة، مثل الرد على الأسئلة المتكررة. نقيس الوضع قبل '
                     'التجربة، ثم نشغل الحالة لمدة 3 أيام، ثم نقارن النتيجة بنفس المؤشر. بعدها يقرر صاحب '
                     'المتجر الاشتراك في الباقة الرسمية المناسبة: البداية 399 ريال، النمو 790 ريال، الشركات '
                     '1,490 ريال شهريًا.']},
              {'h': 'مثال على قياس أسبوع في متجر',
               'p': ['مثال توضيحي لطريقة التسجيل فقط، وليس بيانات متجر حقيقي: يسجل صاحب المتجر كل يوم عدد '
                     'الرسائل، ووقت وصول كل رسالة ووقت الرد عليها، ونوع السؤال. في نهاية الأسبوع يطلع متوسط '
                     'زمن الرد، وأكثر الأسئلة تكرارًا. هذي الورقة هي اللي تنبني عليها التجربة، وهي نفسها '
                     'اللي تنقارن بها النتيجة بعد 3 أيام.']},
              {'h': 'المحتوى والظهور في البحث',
               'p': ['العميل اللي يدور على منتج غالبًا يبدأ من البحث أو من وسائل التواصل. لذلك وضوح عناوين '
                     'المنتجات وأوصافها يساعد العميل يلقى اللي يبيه ويفهمه بسرعة. خبير تحسين البحث وكاتب '
                     'المقالات في النرجس يقترحون تحسينات على العناوين والمحتوى، وصاحب المتجر يعتمدها قبل '
                     'النشر. وهذا جانب مكمل لخدمة العملاء، لأن الوصف الواضح يقلل الأسئلة المتكررة أصلًا.',
                     'كذلك، متابعة العملاء المهتمين بعد السؤال الأول فرصة ما تحتاج ميزانية إضافية، وتحتاج '
                     'فقط ترتيب واضح: مين سأل؟ عن وش؟ ومتى آخر تواصل معه؟']},
              {'h': 'بعد التجربة: وش القرار؟',
               'p': ['بعد الأيام الثلاثة، يكون عند صاحب المتجر مقارنة واضحة بين خط الأساس ونتيجة التجربة. '
                     'إذا كان الفرق ملموس في المؤشر اللي حدده، يقدر يختار الباقة الرسمية المناسبة لحجم '
                     'متجره. وإذا ما كان الفرق واضح، يراجع مع فريق النرجس سبب ذلك: هل المهمة المختارة '
                     'مناسبة؟ هل المؤشر صحيح؟ وهل البيانات كافية؟ كذا يكون القرار مبني على نتيجة، مو على '
                     'انطباع.']},
              {'h': 'خلاصة',
               'p': ['العميل في السعودية متصل بنسبة عالية، ونسبة كبيرة منه تتسوق عبر الإنترنت، وعدد متاجر '
                     'التجارة الإلكترونية في نمو. الفرق بين متجر وآخر صار في سرعة الرد وجودة المعلومات '
                     'والمتابعة. ابدأ بقياس أسبوع واحد، ثم جرّب حلًا على مهمة وحدة، وقارن النتيجة.',
                     'تبي تشوف النتيجة على نشاطك؟ اطلب التجربة المجانية 3 أيام من صفحة الباقات، أو تواصل '
                     'معنا ونحدد معك حالة الاستخدام المناسبة.']}],
  'faq': [{'q': 'هل لازم أغير منصة متجري؟',
           'a': 'لا. البداية تكون من مهمة وحدة مثل ترتيب الأسئلة المتكررة، بغض النظر عن شكل المتجر.'},
          {'q': 'هل الردود تنرسل بدون مراجعتي؟',
           'a': 'الأصل أن صاحب المتجر يراجع ويعتمد، خصوصًا في البداية، عشان يتأكد إن الأسلوب والمعلومات '
                'صحيحة.'},
          {'q': 'وش المؤشر الأهم؟',
           'a': 'غالبًا متوسط زمن الرد على أسئلة العملاء، وعدد الأسئلة اللي تنحل من أول رد. لكن كل متجر يحدد '
                'المؤشر اللي يهمه.'},
          {'q': 'هل فيه خصم؟',
           'a': 'لا. الأسعار هي الأسعار الرسمية للباقات، والتجربة المجانية 3 أيام هي العرض المعتمد لتجربة '
                'حالة وحدة.'}],
  'body_en': [{'h': 'Introduction',
               'p': ['An online store in Saudi Arabia sells to customers who are used to the internet and '
                     'expect a quick reply and clear information. This article reviews published figures on '
                     'internet use and online shopping in the Kingdom, and on the growth of e-commerce '
                     'registrations, then discusses the operational challenges store owners face and a '
                     'practical way to handle them.']},
              {'h': 'Saudi customers are connected',
               'p': ['According to the Saudi Internet 2025 report issued by the Communications, Space and '
                     'Technology Commission, as reported by Okaz newspaper, internet penetration in the '
                     'Kingdom reached 99.6%, and 76.9% of the population buy products and services online. '
                     'The report said 95.3% of shoppers preferred local websites, and that the period '
                     'between nine and eleven in the evening is the daily peak of use.',
                     'Source: Okaz newspaper, 26 July 2026, and the commission report page.',
                     'An international published report on internet use in Saudi Arabia indicates that the '
                     'number of internet users in the Kingdom reached 34.4 million at the end of 2025, and '
                     'that social media user identities reached 38.6 million in October 2025.']},
              {'h': 'Stores themselves are increasing',
               'p': ['The Ministry of Commerce announced that the e-commerce sector grew 9% in commercial '
                     'registrations during 2025, reaching 43,854 registrations.',
                     'Source: Ministry of Commerce.',
                     'So a store owner competes not only on product and price, but on the whole customer '
                     'experience: reply speed, clarity of information, and follow-up after a question.']},
              {'h': 'Operational challenges in the store',
               'p': ['From the daily work of stores, three problems repeat:'],
               'ul': ['Repeated questions: where is my order, how much, is it available, when will it '
                      'arrive? These questions come all day, many of them after working hours, especially '
                      'during the evening peak.',
                      'Product descriptions: an incomplete or copied description makes the customer hesitate '
                      'and write to ask instead of buying.',
                      'Following up with interested customers: a customer asks about a product and then '
                      'disappears, and nobody goes back to them.'],
               'after': ['These are general operational observations, not measured figures for a specific '
                         'store. Every store can measure them itself.']},
              {'h': 'How can a store owner measure the situation?',
               'p': ['Before any solution, record for one week:'],
               'ul': ['The number of daily messages and inquiries.',
                      'The average time between a question arriving and the reply.',
                      'The number of questions that repeat in the same form.',
                      'The number of customers who asked and were not followed up.'],
               'after': ['These simple numbers give a clear picture of the size of the problem, and they '
                         'become the baseline for any trial.']},
              {'h': 'How do Al Narjis agents help?',
               'p': ["At Al Narjis, the virtual CEO suggests a team of agents based on the store's need:"],
               'ul': ['The online store manager organizes store tasks and questions.',
                      'The customer service agent prepares replies to repeated questions so they are ready '
                      'for review.',
                      "The product description writer writes clear descriptions in the store's style.",
                      'The lead acquisition agent and the sales closing specialist organize the list of '
                      'interested customers and follow-up messages, and the store owner reviews them before '
                      'sending.'],
               'after': ['The partnerships page on the Al Narjis website explains that serving Salla and Zid '
                         'merchants with agents and integration is available. Connecting WhatsApp Business '
                         'to customer conversations is still under development, so we do not offer it as a '
                         'ready service.']},
              {'h': 'The 3-day free trial for stores',
               'p': ['The trial covers one use case, such as replying to repeated questions. We measure the '
                     'situation before the trial, run the use case for 3 days, then compare the result with '
                     'the same measure. After that, the store owner decides whether to subscribe to the '
                     'suitable official plan: Start 399 SAR, Growth 790 SAR, or Companies 1,490 SAR per '
                     'month.']},
              {'h': 'An example of measuring a week in a store',
               'p': ['An illustrative example of the recording method only, not data from a real store: the '
                     'store owner records each day the number of messages, the arrival and reply time of '
                     'each message, and the type of question. At the end of the week, the average reply time '
                     'and the most repeated questions appear. This sheet is what the trial is built on, and '
                     'it is the same sheet the result is compared against after 3 days.']},
              {'h': 'Content and search visibility',
               'p': ['A customer looking for a product often starts from search or social media. Clear '
                     'product titles and descriptions help the customer find what they want and understand '
                     'it quickly. The search optimization expert and the article writer at Al Narjis suggest '
                     'improvements to titles and content, and the store owner approves them before '
                     'publishing. This complements customer service, because a clear description reduces '
                     'repeated questions in the first place.',
                     'Following up with interested customers after the first question is also an opportunity '
                     'that needs no extra budget, only clear organization: who asked, about what, and when '
                     'was the last contact?']},
              {'h': 'After the trial: what is the decision?',
               'p': ['After the three days, the store owner has a clear comparison between the baseline and '
                     'the trial result. If the difference in the chosen measure is tangible, the owner can '
                     'choose the official plan that suits the store. If the difference is not clear, the '
                     'owner reviews the reason with the Al Narjis team: was the chosen task suitable, was '
                     'the measure right, and was the data enough? The decision is then based on a result, '
                     'not an impression.']},
              {'h': 'Summary',
               'p': ['Customers in Saudi Arabia are highly connected, a large share of them shop online, and '
                     'the number of e-commerce stores is growing. The difference between one store and '
                     'another has become reply speed, quality of information and follow-up. Start by '
                     'measuring one week, then try a solution on one task, and compare the result.',
                     'Want to see the result in your own store? Request the 3-day free trial from the plans '
                     'page, or contact us and we will help you pick the right use case.']}],
  'faq_en': [{'q': 'Do I have to change my store platform?',
              'a': 'No. The start is one task, such as organizing repeated questions, regardless of how the '
                   'store is built.'},
             {'q': 'Are replies sent without my review?',
              'a': 'The default is that the store owner reviews and approves, especially at the start, to '
                   'make sure the style and information are correct.'},
             {'q': 'What is the most important measure?',
              'a': 'Usually the average reply time to customer questions, and the number of questions '
                   'resolved in the first reply. But every store chooses the measure that matters to it.'},
             {'q': 'Is there a discount?',
              'a': 'No. Prices are the official plan prices, and the 3-day free trial is the approved offer '
                   'for trying one use case.'}],
  'links_ar': [{'href': '/pricing', 'label': 'الباقات وطلب التجربة المجانية 3 أيام'},
               {'href': '/contact', 'label': 'تواصل معنا'},
               {'href': '/consult', 'label': 'اسأل المستشار الذكي'}],
  'links_en': [{'href': '/pricing', 'label': 'Plans and the 3-day free trial request'},
               {'href': '/contact', 'label': 'Contact us'},
               {'href': '/consult', 'label': 'Ask the Smart Consultant'}]},
 {'slug': 'clinic-admin-inquiries-appointments',
  'title_ar': 'العيادات والمجمعات الطبية: كيف تنظم الاستفسارات الإدارية والمواعيد بدون ما يتأثر وقت الفريق؟',
  'title_en': 'Clinics and Medical Centers: How to Organize Administrative Inquiries and Appointments '
              "Without Taking the Team's Time",
  'desc_ar': 'أرقام منشورة عن المنشآت الصحية في السعودية، وكيف تنظم العيادة الاستفسارات الإدارية والمواعيد '
             'مع بقاء القرار الطبي للطبيب.',
  'desc_en': 'Published figures on Saudi healthcare facilities, and how clinics organize administrative '
             'inquiries and appointments while doctors keep medical decisions.',
  'category_ar': 'دليل العيادات',
  'category_en': 'Clinics Guide',
  'date': '2026-12-30',
  'reading_minutes': 6,
  'keywords': ['الذكاء الاصطناعي للعيادات', 'تنظيم مواعيد العيادات', 'استفسارات العيادة', 'عيادات الرياض'],
  'body_ar': [{'h': 'مقدمة',
               'p': ['العيادة أو المجمع الطبي مكان عمله الأساسي رعاية المراجعين. لكن جزء كبير من وقت '
                     'الاستقبال يروح في أمور إدارية: أسئلة عن المواعيد، الموقع، أوقات الدوام، الخدمات '
                     'المتوفرة، وتأكيد الحجوزات أو تعديلها. هذا المقال يستعرض أرقامًا منشورة عن حجم القطاع '
                     'الصحي في المملكة، ثم يناقش الجانب الإداري فقط من عمل العيادات، مع التأكيد على أن أي '
                     'أداة تقنية لا تحل محل القرار الطبي.']},
              {'h': 'حجم القطاع بالأرقام',
               'p': ['بحسب نشرة «إحصاءات المنشآت والقوى العاملة الصحية 2024م» الصادرة عن الهيئة العامة '
                     'للإحصاء، بلغ إجمالي عدد المستشفيات في المملكة 516 مستشفى، وبلغ عدد مراكز الرعاية '
                     'الصحية الأولية والمجمعات الطبية 5,779 مركزًا ومجمعًا طبيًا.',
                     'المصدر: الهيئة العامة للإحصاء، نشرة إحصاءات المنشآت والقوى العاملة الصحية 2024م.',
                     'هذا العدد يشمل القطاعين الحكومي والخاص. وفي جداول الهيئة التفصيلية يظهر مثلًا أن منطقة '
                     'الرياض فيها 1,171 من مراكز الرعاية الصحية الأولية والمجمعات الطبية في القطاع الخاص، '
                     'مقابل 404 في القطاع الحكومي. هذا يدل على وجود عدد كبير من المنشآت الصحية الخاصة اللي '
                     'تتنافس على خدمة المراجعين.']},
              {'h': 'المراجع متعود على الخدمات الرقمية',
               'p': ['بحسب تقرير «إنترنت السعودية 2025» الصادر عن هيئة الاتصالات والفضاء والتقنية، كما نقلته '
                     'صحيفة عكاظ، بلغت نسبة انتشار استخدام الإنترنت 99.6%، ويستخدم 96% من السكان الخدمات '
                     'الحكومية الإلكترونية. المراجع اللي ينجز معاملاته الحكومية والبنكية إلكترونيًا يتوقع '
                     'نفس السهولة لما يتواصل مع عيادته.']},
              {'h': 'الجانب الإداري في العيادة',
               'p': ['المهام الإدارية اللي تتكرر في الاستقبال غالبًا تشمل:'],
               'ul': ['الاستفسار عن مواعيد الأطباء وأوقات الدوام.',
                      'حجز موعد أو تعديله أو إلغاؤه.',
                      'السؤال عن الموقع وطريقة الوصول.',
                      'السؤال عن الخدمات المتوفرة وطريقة الحجز.',
                      'التذكير بالموعد قبل وقته.'],
               'after': ['هذي مهام تنظيمية، وما فيها تشخيص ولا توصية علاجية. وهي اللي يمكن ترتيبها بأدوات '
                         'تنظيم ومتابعة، بينما يبقى كل ما يخص الحالة الصحية للطبيب والمختص فقط.']},
              {'h': 'حدود مهمة',
               'p': ['أي استخدام للذكاء الاصطناعي في العيادة لازم يلتزم بحدود واضحة:'],
               'ul': ['لا يقدم تشخيصًا ولا نصيحة طبية.',
                      'لا يتعامل مع بيانات صحية حساسة في مرحلة التجربة؛ نبدأ ببيانات تجريبية أو غير حساسة.',
                      'الاستفسارات الطبية تحوّل للطبيب أو المختص.',
                      'صاحب العيادة يراجع ويوافق قبل أي تشغيل فعلي.']},
              {'h': 'كيف تقيس العيادة وضعها الإداري؟',
               'p': ['لمدة أسبوع، يسجل الاستقبال:'],
               'ul': ['عدد الاتصالات والرسائل الإدارية اليومية.',
                      'عدد المواعيد اللي تم تعديلها أو إلغاؤها.',
                      'متوسط وقت الرد على الاستفسار الإداري.',
                      'أكثر ثلاثة أسئلة تتكرر.'],
               'after': ['بعدها يكون عند العيادة خط أساس واضح تقارن فيه أي تجربة.']},
              {'h': 'كيف تساعد وكلاء النرجس؟',
               'p': ['الرئيس التنفيذي الافتراضي في النرجس يسمع احتياج العيادة ويقترح الفريق المناسب، مثل:'],
               'ul': ['موظف خدمة العملاء: يرتب الاستفسارات الإدارية ويجهز الردود للمراجعة.',
                      'مدير إدارة الوقت: يساعد في تنظيم المواعيد والتذكير بها.',
                      'مدير علاقات العملاء: يتابع المراجعين اللي يحتاجون رجعة.',
                      'مستشار القانون والخصوصية وخبير الأمن والامتثال: يساعدون في مراجعة ضوابط البيانات قبل '
                      'التشغيل.']},
              {'h': 'التجربة المجانية 3 أيام للعيادة',
               'p': ['التجربة تكون على حالة استخدام إدارية وحدة، مثل تنظيم أسئلة المواعيد. نقيس الوضع قبل '
                     'التجربة، ونشغلها 3 أيام ببيانات تجريبية أو غير حساسة، ثم نقارن النتيجة. بعدها تقرر '
                     'العيادة الاشتراك في الباقة الرسمية المناسبة: البداية 399 ريال، النمو 790 ريال، الشركات '
                     '1,490 ريال شهريًا.']},
              {'h': 'تنظيم العمل بين الاستقبال والوكيل',
               'p': ['الطريقة المقترحة بسيطة: الاستقبال يحدد الأسئلة الإدارية المتكررة، ويتم تجهيز ردود '
                     'منظمة لها، ثم يراجعها المسؤول في العيادة ويعتمدها. كذا يبقى التحكم عند العيادة، '
                     'ويستفيد الفريق من وقت أقل في تكرار نفس الردود.']},
              {'h': 'تجربة المراجع تبدأ من أول تواصل',
               'p': ['المراجع يكوّن انطباع عن العيادة من أول اتصال أو رسالة. إذا كان الرد على سؤال إداري '
                     'بسيط يتأخر، ممكن يحس إن التجربة كلها بطيئة، حتى لو كانت الرعاية الطبية ممتازة. لذلك '
                     'ترتيب الاستفسارات الإدارية جزء من جودة الخدمة، ويساعد الاستقبال يعطي اهتمام أكبر '
                     'للمراجع الموجود في العيادة.',
                     'ومن المهم كمان إن الردود الإدارية تكون موحدة وواضحة: نفس المعلومة عن أوقات الدوام '
                     'والموقع وطريقة الحجز، بدون اختلاف من موظف لآخر.']},
              {'h': 'بعد التجربة: وش القرار؟',
               'p': ['بعد الأيام الثلاثة، تقارن العيادة المؤشر الإداري اللي حددته قبل التجربة وبعدها. إذا '
                     'كانت النتيجة ملموسة، تختار الباقة الرسمية المناسبة. وإذا ما كانت كذلك، تتم مراجعة '
                     'الحالة المختارة وطريقة القياس قبل أي قرار. وفي كل الأحوال، تبقى حدود العمل واضحة: '
                     'التنظيم للإدارة، والقرار الطبي للطبيب.']},
              {'h': 'خلاصة',
               'p': ['القطاع الصحي الخاص في المملكة كبير، والمراجع متعود على الخدمات الرقمية. تنظيم '
                     'الاستفسارات الإدارية والمواعيد يخفف الضغط عن الاستقبال ويخلي وقته للمراجع اللي قدامه، '
                     'بشرط واضح: التقنية تنظم الإدارة، والقرار الطبي يبقى للطبيب.',
                     'تبي تشوف النتيجة على نشاطك؟ اطلب التجربة المجانية 3 أيام من صفحة الباقات، أو تواصل '
                     'معنا ونحدد معك حالة الاستخدام المناسبة.']}],
  'faq': [{'q': 'هل الوكيل يرد على الأسئلة الطبية؟',
           'a': 'لا. الاستفسارات الطبية تحوّل للطبيب أو المختص، والوكيل يقتصر على الجانب الإداري مثل '
                'المواعيد وأوقات الدوام والموقع.'},
          {'q': 'هل نستخدم بيانات المراجعين في التجربة؟',
           'a': 'لا. التجربة تبدأ ببيانات تجريبية أو غير حساسة، وأي استخدام لاحق لبيانات حقيقية يحتاج موافقة '
                'وضوابط موثقة.'},
          {'q': 'كيف نعرف إن التجربة أفادت الاستقبال؟',
           'a': 'بمقارنة مؤشر إداري واضح قبل وبعد، مثل متوسط وقت الرد على الاستفسار الإداري أو عدد المواعيد '
                'اللي تم تنظيمها.'},
          {'q': 'هل يناسب المجمعات الصغيرة؟',
           'a': 'التجربة على حالة وحدة تناسب أي حجم، لأن الهدف هو قياس مهمة محددة وليس تغيير نظام العيادة '
                'كامل.'}],
  'body_en': [{'h': 'Introduction',
               'p': ['A clinic or medical center exists mainly to care for patients. But a large part of '
                     'reception time goes to administrative matters: questions about appointments, location, '
                     'working hours, available services, and confirming or changing bookings. This article '
                     'reviews published figures on the size of the health sector in the Kingdom, then '
                     'discusses only the administrative side of clinic work, stressing that no technical '
                     'tool replaces the medical decision.']},
              {'h': 'The sector in figures',
               'p': ['According to the Healthcare Establishments and Workforce Statistics 2024 bulletin '
                     'issued by the General Authority for Statistics, the total number of hospitals in the '
                     'Kingdom was 516, and the number of primary healthcare centers and medical complexes '
                     'was 5,779.',
                     'Source: General Authority for Statistics, Healthcare Establishments and Workforce '
                     'Statistics 2024.',
                     "This number includes the public and private sectors. In the authority's detailed "
                     'tables, for example, the Riyadh region has 1,171 private-sector primary healthcare '
                     'centers and medical complexes, compared with 404 in the public sector. This shows a '
                     'large number of private health facilities competing to serve patients.']},
              {'h': 'Patients are used to digital services',
               'p': ['According to the Saudi Internet 2025 report issued by the Communications, Space and '
                     'Technology Commission, as reported by Okaz newspaper, internet penetration reached '
                     '99.6%, and 96% of the population use e-government services. A patient who completes '
                     'government and banking transactions online expects the same ease when contacting the '
                     'clinic.',
                     'Source: Okaz newspaper.']},
              {'h': 'The administrative side of the clinic',
               'p': ['Administrative tasks that repeat at reception often include:'],
               'ul': ["Asking about doctors' schedules and working hours.",
                      'Booking, changing or cancelling an appointment.',
                      'Asking about the location and how to get there.',
                      'Asking about available services and how to book.',
                      'Reminding the patient of the appointment before its time.'],
               'after': ['These are organizational tasks, with no diagnosis and no treatment recommendation. '
                         'They can be organized with follow-up tools, while everything related to the health '
                         'condition stays with the doctor and the specialist only.']},
              {'h': 'Important limits',
               'p': ['Any use of AI in a clinic must follow clear limits:'],
               'ul': ['It gives no diagnosis and no medical advice.',
                      'It does not handle sensitive health data during the trial; we start with test or '
                      'non-sensitive data.',
                      'Medical inquiries are passed to the doctor or specialist.',
                      'The clinic owner reviews and approves before any real operation.']},
              {'h': 'How can a clinic measure its administrative situation?',
               'p': ['For one week, reception records:'],
               'ul': ['The number of daily administrative calls and messages.',
                      'The number of appointments changed or cancelled.',
                      'The average reply time to an administrative inquiry.',
                      'The three most repeated questions.'],
               'after': ['After that, the clinic has a clear baseline to compare any trial against.']},
              {'h': 'How do Al Narjis agents help?',
               'p': ["The virtual CEO at Al Narjis listens to the clinic's need and suggests the right team, "
                     'such as:'],
               'ul': ['The customer service agent organizes administrative inquiries and prepares replies '
                      'for review.',
                      'The time management manager helps organize appointments and reminders.',
                      'The customer relationship manager follows up with patients who need a call back.',
                      'The legal and privacy advisor and the security and compliance expert help review data '
                      'controls before operation.']},
              {'h': 'The 3-day free trial for clinics',
               'p': ['The trial covers one administrative use case, such as organizing appointment '
                     'questions. We measure the situation before the trial, run it for 3 days with test or '
                     'non-sensitive data, then compare the result. After that, the clinic decides whether to '
                     'subscribe to the suitable official plan: Start 399 SAR, Growth 790 SAR, or Companies '
                     '1,490 SAR per month.']},
              {'h': 'Organizing work between reception and the agent',
               'p': ['The suggested method is simple: reception identifies the repeated administrative '
                     'questions, organized replies are prepared for them, then the responsible person at the '
                     'clinic reviews and approves them. Control stays with the clinic, and the team spends '
                     'less time repeating the same replies.']},
              {'h': 'The patient experience starts with the first contact',
               'p': ['A patient forms an impression of the clinic from the first call or message. If the '
                     'reply to a simple administrative question is delayed, the patient may feel the whole '
                     'experience is slow, even if the medical care is excellent. So organizing '
                     'administrative inquiries is part of service quality, and it helps reception give more '
                     'attention to the patient who is in the clinic.',
                     'It is also important that administrative replies are consistent and clear: the same '
                     'information about working hours, location and booking, without differences from one '
                     'employee to another.']},
              {'h': 'After the trial: what is the decision?',
               'p': ['After the three days, the clinic compares the administrative measure it chose before '
                     'and after the trial. If the result is tangible, it chooses the suitable official plan. '
                     'If not, the chosen use case and the measurement method are reviewed before any '
                     'decision. In all cases, the limits stay clear: organization is for administration, and '
                     'the medical decision is for the doctor.']},
              {'h': 'Summary',
               'p': ['The private health sector in the Kingdom is large, and patients are used to digital '
                     'services. Organizing administrative inquiries and appointments eases the pressure on '
                     'reception and leaves its time for the patient in front of it, with one clear '
                     'condition: technology organizes administration, and the medical decision stays with '
                     'the doctor.',
                     'Want to see the result in your own clinic? Request the 3-day free trial from the plans '
                     'page, or contact us and we will help you pick the right administrative use case.']}],
  'faq_en': [{'q': 'Does the agent answer medical questions?',
              'a': 'No. Medical inquiries are passed to the doctor or specialist, and the agent is limited '
                   'to the administrative side such as appointments, working hours and location.'},
             {'q': 'Do we use patient data in the trial?',
              'a': 'No. The trial starts with test or non-sensitive data, and any later use of real data '
                   'needs documented consent and controls.'},
             {'q': 'How do we know the trial helped reception?',
              'a': 'By comparing a clear administrative measure before and after, such as the average reply '
                   'time to an administrative inquiry or the number of appointments organized.'},
             {'q': 'Does it suit small medical centers?',
              'a': 'A trial on one use case suits any size, because the goal is to measure a specific task, '
                   "not to change the clinic's whole system."}],
  'links_ar': [{'href': '/pricing', 'label': 'الباقات وطلب التجربة المجانية 3 أيام'},
               {'href': '/contact', 'label': 'تواصل معنا'},
               {'href': '/consult', 'label': 'اسأل المستشار الذكي'}],
  'links_en': [{'href': '/pricing', 'label': 'Plans and the 3-day free trial request'},
               {'href': '/contact', 'label': 'Contact us'},
               {'href': '/consult', 'label': 'Ask the Smart Consultant'}]},
 {'slug': 'where-to-start-automation-sme-saudi',
  'title_ar': 'من وين تبدأ الشركة الصغيرة والمتوسطة في الأتمتة؟ دليل عملي مبني على القياس',
  'title_en': 'Where Does a Small or Medium Company Start with Automation? A Practical Guide Built on '
              'Measurement',
  'desc_ar': 'أرقام منشورة عن قطاع الأعمال في السعودية وتبني الذكاء الاصطناعي، وطريقة عملية من ست خطوات تبدأ '
             'بها الشركة الصغيرة والمتوسطة الأتمتة.',
  'desc_en': 'Published figures on Saudi businesses and AI adoption, and a practical six-step way for small '
             'and medium companies to start automation with one task.',
  'category_ar': 'دليل الشركات',
  'category_en': 'Company Guide',
  'date': '2026-12-30',
  'reading_minutes': 7,
  'keywords': ['أتمتة الأعمال',
               'الشركات الصغيرة والمتوسطة',
               'أتمتة الشركات في السعودية',
               'الذكاء الاصطناعي للشركات'],
  'body_ar': [{'h': 'مقدمة',
               'p': ['أصحاب الشركات الصغيرة والمتوسطة يسمعون كثير عن الأتمتة والذكاء الاصطناعي، لكن السؤال '
                     'العملي هو: من وين أبدأ؟ هذا المقال يجمع أرقامًا منشورة عن حجم قطاع الأعمال في السعودية '
                     'وعن تبني الذكاء الاصطناعي، ثم يقدم طريقة عملية تبدأ بمهمة وحدة وقياس واضح.']},
              {'h': 'سوق كبير ومتنوع',
               'p': ['أعلنت وزارة التجارة أنه تم إصدار أكثر من 486 ألف سجل تجاري للشركات والمؤسسات خلال '
                     '2025، ليصل إجمالي السجلات القائمة إلى أكثر من 1.8 مليون سجل تجاري. كما نمت السجلات '
                     'التجارية المصدرة للشركات بنسبة 20% خلال العام.',
                     'المصدر: وزارة التجارة، 6 يناير 2026.',
                     'وقبل ذلك، نقلت وكالة الأنباء السعودية عن «مرصد منشآت» أن عدد السجلات التجارية القائمة '
                     'في المملكة بلغ 1.7 مليون سجل.',
                     'المصدر: وكالة الأنباء السعودية.']},
              {'h': 'التبني يرتفع، لكن البداية تحتاج ترتيب',
               'p': ['بحسب ما نقلته صحيفة الاقتصادية عن الهيئة العامة للإحصاء، بلغت نسبة منشآت القطاع الخاص '
                     'التي تستخدم الذكاء الاصطناعي 33.1% في 2025، مقارنة بـ27.6% في 2024. ومن أبرز مجالات '
                     'الاستخدام: خدمة العملاء، وتحليل البيانات، والتسويق، والأتمتة، ودعم اتخاذ القرار.']},
              {'h': 'ليش تبدأ الشركات بمهمة وحدة؟',
               'p': ['لما تبدأ الشركة بكل شي مرة وحدة، يصير صعب تعرف وش اللي نفع ووش اللي ما نفع. أما لما '
                     'تبدأ بمهمة وحدة، تقدر تقيسها وتقارنها وتقرر بناءً على نتيجة واضحة.']},
              {'h': 'خطوات عملية للبداية',
               'p': [],
               'ul': ['1. احصر المهام المتكررة: اكتب لمدة أسبوع كل مهمة تتكرر: الرد على العملاء، إدخال '
                      'بيانات، تجهيز عروض، متابعة مواعيد، تجميع تقارير.',
                      '2. اختر مهمة وحدة: اختر المهمة اللي تتكرر أكثر، وتاخذ وقت أكثر، ونتيجتها سهلة القياس.',
                      '3. حدد مؤشر القياس: مثلًا: متوسط زمن الرد، عدد الاستفسارات المعالجة، عدد المهام '
                      'المتأخرة، أو الوقت المصروف على المهمة يوميًا.',
                      '4. قِس قبل التجربة: سجل المؤشر قبل أي تغيير. هذا هو خط الأساس.',
                      '5. جرّب لمدة قصيرة ومحددة: التجربة تكون على نفس المهمة، وببيانات تجريبية أو غير حساسة '
                      'في البداية، وصاحب القرار يراجع النتائج.',
                      '6. قارن وقرر: بعد التجربة، قارن نفس المؤشر. إذا كانت النتيجة ملموسة، قرر الاشتراك أو '
                      'التوسع. إذا ما كانت كذلك، غيّر المهمة أو الطريقة.']},
              {'h': 'أخطاء شائعة',
               'p': [],
               'ul': ['البدء بالأداة قبل تحديد المشكلة.',
                      'عدم تحديد شخص يراجع مخرجات النظام.',
                      'توقع نتيجة بدون قياس.',
                      'إدخال بيانات حساسة قبل وضع ضوابط واضحة.',
                      'التوسع قبل التأكد من نجاح المهمة الأولى.']},
              {'h': 'وين تدخل النرجس؟',
               'p': ['في النرجس، تشرح احتياجك للرئيس التنفيذي الافتراضي، فيقترح فريق الوكلاء المناسب من بين '
                     '39 وكيل متخصص، ويوضح طريقة العمل قبل البدء. مثلًا:'],
               'ul': ['موظف خدمة العملاء للاستفسارات.',
                      'مدير المشاريع ومدير إدارة الوقت لتنظيم المهام.',
                      'محلل البيانات للتقارير.',
                      'كاتب المحتوى ومدير حسابات السوشيال ميديا للمحتوى.',
                      'حارس السياسات وبوابة الجودة لمراجعة المخرجات قبل التسليم.']},
              {'h': 'التجربة المجانية 3 أيام',
               'p': ['التجربة المجانية 3 أيام في النرجس مبنية على نفس المنطق: حالة استخدام وحدة يحددها صاحب '
                     'النشاط، وقياس قبل وبعد لنفس المؤشر، ثم بعد انتهاء الأيام الثلاثة يُعرض الاشتراك في '
                     'الباقة الرسمية المناسبة: البداية 399 ريال، النمو 790 ريال، الشركات 1,490 ريال '
                     'شهريًا.']},
              {'h': 'نموذج بسيط لتسجيل القياس',
               'p': ['جدول من أربعة أعمدة يكفي: اليوم، المهمة، قيمة المؤشر، وملاحظات. يُعبأ قبل التجربة لمدة '
                     'أسبوع كخط أساس، ثم خلال أيام التجربة الثلاثة. في النهاية تقارن المتوسط قبل وبعد. هذا '
                     'النموذج لا يحتاج أدوات معقدة، ويعطيك قرار مبني على أرقامك.']},
              {'h': 'دور المراجعة البشرية',
               'p': ['الأتمتة ما تعني إن صاحب الشركة يترك كل شي للنظام. في البداية خصوصًا، المراجعة البشرية '
                     'ضرورية عشان يتأكد صاحب القرار إن الردود والمخرجات صحيحة ومناسبة لأسلوب الشركة. ومع '
                     'الوقت، وبعد ما تثبت النتيجة، يقدر يحدد وش يحتاج مراجعة يومية ووش يكفي مراجعته بشكل '
                     'دوري.',
                     'وكذا تكون الأتمتة أداة تساعد الفريق، مو مصدر قلق. وصاحب القرار يعرف في كل وقت وش يتم، '
                     'ويقدر يعدل أو يوقف أي خطوة.']},
              {'h': 'التوسع بعد نجاح المهمة الأولى',
               'p': ['إذا نجحت المهمة الأولى وظهرت نتيجة ملموسة، تكون الخطوة التالية اختيار مهمة ثانية قريبة '
                     'منها، وتطبيق نفس الطريقة: تحديد مؤشر، قياس قبل، تجربة، ثم مقارنة. كذا تتوسع الشركة '
                     'خطوة بعد خطوة، وكل خطوة مبنية على نتيجة سابقة. وهذا يقلل المخاطرة، ويخلي الفريق يتقبل '
                     'التغيير لأنه يشوف أثره بنفسه.',
                     'ومن المهم توثيق كل تجربة بشكل مختصر: المهمة، المؤشر، القيمة قبل، القيمة بعد، '
                     'والملاحظات. هذا السجل يصير مرجع للشركة عند أي قرار لاحق.',
                     'وكذا يصير عند الشركة تصور واضح عن المهام اللي تستحق الأتمتة، والمهام اللي الأفضل تبقى '
                     'يدوية أو تحتاج مراجعة بشرية مستمرة قبل أي توسع.']},
              {'h': 'خلاصة',
               'p': ['قطاع الأعمال في السعودية كبير، وتبني الذكاء الاصطناعي فيه يرتفع. أفضل بداية للشركة '
                     'الصغيرة والمتوسطة هي مهمة وحدة، ومؤشر واضح، وقياس قبل وبعد. كذا يكون القرار مبني على '
                     'نتيجة ملموسة.',
                     'تبي تشوف النتيجة على نشاطك؟ اطلب التجربة المجانية 3 أيام من صفحة الباقات، أو تواصل '
                     'معنا ونحدد معك حالة الاستخدام المناسبة.']}],
  'faq': [{'q': 'هل الأتمتة تناسب الشركات الصغيرة؟',
           'a': 'نعم إذا بدأت بمهمة وحدة واضحة. الحجم الصغير ميزة هنا، لأن قياس مهمة وحدة يكون أسهل وأسرع.'},
          {'q': 'كم تستغرق التجربة؟', 'a': 'التجربة المجانية المعتمدة مدتها 3 أيام، على حالة استخدام وحدة.'},
          {'q': 'هل أحتاج أربط أنظمة كثيرة؟',
           'a': 'ليس في البداية. ابدأ بمهمة ما تحتاج تكاملات معقدة، وبعد نجاحها قرر الخطوات التالية.'},
          {'q': 'مين يتابع التجربة؟',
           'a': 'صاحب القرار في الشركة يراجع النتائج، والنرجس يوضح النتيجة والقيود والخطوات التالية.'}],
  'body_en': [{'h': 'Introduction',
               'p': ['Owners of small and medium companies hear a lot about automation and artificial '
                     'intelligence, but the practical question is: where do I start? This article gathers '
                     'published figures on the size of the business sector in Saudi Arabia and on AI '
                     'adoption, then offers a practical method that starts with one task and clear '
                     'measurement.']},
              {'h': 'A large and diverse market',
               'p': ['The Ministry of Commerce announced that more than 486 thousand commercial '
                     'registrations were issued for companies and establishments during 2025, bringing '
                     'active registrations to more than 1.8 million. Commercial registrations issued to '
                     'companies also grew 20% during the year.',
                     'Source: Ministry of Commerce, 6 January 2026.',
                     "Earlier, the Saudi Press Agency reported from the Monsha'at observatory that active "
                     'commercial registrations in the Kingdom reached 1.7 million.',
                     'Source: Saudi Press Agency.']},
              {'h': 'Adoption is rising, but the start needs order',
               'p': ['According to figures from the General Authority for Statistics as reported by Al '
                     'Eqtisadiah newspaper, 33.1% of private-sector businesses used AI in 2025, compared '
                     'with 27.6% in 2024. Among the main areas of use: customer service, data analysis, '
                     'marketing, automation and decision support.',
                     'Source: Al Eqtisadiah newspaper.']},
              {'h': 'Why do companies start with one task?',
               'p': ['When a company starts with everything at once, it becomes hard to know what worked and '
                     'what did not. When it starts with one task, it can measure it, compare it, and decide '
                     'based on a clear result.']},
              {'h': 'Practical steps to start',
               'p': ['Six steps:'],
               'ul': ['List repeated tasks: for one week, write down every task that repeats: replying to '
                      'customers, entering data, preparing offers, following appointments, compiling '
                      'reports.',
                      'Choose one task: choose the task that repeats most, takes the most time, and whose '
                      'result is easy to measure.',
                      'Define the measure: for example, average reply time, number of inquiries handled, '
                      'number of delayed tasks, or time spent on the task each day.',
                      'Measure before the trial: record the measure before any change. This is the baseline.',
                      'Try for a short, defined period: the trial is on the same task, with test or '
                      'non-sensitive data at first, and the decision maker reviews the results.',
                      'Compare and decide: after the trial, compare the same measure. If the result is '
                      'tangible, decide to subscribe or expand. If not, change the task or the method.']},
              {'h': 'Common mistakes',
               'p': ['Mistakes that repeat:'],
               'ul': ['Starting with the tool before defining the problem.',
                      "Not assigning a person to review the system's outputs.",
                      'Expecting a result without measurement.',
                      'Entering sensitive data before setting clear controls.',
                      'Expanding before confirming the first task succeeded.']},
              {'h': 'Where does Al Narjis fit in?',
               'p': ['At Al Narjis, you explain your need to the virtual CEO, who suggests the right team of '
                     'agents from 39 specialist agents and explains the way of working before starting. For '
                     'example:'],
               'ul': ['The customer service agent for inquiries.',
                      'The project manager and the time management manager for organizing tasks.',
                      'The data analyst for reports.',
                      'The content writer and the social media account manager for content.',
                      'The policy guardian and the quality gate for reviewing outputs before delivery.']},
              {'h': 'The 3-day free trial',
               'p': ['The 3-day free trial at Al Narjis follows the same logic: one use case chosen by the '
                     'business owner, measurement of the same indicator before and after, and after the '
                     'three days the suitable official plan is offered: Start 399 SAR, Growth 790 SAR, or '
                     'Companies 1,490 SAR per month.']},
              {'h': 'A simple template for recording measurement',
               'p': ['A table of four columns is enough: day, task, measure value, and notes. It is filled '
                     'for one week before the trial as a baseline, then during the three trial days. At the '
                     'end, compare the average before and after. This template needs no complex tools, and '
                     'gives you a decision based on your own numbers.']},
              {'h': 'The role of human review',
               'p': ['Automation does not mean the owner leaves everything to the system. Especially at the '
                     'start, human review is necessary so the decision maker can confirm that replies and '
                     "outputs are correct and suit the company's style. Over time, after the result is "
                     'proven, the owner can decide what needs daily review and what can be reviewed '
                     'periodically.',
                     'This way automation becomes a tool that helps the team, not a source of worry. The '
                     'decision maker knows what is happening at all times, and can adjust or stop any '
                     'step.']},
              {'h': 'Expanding after the first task succeeds',
               'p': ['If the first task succeeds and a tangible result appears, the next step is to choose a '
                     'second, nearby task and apply the same method: define a measure, measure before, try, '
                     'then compare. The company expands step by step, and each step is built on a previous '
                     'result. This reduces risk and helps the team accept change because they see its effect '
                     'themselves.',
                     'It is important to document each trial briefly: the task, the measure, the value '
                     'before, the value after, and notes. This record becomes a reference for the company in '
                     'any later decision.',
                     'The company then has a clear picture of the tasks worth automating, and the tasks '
                     'better kept manual or under continuous human review before any expansion.']},
              {'h': 'Summary',
               'p': ['The business sector in Saudi Arabia is large, and AI adoption in it is rising. The '
                     'best start for a small or medium company is one task, a clear measure, and measurement '
                     'before and after. This way the decision is built on a tangible result.',
                     'Want to see the result in your own company? Request the 3-day free trial from the '
                     'plans page, or contact us and we will help you pick the right first task.']}],
  'faq_en': [{'q': 'Does automation suit small companies?',
              'a': 'Yes, if it starts with one clear task. Small size is an advantage here, because '
                   'measuring one task is easier and faster.'},
             {'q': 'How long does the trial take?',
              'a': 'The approved free trial lasts 3 days, on one use case.'},
             {'q': 'Do I need to connect many systems?',
              'a': 'Not at the start. Start with a task that does not need complex integrations, and decide '
                   'the next steps after it succeeds.'},
             {'q': 'Who follows the trial?',
              'a': 'The decision maker in the company reviews the results, and Al Narjis explains the '
                   'result, the limits and the next steps.'}],
  'links_ar': [{'href': '/pricing', 'label': 'الباقات وطلب التجربة المجانية 3 أيام'},
               {'href': '/contact', 'label': 'تواصل معنا'},
               {'href': '/consult', 'label': 'اسأل المستشار الذكي'}],
  'links_en': [{'href': '/pricing', 'label': 'Plans and the 3-day free trial request'},
               {'href': '/contact', 'label': 'Contact us'},
               {'href': '/consult', 'label': 'Ask the Smart Consultant'}]}]

SERVICE_LINKS: dict[str, list[dict]] = {'ai-adoption-saudi-private-sector': [{'slug': 'automation',
                                       'bridge_ar': 'إن كانت مهمتك الأولى إجراءً داخليًا يتكرر، فصفحة أتمتة '
                                                    'الأعمال تشرح كيف نحوّلها إلى سير واضح يبقى القرار فيه '
                                                    'عند فريقك.',
                                       'bridge_en': 'If your first task is an internal procedure that '
                                                    'repeats, the business automation page explains how we '
                                                    'turn it into a clear workflow where the decision stays '
                                                    'with your team.'},
                                      {'slug': 'chatbots',
                                       'bridge_ar': 'إذا كانت مهمتك الأولى الرد على أسئلة العملاء، فصفحة '
                                                    'بوتات المحادثة تشرح كيف نبني بوتًا يجيب بالعربية من نص '
                                                    'معتمد.',
                                       'bridge_en': 'If your first task is answering customer questions, the '
                                                    'chatbots page explains how we build a bot that answers '
                                                    'in Arabic from approved text.'}],
 'online-stores-saudi-customer-questions': [{'slug': 'chatbots',
                                             'bridge_ar': 'صفحة بوتات المحادثة تشرح كيف نجهّز ردودًا على '
                                                          'أسئلة المتجر المتكررة من نص يعتمده صاحب المتجر.',
                                             'bridge_en': 'The chatbots page explains how we prepare replies '
                                                          'to repeated store questions from text the store '
                                                          'owner approves.'},
                                            {'slug': 'content-writing',
                                             'bridge_ar': 'صفحة كتابة المحتوى تشرح كيف نكتب أوصاف منتجات '
                                                          'واضحة بأسلوب متجرك، وتراجعها قبل النشر.',
                                             'bridge_en': 'The content writing page explains how we write '
                                                          "clear product descriptions in your store's style, "
                                                          'for your review before publishing.'}],
 'clinic-admin-inquiries-appointments': [{'slug': 'chatbots',
                                          'bridge_ar': 'صفحة بوتات المحادثة تشرح كيف نجهّز ردودًا إدارية '
                                                       'منظمة عن المواعيد والدوام والموقع، دون أي نصيحة '
                                                       'طبية.',
                                          'bridge_en': 'The chatbots page explains how we prepare organized '
                                                       'administrative replies about appointments, hours and '
                                                       'location, with no medical advice.'},
                                         {'slug': 'automation',
                                          'bridge_ar': 'صفحة أتمتة الأعمال تشرح كيف نرتب التذكير بالمواعيد '
                                                       'ومتابعة الاستفسارات الإدارية كسير عمل واضح.',
                                          'bridge_en': 'The business automation page explains how we '
                                                       'organize appointment reminders and administrative '
                                                       'follow-up as a clear workflow.'}],
 'where-to-start-automation-sme-saudi': [{'slug': 'automation',
                                          'bridge_ar': 'صفحة أتمتة الأعمال تشرح كيف نحوّل المهمة المتكررة '
                                                       'إلى سير واضح مع مراجعة بشرية قبل أي تسليم.',
                                          'bridge_en': 'The business automation page explains how we turn a '
                                                       'repeated task into a clear workflow with human '
                                                       'review before delivery.'},
                                         {'slug': 'chatbots',
                                          'bridge_ar': 'إذا كانت مهمتك الأولى استفسارات العملاء، فصفحة بوتات '
                                                       'المحادثة تشرح كيف نبدأ بها.',
                                          'bridge_en': 'If your first task is customer inquiries, the '
                                                       'chatbots page explains how we start with it.'}]}
