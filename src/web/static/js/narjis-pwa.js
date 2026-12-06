/* Al-Narjis as an app: registers /sw.js and runs any [data-pwa-install] button.
 *
 * Loaded on every page that links the manifest; safe to load more than once.
 * The install button is always visible, and is hidden only when the site is
 * already running as an installed app. On click it opens the browser's own
 * install prompt when there is one; otherwise it shows a small popup that
 * explains how to install on that browser (iPhone/iPad, or desktop/Android).
 * Nothing here reads, stores or sends personal data.
 */
(function () {
  'use strict';
  if (window.__narjisPwa) return;
  window.__narjisPwa = true;

  if ('serviceWorker' in navigator) {
    var register = function () {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {});
    };
    if (document.readyState === 'complete') register();
    else window.addEventListener('load', register);
  }

  var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
    window.navigator.standalone === true;

  var AR = (document.documentElement.getAttribute('lang') || 'ar').slice(0, 2) !== 'en';
  var ua = navigator.userAgent || '';
  var isIOS = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  var deferred = null;

  function setVisible(on) {
    var buttons = document.querySelectorAll('[data-pwa-install]');
    for (var i = 0; i < buttons.length; i++) buttons[i].hidden = !on;
  }

  function whenReady(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
    else fn();
  }

  // Already running as the installed app: nothing to install.
  if (standalone) {
    whenReady(function () { setVisible(false); });
    return;
  }
  whenReady(function () { setVisible(true); });

  function stepsText() {
    if (isIOS) {
      return AR
        ? 'اضغط زر المشاركة ثم «إضافة إلى الشاشة الرئيسية».'
        : 'Tap the Share button, then \u201cAdd to Home Screen\u201d.';
    }
    return AR
      ? 'اضغط على أيقونة التثبيت في شريط العنوان (أعلى المتصفح)، أو افتح قائمة المتصفح ثم اختر «تثبيت التطبيق».'
      : 'Use the install icon in the address bar (top of the browser), or open the browser menu and choose \u201cInstall app\u201d.';
  }

  function showSteps() {
    var text = stepsText();
    var dialog = document.getElementById('ngPwaSteps');
    if (!dialog) {
      if (typeof HTMLDialogElement === 'undefined') {
        window.alert(text);
        return;
      }
      dialog = document.createElement('dialog');
      dialog.id = 'ngPwaSteps';
      dialog.setAttribute('dir', AR ? 'rtl' : 'ltr');
      dialog.setAttribute('lang', AR ? 'ar' : 'en');
      dialog.setAttribute('aria-label', AR ? 'تثبيت التطبيق' : 'Install the app');
      // position/inset/margin are explicit: the site's CSS reset zeroes dialog margins.
      dialog.style.cssText = 'position:fixed;inset:0;margin:auto;height:fit-content;max-height:calc(100% - 48px);' +
        'max-width:22rem;width:calc(100% - 48px);border:1px solid rgba(21,93,252,.15);' +
        'border-radius:24px;padding:24px;font:inherit;line-height:1.8;color:#1f2a44;background:#fff;' +
        'box-shadow:0 24px 48px -16px rgba(21,93,252,.25);text-align:start';
      var title = document.createElement('p');
      title.style.cssText = 'margin:0 0 8px;font-weight:700;color:#155dfc';
      title.textContent = AR ? 'ثبّت التطبيق' : 'Install the app';
      var body = document.createElement('p');
      body.id = 'ngPwaStepsText';
      body.style.cssText = 'margin:0 0 16px';
      var close = document.createElement('button');
      close.type = 'button';
      close.textContent = AR ? 'تم' : 'Got it';
      close.style.cssText = 'display:block;width:100%;min-height:48px;border:0;border-radius:16px;' +
        'background:#155dfc;color:#fff;font:inherit;font-weight:700;cursor:pointer';
      close.addEventListener('click', function () { dialog.close(); });
      dialog.addEventListener('click', function (e) { if (e.target === dialog) dialog.close(); });
      dialog.appendChild(title);
      dialog.appendChild(body);
      dialog.appendChild(close);
      document.body.appendChild(dialog);
    }
    var holder = dialog.querySelector('#ngPwaStepsText');
    if (holder) holder.textContent = text;
    if (!dialog.open) dialog.showModal();
  }

  // The browser's own install banner is left alone; the event is only kept so
  // the button can open the same prompt later.
  window.addEventListener('beforeinstallprompt', function (event) {
    deferred = event;
  });

  window.addEventListener('appinstalled', function () {
    deferred = null;
    setVisible(false);
  });

  document.addEventListener('click', function (event) {
    var button = event.target && event.target.closest ? event.target.closest('[data-pwa-install]') : null;
    if (!button) return;
    event.preventDefault();
    if (deferred) {
      var prompt = deferred;
      deferred = null;
      // A prompt can only be shown once; the browser fires a fresh event later.
      prompt.prompt();
      return;
    }
    showSteps();
  });
})();
