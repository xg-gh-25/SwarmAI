/*
 * The first script of an HTML page in the Canvas: it hears the page's own scripts fail while the
 * page loads, and says so once (core/canvas_page.py puts it before them; the design is
 * docs/design/2026-12-27-canvas-review-in-place.md section 3).
 *
 * page.js comes after the page's last byte, when an error on load is long over, and does not run
 * at all in a page that is cut off inside a script. So this one listens and speaks for itself.
 * What it says is data for the app, as with page.js: the page's scripts could say it too.
 *
 * It says `failed` for the first uncaught error or unhandled rejection from here to one second
 * after `load`, or to the person's first press after it; what a press starts is no failure to
 * load, also while a picture is still on its way. An error the page itself takes care of is none. `why`: `refused` when the sandbox
 * refused something (storage, a frame's document), which an ordinary browser would give the
 * page; else `script`. A frame's document is null here and throws nothing, so it is told of too.
 */
(function () {
  'use strict';
  // who is asked, and by whom: the same lines as in page.js
  var me = document.currentScript;
  var up = window.parent;
  if (!me || up === window) return;
  var nonce = (/[?&]canvas=([A-Za-z0-9]{8,64})(?:&|$)/.exec(location.search) || [])[1];
  var from = location.ancestorOrigins && location.ancestorOrigins[0];
  if (!from) { try { from = new URL(document.referrer).origin; } catch (e) { from = ''; } }
  // "null" is every sandboxed frame's origin, so it names nobody
  var ok = !!from && from !== 'null' && (me.getAttribute('data-app') || '').split(' ').some(function (o) {
    return (o === 'self' ? location.origin : o) === from;
  });
  me.remove();
  if (!nonce || !ok) return;

  var MAX_ERROR = 300, AFTER_LOAD_MS = 1000, PRESSES = ['pointerdown', 'pointerup', 'click', 'keydown', 'keyup'];
  var over = false, said = false, pressing = false, refused = '';

  function say(why, text) {
    if (said) return;
    said = true;
    stop();
    text = text.replace(/\s+/g, ' ').trim();
    // never half a character: a high surrogate at the end goes too
    if (text.length > MAX_ERROR) text = text.slice(0, MAX_ERROR - 1).replace(/[\ud800-\udbff]$/, '') + '\u2026';
    up.postMessage({ swarmCanvas: 1, n: nonce, t: 'failed', why: why, text: text }, '*');
    // page.js says this too, where it runs
    addEventListener('pagehide', function () { up.postMessage({ swarmCanvas: 1, n: nonce, t: 'gone' }, '*'); });
  }

  // what was thrown can be anything, also something that throws when it is read
  function wordsOf(thrown, otherwise) {
    try {
      if (thrown && thrown.message) return (thrown.name ? thrown.name + ': ' : '') + thrown.message;
      return String(otherwise || thrown || '');
    } catch (e) { return ''; }
  }
  function isRefusal(thrown) {
    try { return !!thrown && thrown.name === 'SecurityError'; } catch (e) { return false; }
  }

  function failed(e, thrown) {
    // a browser reports this one of its own; nothing stopped
    if (over || pressing || /^ResizeObserver loop/.test(e.message || '')) return;
    var text = wordsOf(thrown, e.message), why = refused || isRefusal(thrown) ? 'refused' : 'script';
    // after the page's own listeners: one that took care of it says so with preventDefault
    setTimeout(function () { if (!e.defaultPrevented) say(why, text); }, 0);
  }
  function onError(e) { failed(e, e.error); }
  function onRejection(e) { failed(e, e.reason); }

  // A frame whose document the page could read in an ordinary browser: what it was given to
  // show, or a file of the same place. One the page itself closed off is not the sandbox's doing.
  function wouldRead(frame) {
    if (!frame.isConnected || (frame.hasAttribute('sandbox') && !frame.sandbox.contains('allow-same-origin'))) return false;
    var src = frame.getAttribute('src');
    if (frame.hasAttribute('srcdoc') || !src || /^(about|blob):/i.test(src)) return true;
    return new URL(src, document.baseURI).origin === location.origin;
  }
  var frames = window.HTMLIFrameElement && HTMLIFrameElement.prototype;
  var own = frames && Object.getOwnPropertyDescriptor(frames, 'contentDocument');
  function contentDocument() {
    var doc = own.get.call(this);
    try {
      if (doc === null && !over && !pressing && !refused && wouldRead(this)) {
        refused = 'iframe.contentDocument is null';
        // the error that comes of it says more, and its own wait (`failed`) is over before this
        setTimeout(function () { setTimeout(function () { say('refused', refused); }, 0); }, 0);
      }
    } catch (e) { /* an address that is none */ }
    return doc;
  }
  if (own && own.get && own.configurable) {
    Object.defineProperty(frames, 'contentDocument', { get: contentDocument, set: own.set, enumerable: own.enumerable, configurable: true });
  } else own = null;

  function onPress(e) {
    if (!e.isTrusted) return;
    if (document.readyState === 'complete') { stop(); return; }
    pressing = true;                      // what its listeners throw comes before this ends
    setTimeout(function () { pressing = false; }, 0);
  }
  function onLoad() { setTimeout(stop, AFTER_LOAD_MS); }
  function stop() {
    if (over) return;
    over = true;
    removeEventListener('error', onError);
    removeEventListener('unhandledrejection', onRejection);
    removeEventListener('load', onLoad);
    PRESSES.forEach(function (type) { removeEventListener(type, onPress, true); });
    var now = own && Object.getOwnPropertyDescriptor(frames, 'contentDocument');
    if (now && now.get === contentDocument) Object.defineProperty(frames, 'contentDocument', own);
  }
  addEventListener('error', onError);
  addEventListener('unhandledrejection', onRejection);
  addEventListener('load', onLoad);
  PRESSES.forEach(function (type) { addEventListener(type, onPress, true); });
})();
