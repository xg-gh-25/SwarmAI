/*
 * The Canvas's side of an HTML page: appended to the page when the app's preview asks for it
 * (core/canvas_page.py; docs/design/2026-12-27-canvas-review-in-place.md section 3).
 *
 * The page runs in a sandbox of its own origin, so the app and it can only post messages.
 * This script says what the person selected or clicked, which words they double-clicked to
 * change (never what they become: that is typed in the app), where the page is scrolled to,
 * and which page of a deck shows; it does what the app asks: comment mode, marks, what the last
 * turn changed, a place to go back to. Everything it says is data for the app: the page's own
 * scripts could say it too (the app's side: desktop/src/components/file-viewer/htmlPage.ts).
 * That the page failed while it loaded is said by load.js, which is in the page before its scripts.
 *
 * It speaks only to the app: the window that frames the page must have one of the origins in
 * `data-app`, or any website that frames a local page could read it through this script.
 * `n` is the load's own number from the page's address, so a page the frame moved on to is
 * not taken for this one.
 *
 * Outside comment mode it only listens. It changes nothing in the page's own elements: marks
 * are drawn in one layer added beside <body>, and only while there is something to draw.
 */
(function () {
  'use strict';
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

  var root = document.documentElement;
  var MAX_TEXT = 4000, MAX_BLOCK_TEXT = 500, MAX_PATH = 2000;

  function say(t, m) {
    var out = { swarmCanvas: 1, n: nonce, t: t };
    for (var k in m) out[k] = m[k];
    up.postMessage(out, '*');
  }

  /* ---- where things are ---- */

  // fractions of the viewport: the app scales and zooms the frame, and only it knows how
  function rectOf(what) {
    var r = what.getBoundingClientRect(), w = innerWidth || 1, h = innerHeight || 1;
    return [r.left / w, r.top / h, r.width / w, r.height / h];
  }

  function visible(el) {
    if (el.checkVisibility) return el.checkVisibility({ visibilityProperty: true, opacityProperty: true });
    var s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0' && el.getClientRects().length > 0;
  }

  var WHOLE = /^(IMG|VIDEO|AUDIO|CANVAS|BUTTON|INPUT|SELECT|TEXTAREA|IFRAME|OBJECT|EMBED)$/;

  // the nearest element that is a block of its own: not a <b> inside a sentence, not a line
  // of a drawing
  function blockOf(node) {
    var el = node && (node.nodeType === 1 ? node : node.parentElement);
    while (el && el.ownerSVGElement) el = el.ownerSVGElement;
    while (el && el !== document.body && el !== root) {
      if (WHOLE.test(el.tagName) || el.localName === 'svg') return el;
      var d = getComputedStyle(el).display;
      if (d !== 'inline' && d !== 'contents') return el;
      el = el.parentElement;
    }
    return document.body || root;
  }

  // a click beside everything picks nothing, not the whole page; unless the text is right there
  function pickable(el) {
    return (el !== document.body && el !== root)
      || [].some.call(el.childNodes, function (n) { return n.nodeType === 3 && n.data.trim(); });
  }

  function only(selector, el) {
    var found = document.querySelectorAll(selector);
    return found.length === 1 && found[0] === el;
  }

  function pathOf(el) {
    var parts = [];
    for (; el && el !== document.body && el !== root; el = el.parentElement) {
      var slide = el.getAttribute('data-slide-id');
      var id = slide ? '[data-slide-id="' + CSS.escape(slide) + '"]' : el.id ? '#' + CSS.escape(el.id) : '';
      if (id && only(id, el)) { parts.unshift(id); el = null; break; }
      var n = 1;
      for (var s = el.previousElementSibling; s; s = s.previousElementSibling) if (s.localName === el.localName) n++;
      parts.unshift(CSS.escape(el.localName) + ':nth-of-type(' + n + ')');
    }
    if (el) parts.unshift('body');
    var path = parts.join(' > ');
    return path.length <= MAX_PATH ? path : '';
  }

  function find(path) {
    try { return path ? document.querySelector(path) : null; } catch (e) { return null; }
  }

  function wordsOf(el) {
    var t = (el.innerText || '').trim() || el.getAttribute('alt') || el.getAttribute('aria-label')
      || el.getAttribute('title') || el.getAttribute('placeholder') || '';
    return t.replace(/[ \t\u00a0]+/g, ' ').replace(/\s*\n\s*/g, '\n').trim();
  }

  // never half a character: a high surrogate at the end goes too
  function cut(t, max) { return t.length > max ? t.slice(0, max - 1).replace(/[\ud800-\udbff]$/, '') + '\u2026' : t; }

  /* ---- decks: one page at a time, or one under the other ---- */

  function slides() {
    var stage = document.querySelector('deck-stage');
    if (stage) {
      var own = [].filter.call(stage.children, function (c) { return !/^(TEMPLATE|SCRIPT|STYLE)$/.test(c.tagName); });
      if (own.length) return own;
    }
    var kinds = ['[data-slide-id]', '.slides > section', 'section.slide, article.slide, div.slide'];
    for (var i = 0; i < kinds.length; i++) {
      var found = document.querySelectorAll(kinds[i]);
      var first = found[0];
      var row = [].filter.call(found, function (el) { return el.parentElement === first.parentElement; });
      if (row.length > 1) return row;
    }
    return [];
  }

  function current(list) {
    var best = -1, most = 0;
    for (var i = 0; i < list.length; i++) {
      if (list[i].hasAttribute('data-deck-active')) return i;
      if (!visible(list[i])) continue;
      var r = list[i].getBoundingClientRect();
      var area = Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0))
        * Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
      if (area > most) { most = area; best = i; }
    }
    return best;
  }

  function press(key, code) {
    var e = new KeyboardEvent('keydown', { key: key, code: key, bubbles: true, cancelable: true });
    try { Object.defineProperty(e, 'keyCode', { value: code }); Object.defineProperty(e, 'which', { value: code }); } catch (x) { /* read only */ }
    (document.activeElement || document.body || root).dispatchEvent(e);
  }

  var turning = 0;
  function turnTo(i) {
    var list = slides();
    if (!list[i] || i === current(list)) return;
    var stage = list[i].closest('deck-stage');
    clearTimeout(turning);
    if (stage && typeof stage.goTo === 'function') stage.goTo(i);
    else if (visible(list[i])) list[i].scrollIntoView({ block: 'start', inline: 'start', behavior: 'instant' });
    else {
      // it shows one slide at a time: its own keys turn it, one by one
      var tries = Math.abs(i - current(list)) * 2 + 2;
      (function step() {
        var at = current(slides());
        if (at === i || tries-- <= 0) { report(); return; }
        if (i > at) press('ArrowRight', 39); else press('ArrowLeft', 37);
        turning = setTimeout(step, 90);
      })();
    }
    report();
  }

  function pageOf(el, list) {
    for (var i = 0; i < list.length; i++) if (list[i].contains(el)) return i + 1;
    return current(list) + 1;
  }

  /* ---- what the person points at ---- */

  // an element or a range. `picked`: the last one the app was told of; `target`: the one its
  // box or toolbar is about, followed as the page moves. While a box is open (`boxed`) they
  // differ when the app did not take a pick: its box holds typed words.
  var target = null, picked = null, boxed = false;
  var hadSelection = false, spoken = null;
  function pick(what) { picked = what; if (!boxed) target = what; draw(); }

  function about(what, el, text) {
    var list = slides();
    var m = { text: text, path: pathOf(el), rect: rectOf(what) };
    if (list.length) m.page = pageOf(el, list);
    return m;
  }

  function readSelection() {
    var s = getSelection();
    var text = s && !s.isCollapsed && s.rangeCount ? s.toString().trim() : '';
    if (!text) { dropSelection(); return; }
    var range = s.getRangeAt(0).cloneRange();
    pick(range);
    spoken = range;
    hadSelection = true;
    var m = about(range, blockOf(range.commonAncestorContainer), cut(text, MAX_TEXT));
    m.one = !!oneText(range);
    say('select', m);
  }
  function dropSelection() {
    if (!hadSelection) return;
    hadSelection = false;
    spoken = null;
    if (!boxed && target && !target.nodeType) target = null;
    say('select', { text: '' });
  }
  // A key that leaves the selection as the app was told does not say it again: the person may
  // have put the toolbar away. A press on a number is about its comment, not the selection.
  function sameSelection() {
    var s = getSelection(), r = s && s.rangeCount ? s.getRangeAt(0) : null;
    return !!r && !!spoken && r.startContainer === spoken.startContainer && r.startOffset === spoken.startOffset
      && r.endContainer === spoken.endContainer && r.endOffset === spoken.endOffset;
  }
  function selected(e) {
    if (!e.isTrusted || mode || (layer && e.target === layer) || (e.type === 'keyup' && sameSelection())) return;
    setTimeout(readSelection, 0);
  }
  addEventListener('mouseup', selected, true);
  addEventListener('keyup', selected, true);
  document.addEventListener('selectionchange', function () {
    var s = getSelection();
    if (!s || s.isCollapsed) dropSelection();
  });

  /* ---- words to change: which ones; the app finds them in the file and has the box ---- */

  var MAX_NODE = 20000, AROUND = 1000;
  var CONTROLS = 'button, a, summary, textarea, input, select, [role="button"], [role="link"]';
  // text in these is no text of the page (pageEdit/pageText.ts has the same list)
  var SILENT = /^(script|style|noscript|template|head|title|textarea|iframe|noembed|noframes|xmp|plaintext)$/i;
  // the texts of an element: 1 takes a node, 2 leaves out all of an element, 3 goes into it
  function textsIn(el) {
    return document.createTreeWalker(el, 5, function (n) { return n.nodeType === 3 ? 1 : SILENT.test(n.localName) ? 2 : 3; });
  }
  // the letters next to a text, up (-1) or down (1) the page
  function lettersFrom(node, step) {
    var walk = textsIn(document.body || root), out = '';
    walk.currentNode = node;
    for (var n; out.length < AROUND && (n = step > 0 ? walk.nextNode() : walk.previousNode());) out = step > 0 ? out + plain(n.data) : plain(n.data) + out;
    return step > 0 ? out.slice(0, AROUND) : out.slice(-AROUND);
  }
  function onlyOne(node) {
    var walk = textsIn(document.body || root), says = plain(node.data);
    for (var n; (n = walk.nextNode());) if (n !== node && n.data.length >= says.length && plain(n.data) === says) return false;
    return true;
  }
  function wordsNode(n) { return !!n && n.nodeType === 3 && !!n.data.trim() && n.getRootNode() === document; }

  // the text under a double click: where the pointer is, else where the selected word starts
  function textAt(e) {
    var x = e.clientX, y = e.clientY, s = getSelection();
    var p = document.caretPositionFromPoint ? document.caretPositionFromPoint(x, y)
      : document.caretRangeFromPoint ? document.caretRangeFromPoint(x, y) : null;
    var found = [p && (p.offsetNode || p.startContainer), s && s.rangeCount ? s.getRangeAt(0).startContainer : null]
      .filter(function (n) { return wordsNode(n) && e.target.contains(n); });
    var under = found.filter(function (n) {
      var r = document.createRange();
      r.selectNodeContents(n);
      return [].some.call(r.getClientRects(), function (b) { return x >= b.left - 1 && x <= b.right + 1 && y >= b.top - 1 && y <= b.bottom + 1; });
    });
    return under[0] || found[0] || null;
  }
  // the one text a selection is in; it may begin or end at the edge of another and have none of it
  function oneText(r) {
    var box = r.commonAncestorContainer, one = null;
    if (box.nodeType === 3) return wordsNode(box) ? box : null;
    var walk = textsIn(box);
    for (var n; (n = walk.nextNode());) {
      if (!r.intersectsNode(n) || !n.data.slice(n === r.startContainer ? r.startOffset : 0, n === r.endContainer ? r.endOffset : n.data.length).trim()) continue;
      if (one) return null;
      one = n;
    }
    return wordsNode(one) ? one : null;
  }
  // the block that was gone to with the keys, and its text that was given last: asked again, the
  // next one, so each part of a block with bold in it can be reached. A press ends it.
  var gone = null, given = null;
  addEventListener('pointerdown', function (e) { if (e.isTrusted) gone = null; }, true);
  function nextText(el) {
    var walk = textsIn(el), all = [];
    for (var n; (n = walk.nextNode());) if (wordsNode(n) && visible(n.parentElement)) all.push(n);
    given = all[el === gone ? (all.indexOf(given) + 1) % (all.length || 1) : 0] || null;
    gone = el;
    return given;
  }
  // what is chosen without a double click: a selection, the outlined block, the block that has
  // the focus (not a control, and not a box round several blocks)
  function chosenText() {
    var s = getSelection(), r = s && s.rangeCount && !s.isCollapsed ? s.getRangeAt(0) : null;
    if (r && r.toString().trim()) return oneText(r);
    var el = mode ? at : gone;
    if (el && el.isConnected) return nextText(el);
    el = document.activeElement;
    if (!el || el === document.body || el === root || blockOf(el) !== el || el.matches(CONTROLS)) return null;
    var n = nextText(el);
    return n && blockOf(n) === el ? n : null;
  }

  // where a place in a text is in what shows of it: without the white space at its start, and
  // each other run of it as one space
  function shownTo(text, end, lines) {
    var t = text.slice(0, end).replace(/^[ \t\n\f\r]+/, '');
    return (lines ? t : t.replace(/[ \t\n\f\r]+/g, ' ')).length;
  }
  function sayEdit(node) {
    if (!node) { say('edit', { text: '' }); return; }
    var el = node.parentElement, block = blockOf(node), r = document.createRange();
    r.selectNodeContents(node);
    pick(r);
    var m = about(r, block, cut(wordsOf(block), MAX_BLOCK_TEXT) || '\u2026');
    var picking = getSelection(), word = picking && picking.rangeCount ? picking.getRangeAt(0) : null;
    if (word && word.startContainer === node) m.word = cut(word.toString().trim(), MAX_TEXT);
    var path = node.data.length <= MAX_NODE ? pathOf(el) : '';
    if (path) {
      var nth = 0, lines = /^(pre|break)/.test(getComputedStyle(el).whiteSpace);
      for (var k = node.previousSibling; k; k = k.previousSibling) if (k.nodeType === 3) nth++;
      m.node = { path: path, nth: nth, text: node.data, alone: onlyOne(node), before: lettersFrom(node, -1), after: lettersFrom(node, 1), lines: lines,
        select: word && word.startContainer === node && word.endContainer === node ? [shownTo(node.data, word.startOffset, lines), shownTo(node.data, word.endOffset, lines)] : [0, 0] };
    }
    say('edit', m);
  }
  // the page has the first say, and what is pressed or typed into stays its own
  addEventListener('dblclick', function (e) {
    var el = e.target;
    if (!e.isTrusted || mode || e.defaultPrevented || e.button || !el || el.nodeType !== 1 || el === layer || el.isContentEditable
      || el.closest(CONTROLS)) return;
    var node = textAt(e);
    if (node) setTimeout(function () { sayEdit(node); }, 0);      // after the word that was selected
  });

  /* ---- comment mode ---- */

  var mode = false, hovered = null, sheet = null, at = null;

  function setMode(on) {
    if (on === mode) return;
    mode = on;
    hovered = null;
    try {
      if (!sheet) { sheet = new CSSStyleSheet(); sheet.replaceSync('html, html * { cursor: crosshair !important }'); }
      document.adoptedStyleSheets = on ? document.adoptedStyleSheets.concat(sheet)
        : document.adoptedStyleSheets.filter(function (x) { return x !== sheet; });
    } catch (e) { /* no crosshair then */ }
    draw();
  }

  // the page gets none of a click made to comment on it
  ['pointerdown', 'pointerup', 'mousedown', 'mouseup', 'click', 'dblclick', 'auxclick', 'contextmenu',
    'touchstart', 'touchend', 'dragstart'].forEach(function (type) {
    addEventListener(type, function (e) {
      if (!mode || (layer && e.target === layer)) return;
      e.stopImmediatePropagation();
      if (e.cancelable && !/^touch/.test(type)) e.preventDefault();
      if (!e.isTrusted) return;
      // the press that was stopped would have brought the keys here: the app counts on it
      if (type === 'pointerdown') { touched = true; window.focus(); }
      if (type === 'click') commentOn(blockOf(e.target));
    }, { capture: true, passive: false });
  });
  function commentOn(el) {
    if (!pickable(el)) return;
    var mine = marks.filter(function (m) { return m.block && elementOf(m) === el; })[0];
    at = el;
    pick(el);
    if (mine) say('mark', { id: mine.id, rect: rectOf(el) });
    else say('block', about(el, el, cut(wordsOf(el), MAX_BLOCK_TEXT)));
  }

  // the next block with words or a picture of its own, down (1) or up (-1) the page; from
  // nowhere, the first one on the screen
  function nextBlock(from, step) {
    var walk = document.createTreeWalker(document.body || root, 5);     // elements and texts
    if (from) walk.currentNode = from;
    for (var n; (n = step > 0 ? walk.nextNode() : walk.previousNode());) {
      var el = n.nodeType === 3 ? (n.data.trim() ? blockOf(n) : null) : WHOLE.test(n.tagName) || n.localName === 'svg' ? n : null;
      // going down, the words after a badge or a picture belong to the block it is in: been there
      if (!el || el === from || (step > 0 && from && el.contains(from)) || !pickable(el) || !visible(el) || /^(SCRIPT|STYLE)$/.test(el.tagName)) continue;
      var r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1 || (!from && (r.bottom <= 0 || r.top >= innerHeight))) continue;
      return el;
    }
    return null;
  }
  addEventListener('mousemove', function (e) {
    if (!mode) return;
    var el = e.target === layer ? null : blockOf(e.target);
    if (el && !pickable(el)) el = null;
    if (el !== hovered) { hovered = el; draw(); }
  }, true);
  // the pointer left for the app
  function away() { if (hovered) { hovered = null; draw(); } }
  addEventListener('mouseout', function (e) { if (!e.relatedTarget) away(); }, true);
  addEventListener('blur', away);

  addEventListener('keydown', function (e) {
    if (!mode || !e.isTrusted || e.isComposing) return;
    var step = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0;
    if (e.key !== 'Escape') {
      // without a mouse: up and down move the outline, Enter comments on what it is on
      if ((!step && !(e.key === 'Enter' && hovered)) || e.target === layer || e.ctrlKey || e.metaKey || e.altKey) return;
    }
    e.preventDefault();
    e.stopImmediatePropagation();
    touched = true;
    if (e.key === 'Escape') say('esc');
    else if (!step) commentOn(hovered);
    else {
      var el = nextBlock(hovered || (at && at.isConnected ? at : null), step);
      if (!el) return;
      hovered = at = el;
      el.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
      draw();
    }
  }, true);
  // outside comment mode the page has the first say
  addEventListener('keydown', function (e) {
    if (!mode && e.key === 'Escape' && !e.isComposing && !e.defaultPrevented) say('esc');
  });

  /* ---- marks: one layer over the page, drawn only while there is something to draw ---- */

  var marks = [], layer = null, paper = null, scale = 1, label = '', ticking = 0, drawing = 0;

  function plain(t) { return t.replace(/\s+/g, '').toLowerCase(); }

  // the element a mark is about, while it still says what was commented on
  function elementOf(m) {
    if (m.el && m.el.isConnected) return m.el;
    var el = find(m.path);
    if (el && m.quote && plain(wordsOf(el)).indexOf(plain(m.quote.replace(/\u2026$/, '')).slice(0, 60)) < 0) el = null;
    m.el = el;
    return el;
  }

  // the part of an element that shows, past every box that clips it
  function shownBox(el) {
    var r = el.getBoundingClientRect();
    var b = { l: r.left, t: r.top, r: r.right, b: r.bottom };
    for (var p = el.parentElement; p && p !== document.body && p !== root; p = p.parentElement) {
      if (getComputedStyle(p).overflow === 'visible') continue;
      var c = p.getBoundingClientRect();
      b.l = Math.max(b.l, c.left); b.t = Math.max(b.t, c.top); b.r = Math.min(b.r, c.right); b.b = Math.min(b.b, c.bottom);
    }
    return b.r - b.l > 1 && b.b - b.t > 1 && visible(el) ? b : null;
  }

  // What the last turn changed (`changes`), the one looked at (`looked`), as the app names them:
  // by a path in the file and the words there. A script may have moved things since, so the
  // words decide, and one that is found nowhere is not outlined. To look for them reads the
  // page's text, so there is a limit to it for each thing the app says: `checking` characters to
  // check the paths, `reading` to search.
  var changes = [], looked = null, green = [], saidAs = '', checking = 0, reading = 0;
  var MAX_READING = 3000000;
  function wanted(item) { return plain(item.text.replace(/\u2026$/, '')).slice(0, 200); }
  function saying(el, t, also) {
    var says = el.textContent || '';
    if (also) checking -= says.length; else reading -= says.length;
    return !t || plain(says).indexOf(t) >= 0 || (also && plain(wordsOf(el)).indexOf(t) >= 0);
  }
  function partFor(item) {
    if (item.el && item.el.isConnected) return item.el;
    var el = checking > 0 ? find(item.path) : null, t = wanted(item);
    if (el && saying(el, t, true)) return (item.el = el);
    if (reading <= 0) return null;
    // a script may still draw it, but the whole page is not searched for good
    item.tries = (item.tries || 0) + 1;
    if (item.tries > 6) return null;
    var tag = (/(?:^|> )([a-z][a-z0-9-]*)[^>]*$/.exec(item.path) || [])[1];
    if (!t || !tag) return null;
    // the smallest one that says it: what is around it says it too, and comes before it
    var all = document.getElementsByTagName(tag), best = null;
    for (var i = 0; i < all.length && reading > 0; i++) {
      if (saying(all[i], t) && (!best || best.contains(all[i]) || all[i].textContent.length < best.textContent.length)) best = all[i];
    }
    return (item.el = best);
  }
  // the app says them again with each step: the ones that stay keep what was found for them
  function setChanges(items, at) {
    var now = JSON.stringify(items || []);
    if (now !== saidAs) { saidAs = now; changes = items || []; }
    checking = reading = MAX_READING;
    looked = null;
    if (!at) return;
    for (var i = 0; i < changes.length && !looked; i++) if (changes[i].path === at.path && changes[i].text === at.text) looked = changes[i];
    looked = looked || at;
    if (!looked.el || !looked.el.isConnected) looked.tries = 0;   // the person asks for it: look again
    lookAt(looked);
  }
  function lookAt(item) {
    var el = item && partFor(item);
    if (!el) return;
    var list = slides();
    touched = true;                        // the person goes there: nothing is put back any more
    if (list.length && !visible(el)) turnTo(pageOf(el, list) - 1);
    if (el === document.body) scrollTo(0, 0);
    else el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  }

  // The numbers stay the same elements while they show: one that is replaced under a press
  // or with the keys on it would lose both.
  var parts = {}, aimed = null;
  function put(el, css) {
    if (el.swarmCss !== css) { el.swarmCss = css; el.style.cssText = css; }
    if (!el.parentNode) paper.appendChild(el);
  }
  function boxCss(b, css) {
    return 'position:absolute;box-sizing:border-box;border-radius:4px;left:' + b.l + 'px;top:' + b.t
      + 'px;width:' + (b.r - b.l) + 'px;height:' + (b.b - b.t) + 'px;' + css;
  }
  // outside the element: in a page that is shown small, a line inside it would cover its words
  function edge(width, colour, px) {
    return 'outline:' + width * px + 'px solid ' + colour + ';box-shadow:0 0 0 ' + (width + 1) * px + 'px rgba(255,255,255,.8);';
  }
  function partOf(id) {
    var part = parts[id];
    if (part) return part;
    part = parts[id] = { box: document.createElement('div'), pin: document.createElement('button') };
    part.pin.type = 'button';
    part.pin.addEventListener('click', function (e) {
      if (!e.isTrusted) return;
      at = part.el;
      pick(part.el);
      say('mark', { id: id, rect: rectOf(part.el) });
    });
    return part;
  }

  function draw() {
    if (!drawing) drawing = requestAnimationFrame(function () { drawing = 0; drawNow(); });
  }
  function drawNow() {
    // what a click would pick, or what the open box is about
    var aim = target && target.nodeType ? target : mode ? hovered : null;
    var seen = looked && changes.indexOf(looked) < 0 ? changes.concat(looked) : changes;
    var any = marks.length > 0 || aim || seen.length > 0;
    if (!any && !layer) return;
    if (!layer) {
      layer = document.createElement('swarm-canvas-marks');
      layer.style.cssText = 'all:initial!important;position:fixed!important;inset:0!important;display:block!important;'
        + 'pointer-events:none!important;z-index:2147483647!important;overflow:hidden!important';
      paper = layer.attachShadow({ mode: 'closed' });
    }
    if (!any) layer.remove();
    else if (!layer.isConnected) root.appendChild(layer);
    var px = 1 / scale;                                  // one pixel on the person's screen
    var size = 20 * px, corners = {}, live = {};
    var shown = marks.map(function (m, i) {
      var el = elementOf(m), b = el && shownBox(el);
      var corner = b && Math.round(b.r) + ' ' + Math.round(b.t);
      if (b) corners[corner] = (corners[corner] || 0) + 1;
      return b && { m: m, n: i + 1, el: el, b: b, corner: corner };
    }).filter(Boolean);
    shown.forEach(function (s) {
      var part = partOf(s.m.id), b = s.b;
      live[s.m.id] = true;
      part.el = s.el;
      put(part.box, boxCss(b, edge(2, '#d97706', px) + 'background:rgba(245,158,11,.12);'));
      var text = String(s.n), name = label + ' ' + s.n;
      if (part.pin.textContent !== text) part.pin.textContent = text;
      if (part.pin.getAttribute('aria-label') !== name) part.pin.setAttribute('aria-label', name);
      // several at one corner stand side by side, the last one on it
      var right = Math.min(b.r - size / 2, innerWidth - size) - --corners[s.corner] * (size + 2 * px);
      put(part.pin, 'all:initial;position:absolute;z-index:1;box-sizing:border-box;pointer-events:auto;cursor:pointer;text-align:center;'
        + 'background:#b45309;color:#fff;border-radius:' + size + 'px;border:' + 1.5 * px + 'px solid #fff;font:600 ' + 11 * px + 'px/' + 17 * px
        + 'px system-ui,sans-serif;min-width:' + size + 'px;height:' + size + 'px;left:'
        + Math.max(0, right) + 'px;top:' + Math.max(0, b.t - size / 2) + 'px;');
    });
    for (var id in parts) if (!live[id]) { parts[id].box.remove(); parts[id].pin.remove(); delete parts[id]; }
    seen.forEach(function (item, i) {
      var el = partFor(item), b = el && shownBox(el), now = item === looked;
      var box = green[i] = green[i] || document.createElement('div');
      if (!b) { box.remove(); return; }
      put(box, boxCss(b, edge(now ? 3 : 1.5, '#15803d', px)
        + (now ? 'background:rgba(34,197,94,.14);' : '')));
    });
    green.splice(seen.length).forEach(function (box) { box.remove(); });
    var h = aim && aim.isConnected && shownBox(aim);
    if (h) put(aimed = aimed || document.createElement('div'), boxCss(h, edge(2, '#2563eb', px) + 'background:rgba(37,99,235,.08);'));
    else if (aimed) aimed.remove();
    // what moves without a scroll or a resize (a picture that loads, a section that opens)
    clearTimeout(ticking);
    if (any) ticking = setTimeout(draw, 500);
  }

  /* ---- the place: scroll, #hash, page; said when it changes, and put back when asked ---- */

  // `heard`: the app answered the greeting, first with the place to go back to if there is one
  // `touched`: the person moves the page themselves, so nothing is put back any more; `back`: it
  // is where it was, while it is still held there
  var scrolled = [], told = '', reporting = 0, puttingBack = 0, heard = false, touched = false, back = false;

  function place() {
    var list = slides();
    var m = { x: Math.round(scrollX), y: Math.round(scrollY), hash: location.hash.slice(0, 500), inner: [] };
    scrolled = scrolled.filter(function (el) { return el.isConnected; });
    scrolled.forEach(function (el) {
      if (el.scrollTop || el.scrollLeft) m.inner.push({ path: pathOf(el), x: Math.round(el.scrollLeft), y: Math.round(el.scrollTop) });
    });
    if (list.length) { m.pages = list.length; m.page = current(list) + 1; }
    if (target && (target.nodeType ? target.isConnected : target.startContainer.isConnected)) m.rect = rectOf(target);
    return m;
  }
  function report() {
    if (reporting) return;
    reporting = requestAnimationFrame(function () {
      reporting = 0;
      if ((puttingBack && !back && !touched) || !heard) return;     // not where the person was yet
      var m = place(), s = JSON.stringify(m);
      if (s !== told) { told = s; say('place', m); }
    });
  }
  function moved() { report(); if (marks.length || hovered || target || changes.length || looked) draw(); }
  addEventListener('scroll', function (e) {
    var el = e.target;
    if (el && el.nodeType === 1 && el !== root && el !== document.body && scrolled.indexOf(el) < 0) {
      scrolled.push(el);
      if (scrolled.length > 8) scrolled.shift();
    }
    moved();
  }, true);
  ['resize', 'hashchange', 'popstate', 'load'].forEach(function (type) { addEventListener(type, moved); });
  document.addEventListener('slidechange', moved);
  // a deck without an event of its own turns on a key or a click, some with a transition
  function later() { moved(); setTimeout(moved, 400); }
  addEventListener('keyup', later, true);
  addEventListener('click', later, true);

  function near(x, y, p) { return Math.abs(x - p.x) < 2 && Math.abs(y - p.y) < 2; }
  function putBack(p) {
    var until = Date.now() + 3000, turned = 0, still = 0, byPage = false;
    var touch = function (e) { if (e.isTrusted) touched = true; };
    var hands = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
    hands.forEach(function (t) { addEventListener(t, touch, { capture: true, passive: true }); });
    clearTimeout(puttingBack);
    touched = false;
    (function again() {
      var loaded = document.readyState === 'complete', at = near(scrollX, scrollY, p), inner = true;
      if (!at && !byPage && !touched) scrollTo({ left: p.x, top: p.y, behavior: 'instant' });
      (p.inner || []).forEach(function (i) {
        var el = find(i.path);
        if (!el) { inner = false; return; }
        if (scrolled.indexOf(el) < 0) scrolled.push(el);
        if (near(el.scrollLeft, el.scrollTop, i) || byPage) return;
        inner = false;
        if (!touched) el.scrollTo({ left: i.x, top: i.y, behavior: 'instant' });
      });
      // A deck's page is what the person was on. One that shows a page at a time is turned (it
      // may set itself up late, and start on its first page then); in one that scrolls, the
      // place says which page it is, unless a slide before it changed its height.
      var list = slides(), want = Math.min(p.page || 0, list.length || 1e9) - 1;
      var off = want >= 0 && current(list) !== want, over = Date.now() >= until;
      if (off && list.length && !touched && (Date.now() - turned > 500 || over)) {
        var shows = visible(list[want]);
        if (!shows || (at && inner && loaded) || over) { turned = Date.now(); byPage = shows; turnTo(want); }
      }
      // a page grows while it loads: keep at it until it is long enough, and stays there
      back = (byPage || (at && inner)) && !off;
      if (back) report();
      still = back && loaded ? still + 1 : 0;
      if (!touched && !over && still < 5) {
        puttingBack = setTimeout(again, 60);
        return;
      }
      puttingBack = 0;
      hands.forEach(function (t) { removeEventListener(t, touch, { capture: true }); });
      report();
    })();
  }

  /* ---- what the app asks ---- */

  addEventListener('message', function (e) {
    var m = e.data;
    if (e.source !== up || !m || m.swarmCanvas !== 1 || m.n !== nonce) return;
    heard = true;
    if (m.t === 'mode') setMode(!!m.on);
    else if (m.t === 'marks') {
      marks = m.items || [];
      label = m.label || '';
      scale = m.scale > 0 ? m.scale : 1;
      draw();
      report();
    } else if (m.t === 'changes') {
      setChanges(m.items, m.at);
      draw();
    } else if (m.t === 'put') putBack(m.place);
    else if (m.t === 'edit') sayEdit(chosenText());
    else if (m.t === 'page') { touched = true; turnTo(m.page - 1); }
    else if (m.t === 'box') {
      // the app's box opens on what was picked (after a new load: on its element), or closes;
      // `added`: with a comment, so the selection has done its work
      boxed = !!m.on;
      target = m.on ? picked || find(m.path) : null;
      draw();
      report();
      if (m.added) { hadSelection = false; getSelection().removeAllRanges(); }
    }
  });

  addEventListener('pagehide', function () { say('gone'); });
  addEventListener('pageshow', function (e) { if (e.persisted) say('hello', place()); });
  say('hello', place());
})();
