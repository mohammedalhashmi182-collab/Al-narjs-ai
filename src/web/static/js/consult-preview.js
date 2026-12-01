/* An in-browser rehearsal. Changing a sample never contacts a customer or saves a real task. */
(function () {
  'use strict';

  function element(tag, text) {
    var item = document.createElement(tag);
    if (text != null) item.textContent = text;
    return item;
  }

  function button(text, action) {
    var item = element('button', text);
    item.type = 'button';
    item.addEventListener('click', action);
    return item;
  }

  function renderQuotes(host, preview, ar) {
    var days = preview.days;
    var intake = preview.stage === 'intake';
    var threshold = element('input');
    threshold.type = 'number';
    threshold.min = '1';
    threshold.max = '365';
    threshold.value = days;
    var filter = element('label', ar ? 'أظهر العروض المتأخرة منذ (أيام) ' : 'Show quotes overdue by (days) ');
    filter.appendChild(threshold);
    host.appendChild(filter);

    var all = element('input');
    all.type = 'checkbox';
    var showAll = element('label');
    showAll.append(all, document.createTextNode(ar ? ' عرض الكل' : ' Show all'));
    host.appendChild(showAll);
    var rows = element('ul');
    var status = element('p');
    status.setAttribute('role', 'status');
    host.append(rows, status);

    var samples = [days + 1, days, Math.max(0, days - 1)].map(function (age, index) {
      return { id: 'Q-' + (101 + index), age: age, assigned: index, done: false };
    });
    var owners = Array.from({ length: preview.staff }, function (_, i) { return (ar ? 'موظف ' : 'Rep ') + (i + 1); });

    function update() {
      var minimum = threshold.valueAsNumber;
      if (!threshold.validity.valid || !Number.isFinite(minimum)) return;
      var due = 0;
      samples.forEach(function (sample) {
        var overdue = !sample.done && sample.age >= minimum;
        if (overdue) due++;
        sample.row.hidden = !all.checked && !overdue;
      });
      status.textContent = ar ? 'عروض تحتاج متابعة: ' + due : 'Quotes needing follow-up: ' + due;
    }
    samples.forEach(function (sample) {
      var row = element('li');
      sample.row = row;
      var name = element('strong', (ar ? 'عرض ' : 'Quote ') + sample.id);
      var ageLabel = intake ? (ar ? 'أيام منذ الطلب' : 'Days since request') : (ar ? 'أيام منذ الإرسال' : 'Days since quote');
      var age = element('span', ageLabel + ': ' + sample.age);
      var select = element('select');
      select.setAttribute('aria-label', (ar ? 'مسؤول متابعة ' : 'Assigned rep for ') + sample.id);
      owners.forEach(function (owner) { select.appendChild(element('option', owner)); });
      select.selectedIndex = sample.assigned % owners.length;
      var action = intake ? (ar ? 'تجربة تجهيز العرض' : 'Mark quote prepared') : (ar ? 'تسجيل المتابعة' : 'Mark followed up');
      var done = button(action, function () {
        sample.done = !sample.done;
        done.textContent = sample.done ? (ar ? 'إعادة فتح' : 'Reopen') : action;
        update();
        if (row.hidden) all.focus();
      });
      row.append(name, age, select, done);
      rows.appendChild(row);
    });
    all.addEventListener('change', update);
    threshold.addEventListener('input', update);
    update();
  }

  function renderDraft(host, preview, ar) {
    host.appendChild(element('strong', preview.title));
    var edit = element('textarea');
    edit.rows = 5;
    edit.value = preview.text;
    edit.setAttribute('aria-label', ar ? 'تعديل نص العينة' : 'Edit sample text');
    var status = element('p');
    status.setAttribute('role', 'status');
    var review = button(ar ? 'مراجعة النسخة المعدّلة' : 'Review edited sample', function () {
      status.textContent = edit.value.trim() || (ar ? 'اكتب نص العينة أولًا.' : 'Enter a sample first.');
    });
    host.append(edit, review, status);
  }

  function showTeamDraft(host, text, lang) {
    var ar = lang !== 'en';
    var details = element('details');
    details.open = true;
    details.appendChild(element('summary', ar ? 'عيّنة أعدّها الفريق' : 'Sample prepared by the team'));
    renderDraft(details, { title: '', text: text }, ar);
    host.appendChild(details);
  }
  window.showConsultTeamDraft = showTeamDraft;

  window.runConsultTeam = async function (host, result, problem, signal, save) {
    var lang = result.preview.lang;
    var ar = lang !== 'en';
    var status = element('p');
    status.setAttribute('role', 'status');
    status.textContent = ar ? 'جارٍ طلب عيّنة من الفريق…' : 'Requesting a sample from the team…';
    host.appendChild(status);
    try {
      var response = await fetch('/api/ceo/team-run', {
        method: 'POST', signal: signal, headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ problem: problem, lang: lang,
          agents: result.agents.slice(0, 4).map(function (agent) { return agent.slug; }) })
      });
      if (response.status === 429) {
        status.textContent = ar ? 'بلغت حد تجارب الفريق المتاحة حاليًا. يمكنك متابعة تجربة المعاينة.' :
          'Team trial limit reached for now. You can keep using the preview.';
        return;
      }
      if (!response.ok || !response.body) throw new Error('team unavailable');
      var reader = response.body.getReader();
      var decoder = new TextDecoder();
      var buffer = '';
      while (true) {
        var chunk = await reader.read();
        if (chunk.done || signal.aborted) break;
        buffer += decoder.decode(chunk.value, { stream: true });
        var frames = buffer.split('\n\n');
        buffer = frames.pop();
        for (var frame of frames) {
          if (!frame.startsWith('data: ')) continue;
          var event = JSON.parse(frame.slice(6));
          if (event.type === 'agent_start') {
            status.textContent = (ar ? 'يعمل على طلبك الآن: ' : 'Working on your request: ') + event.name;
          }
          if (event.type === 'final' && event.text) {
            result.teamDraft = event.text;
            save();
            status.remove();
            showTeamDraft(host, event.text, lang);
            return;
          }
        }
      }
      if (!signal.aborted) throw new Error('no team result');
    } catch (error) {
      if (!signal.aborted) status.textContent = ar ? 'تعذّر إكمال عيّنة الفريق. المعاينة متاحة للتجربة.' :
        'The team could not finish its sample. You can still use the preview.';
    }
  };

  window.renderConsultPreview = function (host, preview) {
    var ar = preview.lang !== 'en';
    var quotes = preview.kind === 'quotes';
    var quoteTitle = preview.stage === 'intake' ? (ar ? 'جرّب تجهيز عروض الأسعار' : 'Try quote intake')
      : (ar ? 'جرّب متابعة عروض الأسعار' : 'Try quote follow-up');
    host.appendChild(element('h3', quotes
      ? quoteTitle
      : (ar ? 'جرّب عيّنة العمل' : 'Try the work sample')));
    host.appendChild(element('p', preview.source === 'catalog'
      ? (ar ? 'مثال توضيحي من الوكيل المرشّح. عدّل العينة وراجعها هنا.' : 'Example from the recommended agent. Edit and review it here.')
      : (ar ? 'معاينة ببيانات تجريبية. تغييراتك داخل هذه التجربة فقط.' : 'Preview with sample data. Changes apply only to this rehearsal.')));
    if (quotes) renderQuotes(host, preview, ar);
    else renderDraft(host, preview, ar);
  };
})();
