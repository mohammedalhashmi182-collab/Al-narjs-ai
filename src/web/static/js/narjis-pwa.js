/* Al-Narjis as an app: registers /sw.js and runs any [data-pwa-install] button.
 *
 * Loaded on every page that links the manifest; safe to load more than once.
 * Install buttons ship with the `hidden` attribute and are only shown when the
 * browser can actually install (Chrome/Edge/Samsung on Android and desktop),
 * or on iPhone/iPad, where the button opens the "Add to Home Screen" steps.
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
  if (standalone) return;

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

  function iosSteps() {
    var text = AR
      ? 'لتثبيت النرجس على آيفون أو آيباد: افتح الموقع في Safari، اضغط زر المشاركة، ثم اختر «إضافة إلى الشاشة الرئيسية».'
      : 'To install Al Narjis on iPhone or iPad: open the site in Safari, tap Share, then choose “Add to Home Screen”.';
    var dialog = document.getElementById('ngPwaIos');
    if (!dialog) {
      if (typeof HTMLDialogElement === 'undefined') {
        window.alert(text);
        return;
      }
      dialog = document.createElement('dialog');
      dialog.id = 'ngPwaIos';
      dialog.setAttribute('dir', AR ? 'rtl' : 'ltr');
      dialog.setAttribute('lang', AR ? 'ar' : 'en');
      dialog.setAttribute('aria-label', AR ? 'تثبيت التطبيق' : 'Install the app');
      // position/inset/margin are explicit: the site's CSS reset zeroes dialog margins.
      dialog.style.cssText = 'position:fixed;inset:0;margin:auto;height:fit-content;max-height:calc(100% - 48px);' +
        'max-width:22rem;width:calc(100% - 48px);border:1px solid rgba(0,0,0,.06);' +
        'border-radius:24px;padding:24px;font:inherit;line-height:1.8;color:#111;background:#fff;' +
        'box-shadow:0 24px 48px -16px rgba(0,0,0,.3);text-align:start';
      var body = document.createElement('p');
      body.style.cssText = 'margin:0 0 16px';
      body.textContent = text;
      var close = document.createElement('button');
      close.type = 'button';
      close.textContent = AR ? 'تم' : 'Got it';
      close.style.cssText = 'display:block;width:100%;min-height:48px;border:0;border-radius:16px;' +
        'background:#111;color:#fff;font:inherit;font-weight:700;cursor:pointer';
      close.addEventListener('click', function () { dialog.close(); });
      dialog.appendChild(body);
      dialog.appendChild(close);
      document.body.appendChild(dialog);
    }
    dialog.showModal();
  }

  // The browser's own install banner is left alone; the event is only kept so
  // the button can open the same prompt later.
  window.addEventListener('beforeinstallprompt', function (event) {
    deferred = event;
    whenReady(function () { setVisible(true); });
  });

  window.addEventListener('appinstalled', function () {
    deferred = null;
    setVisible(false);
  });

  if (isIOS) whenReady(function () { setVisible(true); });

  document.addEventListener('click', function (event) {
    var button = event.target && event.target.closest ? event.target.closest('[data-pwa-install]') : null;
    if (!button) return;
    event.preventDefault();
    if (deferred) {
      var prompt = deferred;
      deferred = null;
      // A prompt can only be shown once; the browser fires a fresh event later.
      setVisible(false);
      prompt.prompt();
      return;
    }
    if (isIOS) iosSteps();
  });
})();
