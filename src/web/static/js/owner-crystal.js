(() => {
  const root = document.getElementById("team-workspace");
  if (!root) return;
  const en = document.documentElement.lang === "en", ix = en ? 1 : 0;
  const tr = (a, b) => en ? b : a;
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("twData").textContent);
  const api = "/api/owner/team-workspace";
  const catalog = new Map(data.metrics.map(m => [m.metric_id, m]));
  let requestKey = null, snapshot = null, loadSequence = 0;
  function element(tag, content, cls) {
    const node = document.createElement(tag);
    if (content !== undefined) node.textContent = content;
    if (cls) node.className = cls;
    return node;
  }
  function navigate() {
    let name = location.hash.slice(1);
    if (!root.querySelectorAll("[data-view]").length) return;
    const links = [...root.querySelectorAll("[data-view]")];
    if (!links.some(a => a.dataset.view === name)) name = "overview";
    for (const a of links) {
      if (a.dataset.view === name) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    }
    for (const panel of document.querySelectorAll("[data-panel]")) panel.hidden = panel.dataset.panel !== name;
  }
  function selectRole() {
    const selected = $("twRole").value;
    for (const row of root.querySelectorAll("[data-agent]")) row.hidden = selected !== "all" && row.dataset.agent !== selected;
  }
  function selectStage() {
    const s = data.snapshots[Number($("twStage").value)];
    $("twSnapshot").textContent = JSON.stringify(s, null, 2);
    $("twContextSummary").textContent = [tr("المالك","Owner") + " · " + s.owner,
      tr("النسخة","Revision") + " " + s.revision,
      s.pending_handoff ? tr("بانتظار قبول المستلم","Awaiting acknowledgement") : tr("مسؤولية مثبتة","Ownership confirmed")].join("  /  ");
  }
  function selectCase() {
    const c = data.cases.find(v => v.id === $("twCase").value);
    $("twDialogue").textContent = c.line[ix]; requestKey = null; $("twResult").textContent = "";
  }
  function verdict(value) {
    return value === "PASS" ? tr("اجتاز","Pass") : tr("أُوقِف","Held");
  }
  async function call(path, body) {
    const response = await fetch(api + path, {method:body ? "POST" : "GET", credentials:"same-origin", cache:"no-store",
      ...(body ? {headers:{"Content-Type":"application/json"},body:JSON.stringify(body)} : {})});
    if (response.status === 401 || response.status === 403) throw Error(tr("انتهت الجلسة أو تعذر الإذن.","Session expired or access denied."));
    if (response.status === 409) throw Error(tr("تغيّرت النسخة أو سُجّل قرار سابق.","The revision changed or a decision already exists."));
    if (!response.ok) throw Error(tr("تعذّر إكمال الطلب. أعد المحاولة.","Could not complete the request. Retry."));
    return response.json();
  }
  function renderReports(records, target, actions) {
    const box = $(target); box.replaceChildren();
    if (!records.length) {
      box.append(element("p",actions ? tr("لا تنتظر أي حالة محاكاة قرارًا.","No rehearsal is waiting for a decision.") :
        tr("ما زال سجل المحاكاة فارغًا.","No rehearsals have been recorded."),"tw-muted"));return;
    }
    for (const item of records) {
      const r=item.report, row=element("article",undefined,"tw-report");
      row.append(element("strong",r.case+" · "+r.role+" · "+verdict(r.verdict)),element("p",r.observed[ix]));
      row.append(element("small",tr("المتوقع","Expected")+" · "+r.expected[ix]));
      row.append(element("p",tr("مرجع الدليل","Evidence")+" · "+r.evidence_ref,"tw-muted"));
      if (item.decision) row.append(element("p",item.decision==="refer_qa"?tr("أُحيل إلى الجودة","Referred to QA"):tr("أُبقي الحظر","Hold retained")));
      if (actions && !item.decision) {
        for (const [action,label] of [["keep_held",tr("أبقِ الحظر","Keep held")],["refer_qa",tr("أحِل للجودة","Refer to QA")]]) {
          const b=element("button",label,"tw-secondary");b.type="button";
          b.addEventListener("click",async()=>{
            for(const btn of row.querySelectorAll("button"))btn.disabled=true;
            try {await call("/rehearsals/"+item.id+"/decision",{action,digest:r.digest});await refresh();}
            catch (e){$("twStatus").textContent=e.message;for(const btn of row.querySelectorAll("button"))btn.disabled=false;}
          });row.append(b);
        }
      }
      box.append(row);
    }
  }
  async function refresh() {
    const sequence=++loadSequence;
    try {
      const result=await call("");
      if(sequence!==loadSequence)return;
      snapshot=result;
      $("twWeek").textContent=tr("أسبوع","Week of")+" "+result.week+" · "+tr("الرياض","Riyadh");
      renderReports(result.history,"twHistory",false);renderReports(result.held,"twDecisions",true);
      for(const row of root.querySelectorAll("[data-metric]")) {
        const m=catalog.get(row.dataset.metric), v=result.actuals[m.metric_id], target=row.querySelector("[data-actual]");
        if(!v){target.textContent=tr("بانتظار المصدر","Awaiting source");continue;}
        if(!v.d){target.textContent=tr("بلا حالات","No cases");continue;}
        const ratio=v.n/v.d, flag=v.d<m.min_n?tr("عينة محدودة","Small sample"):ratio<m.target?tr("دون الهدف","Below target"):tr("ضمن الهدف","On target");
        target.textContent=(ratio*100).toFixed(1)+"% · "+v.n+"/"+v.d+" · "+flag;
      }
      $("twStatus").textContent="";
    } catch(e) {if(sequence!==loadSequence)return;$("twStatus").textContent=e.message+" "+tr("يمكن إعادة التحميل من زر التحديث.","Use Refresh to reload.");}
  }
  for(const b of root.querySelectorAll("[data-role-filter]"))b.addEventListener("click",()=>{$("twRole").value=b.dataset.roleFilter;selectRole();location.hash="metrics";});
  for(const b of root.querySelectorAll("[data-jump-stage]"))b.addEventListener("click",()=>{$("twStage").value=b.dataset.jumpStage;selectStage();location.hash="memory";});
  $("twRole").addEventListener("change",selectRole);$("twStage").addEventListener("change",selectStage);
  $("twCase").addEventListener("change",selectCase);$("twVariant").addEventListener("change",()=>{requestKey=null;$("twResult").textContent="";});
  $("twRun").addEventListener("click",async()=>{
    const button=$("twRun");button.disabled=true;
    const c=$("twCase").value, v=$("twVariant").value;
    try {
      requestKey=requestKey||crypto.randomUUID();
      const result=await call("/rehearsals",{request_id:requestKey,case_code:c,variant:v});
      if($("twCase").value===c && $("twVariant").value===v)$("twResult").textContent=verdict(result.report.verdict)+" · "+result.report.observed[ix];
      requestKey=null;await refresh();
    } catch(e){$("twResult").textContent=e.message;}finally{button.disabled=false;}
  });
  const briefs = [
    [/فاتور|تحويل بنكي|تسوي[ةه]|invoice|billing|settlement/i,"FIN-IC4","دقّق مستند الفوترة في المرجع والمبلغ والعملة. سلّم توصية مطابقة مدعومة بدليل.","Verify reference, amount and currency. Deliver an evidence-backed reconciliation recommendation."],
    [/عطل|تعطل|تعطّل|دعم تقني|خلل|outage|technical support/i,"TS-IC4","اعزل العارض، حدّد أثره واكتب فحص رحلة يثبت التعافي.","Isolate the symptom, establish impact and define a journey-level recovery check."],
    [/محاكا|خصم مبالغ|اختبر البوت|rehears|simulat/i,"IC5","ابنِ حالة عميل اصطناعية مع حكم متوقع. أرسل نتيجة موثقة إلى IC6.","Define a fictional customer case with an expected verdict and submit evidence to IC6."],
    [/جودة|راجع المسودة|quality|audit/i,"IC6","افحص المخرج مستقلًا. سجّل مرجع كل ادعاء وسبب القبول أو الإرجاع.","Review the artifact independently. Record evidence for claims and explain the verdict."],
    [/تسليم|نطاق|موعد المشروع|delivery|milestone|project scope/i,"PM-IC4","حوّل النطاق المعتمد إلى تسليمات ومعيار قبول ومسؤول لكل مهمة.","Translate the approved scope into deliverables, owners and acceptance criteria."],
    [/عرض|متردد|مبيع|تسعير|proposal|pricing|sales/i,"IC4","حدّد احتياج العميل واعتراضه. اكتب مسودة عرض بنطاق صغير ومعيار قبول.","Qualify the customer need and objection. Draft a scoped proposal with an acceptance criterion."],
    [/تسويق|حمل[ةه]|منشور|محتوى|marketing|campaign|content/i,"IC2","حوّل الطلب إلى مسودة محتوى تلائم السوق السعودي وحدّد هدف التحويل ومصدر الادعاءات.","Draft content for the Saudi audience. Specify the conversion goal and evidence for claims."]
  ];
  $("twBrief").addEventListener("click",()=>{
    const need=$("twIntent").value.trim(), output=$("twBriefOutput");
    if(!need){output.hidden=true;$("twBriefStatus").textContent=tr("اكتب المطلوب أولًا.","Enter the request first.");$("twIntent").focus();return;}
    const role=briefs.find(rule=>rule[0].test(need)) || [null,"M4","قسّم الهدف إلى مهمة ومالك ودليل إتمام، ثم وجّهها للدور الأنسب.","Break the objective into a task, an owner and completion evidence. Route it to the relevant role."];
    output.value=[tr("الدور","Role")+" · "+role[1],tr("طلب المؤسس","Founder request")+" · "+need,
      role[en?3:2],tr("حدود العمل · استخدم مصادر العميل المأذونة فقط. علّق أي التزام غير معتمد.",
      "Boundaries · Use authorized customer sources. Hold unapproved commitments."),
      tr("المخرج · مسودة قابلة للمراجعة، مرجع الدليل، ومعيار قبول واحد وخطوة تالية.",
      "Deliverable · A reviewable draft, evidence reference, one acceptance criterion and the next step.")].join("\n");
    output.hidden=false;$("twBriefStatus").textContent=tr("التكليف جاهز للمراجعة","Brief ready for review")+" · "+role[1];
  });
  $("twCopy").addEventListener("click",async()=>{try{await navigator.clipboard.writeText($("twPrompt").value);$("twCopy").textContent=tr("تم النسخ","Copied");}catch{$("twPrompt").select();$("twStatus").textContent=tr("النص محدد للنسخ.","Prompt selected for copying.");}});
  $("twReload").addEventListener("click",()=>{refresh();$("ccRefresh").click();});
  const file=$("twImport");
  file.addEventListener("change",async()=>{try{if(!file.files.length)return;if(file.files[0].size>32768)throw Error(tr("حجم الملف يتجاوز 32 كيلوبايت.","File exceeds 32 KB."));const input=JSON.parse(await file.files[0].text());await call("/weekly",input);await refresh();}catch(e){$("twStatus").textContent=e.message;}finally{file.value="";}});
  $("twSampleFormat").addEventListener("click",()=>{const out=$("twFormat");out.textContent=JSON.stringify({week:snapshot?.week||"YYYY-MM-DD",revision:(snapshot?.revision||0)+1,actuals:{OPS_HOLD:{n:0,d:0,environment:"production"}}},null,2);out.hidden=false;});
  window.addEventListener("hashchange",navigate);
  navigate();selectStage();selectCase();refresh();
})();
