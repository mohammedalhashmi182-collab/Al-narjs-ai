(() => {
  const desk = document.querySelector("#my-team-desk");
  if (!desk) return;
  const api = "/api/owner/team-workspace";
  const en = document.documentElement.lang === "en";
  const t = (ar, latin) => en ? latin : ar;
  const get = id => document.getElementById(id);
  const tag = (name, value) => { const node = document.createElement(name); node.textContent = value; return node; };
  const labels = {completed:t("مكتملة","Completed"),blocked:t("تحتاج تدخلاً","Needs attention"),
    waiting:t("بانتظار العميل","Waiting for customer"),queued:t("في الطابور","Queued"),
    active:t("قيد المتابعة","Active"),achieved:t("تحقّق الهدف","Target reached"),expired:t("انتهت المدة","Period ended")};
  async function call(path, body) {
    const opts = {credentials:"same-origin",cache:"no-store"};
    if(body) Object.assign(opts,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    const res = await fetch(api+path,opts);
    if(!res.ok) throw Error(res.status===401 ? t("انتهت جلسة المالك.","Owner session expired.") :
      t("تعذر إكمال الطلب. راجع البيانات وأعد المحاولة.","Request failed. Check the fields and retry."));
    return res.json();
  }
  const order=get("mtOrder"), goal=get("mtGoal");
  const opportunitySelect = get("mtOpportunity");
  const opportunityStates = {qualified:t("مؤهلة","Qualified"), contacted:t("تم التواصل","Contacted"),
    replied:t("وصل رد","Replied"), demo:t("عرض تجريبي","Demo"), proposal:t("عرض تجاري","Proposal"),
    won:t("فوز مسجّل","Won"), lost:t("مغلقة","Lost"), new:t("جديدة","New")};
  let lastChoices = 0;
  let loadingChoices = false;
  async function loadOpportunities() {
    if (loadingChoices || Date.now() - lastChoices < 30000) return;
    loadingChoices = true;
    try {
      const result = await fetch("/api/owner/pipeline/opportunities?for_team_order=true",
        {credentials:"same-origin", cache:"no-store"});
      if (!result.ok) throw Error();
      const {opportunities} = await result.json();
      const previous = opportunitySelect.value;
      opportunitySelect.replaceChildren(new Option(t("أمر مستقل","Standalone order"), ""),
        ...opportunities.map(row => new Option(row.title + " · " + opportunityStates[row.state], row.id)));
      if (opportunities.some(row => row.id === previous)) opportunitySelect.value = previous;
      get("mtOpportunityStatus").textContent = opportunities.length
        ? t("تظهر آخر 50 فرصة مؤهلة ومفتوحة.","Shows up to 50 recent, qualified open opportunities.")
        : t("لا توجد فرصة مؤهلة مفتوحة في السجل.","There are no qualified open opportunities on record.");
      lastChoices = Date.now();
    } catch {
      get("mtOpportunityStatus").textContent = t("تعذّر تحميل سجل الفرص. يمكنك إدخال أمر مستقل.","Could not load opportunities. You can still submit a standalone order.");
    } finally { loadingChoices = false; }
  }
  order.addEventListener("focusin", loadOpportunities);
  const caseSelect = get("mtCaseSelect");
  const fromUrl = new URL(location.href).searchParams.get("team_order");
  let caseId = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(fromUrl || "") ? fromUrl : "";
  let caseVersion = 0;
  let currentReceipt = "";
  function selectCase(id) {
    caseId = id;
    currentReceipt = "";
    caseVersion++;
    const url = new URL(location.href);
    if (id) url.searchParams.set("team_order", id);
    else url.searchParams.delete("team_order");
    url.hash = "my-team-desk";
    history.replaceState(null, "", url);
    caseSelect.value = id;
    get("mtCaseReceipt").hidden = true;
    get("mtCaseStatus").textContent = "";
  }
  caseSelect.addEventListener("change", () => { selectCase(caseSelect.value); refresh(); });
  function renderOrderChoices(orders) {
    const options = [new Option(t("اختر أمرًا","Choose an order"), "")];
    for (const item of orders) options.push(new Option(item.brief.slice(0, 75) + " · " + item.id.slice(0, 8), item.id));
    if (caseId && !orders.some(item => item.id === caseId)) options.push(new Option(caseId, caseId));
    caseSelect.replaceChildren(...options);
    caseSelect.value = caseId;
  }
  async function showReceipt() {
    if (!caseId) return;
    const version = ++caseVersion;
    try {
      const receipt = await call("/orders/" + encodeURIComponent(caseId));
      if (version !== caseVersion) return;
      const digest = JSON.stringify(receipt);
      if (currentReceipt === digest) return;
      currentReceipt = digest;
      get("mtCaseBrief").textContent = receipt.brief;
      const url = new URL(location.href);
      url.searchParams.set("team_order", receipt.case_id);
      url.hash = "my-team-desk";
      const permalink = get("mtCaseLink");
      permalink.href = url.href;
      permalink.textContent = t("رابط الأمر","Order link") + " · " + receipt.case_id;
      const source = get("mtCaseOpportunity");
      source.hidden = !receipt.opportunity;
      source.textContent = receipt.opportunity ? [t("الفرصة","Opportunity"), receipt.opportunity.title,
        opportunityStates[receipt.opportunity.state]].join(" · ") : "";
      const rows = receipt.steps.map(step => {
        const row = tag("li", [step.role, labels[step.status] || step.status, step.note].filter(Boolean).join(" · "));
        if (step.evidence) row.append(" ", tag("code", step.evidence));
        if (step.preview_id) {
          const preview = link(t("فتح المخرج المراجع","Open reviewed output"), api + "/offers/" + step.preview_id);
          preview.target = "_blank"; preview.rel = "noopener"; row.append(" ", preview);
        }
        if (step.owner_reported_sent) row.append(" · " + t("سجّل المالك الإرسال","Owner recorded sending"));
        return row;
      });
      get("mtCaseSteps").replaceChildren(...rows);
      get("mtCaseReceipt").hidden = false;
      get("mtCaseStatus").textContent = "";
    } catch (error) {
      if (version === caseVersion) {
        currentReceipt = "";
        get("mtCaseReceipt").hidden = true;
        get("mtCaseStatus").textContent = error.message;
      }
    }
  }
  function updateOrder() {
    const preview=order.elements.output.value!=="work";
    get("mtClient").hidden=!preview;order.elements.client.required=preview;
  }
  order.elements.output.addEventListener("change", updateOrder);
  updateOrder();
  function bindForm(form,path,makeBody,success) {
    let pending;
    form.addEventListener("submit",async event=>{
      event.preventDefault();
      const body=makeBody(Object.fromEntries(new FormData(form)));
      const signature=JSON.stringify(body);
      if(pending?.signature!==signature) pending={signature,id:crypto.randomUUID()};
      const button=form.querySelector("button"), status=form.querySelector("[role=status]");
      button.disabled=true;
      try {
        const response = await call(path,{...body,request_id:pending.id});
        pending=null;status.textContent=success;
        if(form===order){selectCase(response.case_id);form.reset();updateOrder();}
        await refresh();
      }catch(error){status.textContent=error.message;}finally{button.disabled=false;}
    });
  }
  bindForm(order,"/orders",v=>({...v,opportunity_id:v.opportunity_id || null,client:v.output==="work"?"":v.client}),t("استلم مدير العمليات الأمر.","Operations received your order."));
  bindForm(goal,"/goal",v=>({...v,target:Number(v.target)}),t("بدأت متابعة الهدف.","Target tracking started."));
  function link(title,href) {
    const a=tag("a",title);a.href=href;a.className="mt-link";return a;
  }
  function renderDesk(data) {
    renderOrderChoices(data.recent_orders || []);
    const g=data.goal, control=get("mtControl");
    control.hidden=!g;
    if(g){
      control.textContent=g.marketing_active?t("إيقاف التسويق مؤقتاً","Pause marketing"):t("استئناف التسويق","Resume marketing");
      control.onclick=async()=>{control.disabled=true;try{
        await call("/goal/control",{goal_id:g.id,version:g.control_version+1,active:!g.marketing_active});
        await refresh();
      }catch(e){get("mtStatus").textContent=e.message;}finally{control.disabled=false;}};
    }
    get("mtProgress").textContent=g ? [g.audience, g.metric==="paid"?t("عملاء دفعوا","Paying customers"):t("فرص مؤهلة","Qualified opportunities"),
      g.actual+" / "+g.target, g.deadline, labels[g.state],g.marketing_active?t("التسويق اليومي مستمر","Daily marketing active"):t("التسويق متوقف مؤقتاً","Marketing paused"),g.environment==="sandbox"?t("بيئة الاختبار","Sandbox"):""].filter(Boolean).join(" · ")
      : t("حدّد هدفاً لبدء تجهيز مواد التسويق اليومية.","Set a target to start preparing daily outreach.");
    const box=get("mtOutbox");
    const items=data.outbox.map(({id,artifact:a})=>{
      const article=document.createElement("article");
      article.append(tag("strong", a.kind==="presales"?a.client+" · "+a.title:a.kind==="owner_outreach"?a.audience+" · "+a.channel:
        ({support_reply:t("مسودة ردّ الدعم","Support reply"),reviewed_delivery:t("تعليمات التسليم","Delivery instructions"),scope_draft:t("عرض نطاق مبدئي","Draft scope")}[a.kind]||t("مسودة للفريق","Team draft"))));
      if(a.kind==="presales"){
        const preview=link(t("فتح العرض","Open preview"),api+"/offers/"+id);
        preview.target="_blank";preview.rel="noopener";
        article.append(preview,link(t("تنزيل نسخة للإرسال","Download to send"),api+"/offers/"+id+"?download=true"));
      }else{
        if(a.prospects?.length) article.append(tag("p",a.prospects.map(p=>p.company).join(" · ")));
        const message=a.message||a.draft;
        const body=tag("p",message);
        const copy=tag("button",t("نسخ الرسالة","Copy message"));
        copy.type="button";copy.addEventListener("click",async()=>{
          try{await navigator.clipboard.writeText(message);get("mtStatus").textContent=t("نُسخ النص.","Copied.");}
          catch{const selection=window.getSelection();const range=document.createRange();range.selectNodeContents(body);selection.removeAllRanges();selection.addRange(range);}
        });article.append(body,copy);
      }
      const sent=tag("button",t("سجّل أني أرسلته","Mark as sent by me"));
      sent.type="button";sent.addEventListener("click",async()=>{sent.disabled=true;try{await call("/outbox/"+id+"/sent",{});await refresh();}
        catch(e){get("mtStatus").textContent=e.message;sent.disabled=false;}});article.append(sent);return article;
    });
    if(!items.length) items.push(tag("p",t("لا توجد مواد بانتظار إرسالك.","No items awaiting your send.")));
    box.replaceChildren(...items);
    get("mtExceptions").replaceChildren(...(data.exceptions.length ? data.exceptions.map(x=>tag("p",x.reason)) :
      [tag("p",t("لا توجد حالات تحتاج تدخلك.","No exceptions need your attention."))]));
  }
  const readiness = get("mtReadiness");
  const reviewForm = get("mtReview");
  const reviewButton = reviewForm.querySelector("button");
  const reviewStatus = reviewForm.querySelector("[role=status]");
  const reviewLabels = {
    passed: t("اجتاز", "Passed"),
    blocked: t("متوقف", "Blocked"),
    retest: t("إعادة اختبار", "Retest")
  };
  let reviews = {};
  let loadingReviews = false;
  async function loadReviews() {
    if (loadingReviews) return;
    loadingReviews = true;
    reviewButton.disabled = true;
    try {
      const data = await call("/readiness");
      reviews = data.reviews;
      get("mtReviewEnvironment").textContent = data.environment === "production"
        ? t("سجل بيئة الإنتاج", "Production review log") : t("سجل بيئة الاختبار", "Sandbox review log");
      for (const card of readiness.querySelectorAll("[data-check]")) {
        const result = reviews[card.dataset.check];
        card.querySelector("[data-review]").textContent = result
          ? [reviewLabels[result.state], result.evidence, result.recorded_at.slice(0,10)].join(" · ")
          : t("لم تُسجّل نتيجة في هذه البيئة.", "No review recorded in this environment.");
      }
      reviewButton.disabled = false;
    } finally { loadingReviews = false; }
  }
  readiness.addEventListener("toggle", () => {
    if (readiness.open) loadReviews().catch(error => { reviewStatus.textContent = error.message; });
  });
  reviewForm.addEventListener("submit", async event => {
    event.preventDefault();
    if (reviewButton.disabled) return;
    const {gate, state, evidence} = Object.fromEntries(new FormData(reviewForm));
    if (!/^[A-Za-z0-9][A-Za-z0-9._/-]*$/.test(evidence.trim())) {
      reviewStatus.textContent = t("راجع صيغة مرجع الدليل.", "Check the evidence reference format.");
      return;
    }
    reviewButton.disabled = true;
    try {
      await call("/readiness/"+encodeURIComponent(gate), {
        state, evidence:evidence.trim(), version:(reviews[gate]?.version || 0)+1
      });
      reviewForm.elements.evidence.value = "";
      reviewStatus.textContent = t("حُفظت النتيجة مع مرجعها.", "Review and evidence saved.");
    } catch (error) { reviewStatus.textContent = error.message; }
    try { await loadReviews(); }
    catch (error) { reviewStatus.textContent = error.message; }
  });
  let revision=0, fingerprint="";
  async function refresh(){
    const seq=++revision;
    try {
      const data=await call("/desk");
      if(seq!==revision)return;
      const key=JSON.stringify(data);
      if(key!==fingerprint){renderDesk(data);fingerprint=key;}
      if (caseId) await showReceipt();
      if (seq !== revision) return;
      if (get("mtActivity").open || get("mtRegister").open) {
        const {tasks} = await call("/tasks");
        if (seq !== revision) return;
        const work = tasks.filter(task => task.mode === "automatic");
        if (get("mtActivity").open) {
          const rows = work.map(task => tag("li", [
            task.role, task.brief, labels[task.result?.status || "queued"],
            task.result?.lesson, task.result?.evidence_ref, task.result?.next_role
          ].filter(Boolean).join(" · ")));
          get("mtActivity").querySelector("ol").replaceChildren(...rows);
        }
        if (get("mtRegister").open) {
          for (const card of get("mtRegister").querySelectorAll("[data-operator]")) {
            const task = work.find(item => item.role === card.dataset.operator);
            const message = task ? [t("آخر تكليف", "Latest assignment"), labels[task.result?.status || "queued"], task.brief, task.result?.evidence_ref].filter(Boolean).join(" · ")
              : t("لا تكليف ظاهر ضمن آخر 100 مهمة.", "No assignment in the most recent 100 tasks.");
            const target = card.querySelector("[data-role-current]");
            if (target.textContent !== message) target.textContent = message;
          }
        }
      }
      if (get("mtReport").open) {
        const report = await call("/telemetry?environment=" + encodeURIComponent(data.environment));
        if (seq !== revision) return;
        get("mtReport").querySelector("ul").replaceChildren(...report.lines.map(line => tag("li",line)));
      }
    }catch(e){get("mtStatus").textContent=e.message;}
  }
  for (const id of ["mtActivity","mtRegister","mtReport"]) get(id).addEventListener("toggle", refresh);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh();});
  setInterval(()=>{if(!document.hidden)refresh();},5000);
  refresh();
})();
