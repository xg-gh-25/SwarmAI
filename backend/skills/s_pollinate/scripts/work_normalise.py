#!/usr/bin/env python3
"""Turn a deck whose slides a script builds into a source with static ``<section>`` slides.

Pollinate's model is one HTML source whose slides are top-level ``<section>`` elements: the
revision guard hashes each slide's source text, and the renderer captures each section.
Some decks (exports of slide tools, hand-made ones) have no section in their source: a
script builds the slides when the page loads, often inside shadow DOM, with image paths in
JavaScript strings. ``work.py adopt`` calls ``normalise`` once for such a deck:

1. The source is inlined as for a render (``work_render.Inliner``: local stylesheets,
   scripts and images, remote stylesheets through the font cache) and opened in the pinned
   Chromium the renderer uses, with the source file as its base URL, so a path a script
   builds from a string resolves against the source's folder, as every other reference does
   in render. The page may load only the files inside the work folder and ``data:``,
   ``blob:`` and ``about:`` URLs; everything else is blocked and reported.
2. The built slides are found: the top-level ``<section>`` elements of the composed tree
   (light DOM and open shadow roots), else elements marked ``.slide``, ``[data-slide]`` or
   ``[aria-roledescription=slide]``. Each is shown in turn (the other slides hidden, the
   page's chrome around it hidden, animations finished), screenshotted, and serialised as a
   static ``<section>``: shadow roots and slots flattened, every element's computed style
   written as its ``style`` attribute (only the properties that differ from what the
   element would get anyway: the browser default for its tag, or the inherited value),
   ``::before`` / ``::after`` as rules of a ``<style>`` inside the slide, canvases as
   images, ``blob:`` URLs as ``data:`` URLs, and every file URL inside the work folder as a
   path relative to the source, so render resolves and inlines it under its usual rules.
   A file outside the work folder refuses the adopt.
3. The new source (``<name>.static.html`` next to the original, which stays untouched) keeps
   the original's ``@font-face`` rules (a stylesheet holding only those stays a ``<link>``)
   and no script; nothing else of the document's stylesheets, since the computed styles
   carry what they did and their rules would now also match the flattened slides.
4. The new source is rendered with ``work_render.render`` and each slide compared with the
   original page's capture: the share of pixels where a colour channel differs by more
   than PIXEL_TOLERANCE. A slide above ADOPT_DIFF_MAX, a different slide count, or no
   slide at all refuses the adopt (``NormaliseError``, naming the slide) and the new
   source is removed.

What is not carried, and is then caught by the comparison: fonts a script adds through the
FontFace API, CSS counters, a canvas drawn from a file (the browser refuses to export it).
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import work_render  # noqa: E402

# Share of a slide's pixels that may differ. The copy is drawn by the same Chromium with the
# same fonts: a faithful one measures 0; a paragraph set in capitals instead measured 0.5 %.
ADOPT_DIFF_MAX = 0.002
PIXEL_TOLERANCE = 40        # a pixel differs when a colour channel differs by more than this
BUILD_WAIT_MS = 5000        # how long the page's script may take to build its slides
BUILD_QUIET_MS = 1000       # the slide count must stay the same this long to count as built
MAX_ALLOWED_FILES = 20000   # files of the work folder the page may load
STATIC_SUFFIX = ".static"
_SKIP_DIRS = {".versions", "out", "review", ".pollinate-draft", "node_modules", ".git"}
_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^{}]*\}", re.I)
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)


class NormaliseError(Exception):
    """The deck cannot be normalised, or its normalised slides differ from the page's.

    ``report`` holds what was measured (the per-slide difference) for adopt's output.
    """

    def __init__(self, message: str, report=None):
        super().__init__(message)
        self.report = report or {}


def has_script(text: str) -> bool:
    return any(t["tag"] == "script" for t in work_render._TagScanner(text).tags)


# ── in the page ────────────────────────────────────────────────────────────

# Helpers every snippet below starts with (the driver evaluates one function per request).
_HELPERS = r"""
  const PZ = window.__pollinateNormalise || (window.__pollinateNormalise = {saved: []});
  const parentOf = (n) => n.assignedSlot
    || (n.parentNode instanceof ShadowRoot ? n.parentNode.host : n.parentElement);
  const childrenOf = (el) => {
    if (el.localName === 'slot') {
      const assigned = el.assignedElements({flatten: true});
      return assigned.length ? assigned : Array.from(el.children);
    }
    if (el.shadowRoot) return Array.from(el.shadowRoot.children);
    return Array.from(el.children);
  };
  const allRoots = () => {
    const roots = [document];
    for (let k = 0; k < roots.length; k++) {
      for (const el of roots[k].querySelectorAll('*')) if (el.shadowRoot) roots.push(el.shadowRoot);
    }
    return roots;
  };
"""

FIND_SLIDES_JS = r"""
async ({waitMs, quietMs}) => {
""" + _HELPERS + r"""
  const find = (match) => {
    const found = [];
    const walk = (el) => {
      for (const c of childrenOf(el)) {
        if (match(c)) { found.push(c); continue; }
        walk(c);
      }
    };
    walk(document.body || document.documentElement);
    return found;
  };
  const isSection = (el) => el.localName === 'section';
  const isSlide = (el) => (el.classList && el.classList.contains('slide'))
    || el.hasAttribute('data-slide') || el.getAttribute('aria-roledescription') === 'slide';
  // A script may build its slides over time (after an image loads, in animation frames):
  // the slides count as built once their number has stayed the same for quietMs.
  const t0 = performance.now();
  let slides = [], last = -1, since = t0, settled = false;
  for (;;) {
    slides = find(isSection);
    if (!slides.length) slides = find(isSlide);
    const now = performance.now();
    if (slides.length !== last) { last = slides.length; since = now; }
    else if (slides.length && document.readyState === 'complete' && now - since >= quietMs) {
      settled = true;
      break;
    }
    if (now - t0 > waitMs) break;
    await new Promise(r => setTimeout(r, 100));
  }
  PZ.slides = slides;
  slides.forEach((s, i) => s.setAttribute('data-pollinate-orig', String(i)));
  return {count: slides.length, settled: settled, lang: document.documentElement.lang || ''};
}
"""

# Show slide i alone: the other slides display:none, the page's other parts around it
# hidden, the slide itself visible; animations finished (infinite ones cancelled, as the
# screenshot does), fonts and images loaded. Every inline style changed is restored by the
# next call (and by RESTORE_JS).
SHOW_SLIDE_JS = r"""
async (i) => {
""" + _HELPERS + r"""
  for (const [el, prev] of PZ.saved.reverse()) {
    if (prev === null) el.removeAttribute('style'); else el.setAttribute('style', prev);
  }
  PZ.saved = [];
  const touched = new Set();
  const force = (el, prop, value) => {
    if (!touched.has(el)) { touched.add(el); PZ.saved.push([el, el.getAttribute('style')]); }
    el.style.setProperty(prop, value, 'important');
  };
  const slides = PZ.slides;
  const el = slides[i];
  let shown = null;
  for (const s of slides) {
    const d = getComputedStyle(s).display;
    if (d !== 'none') { shown = d; break; }
  }
  slides.forEach((s, j) => { if (j !== i) force(s, 'display', 'none'); });
  if (getComputedStyle(el).display === 'none') force(el, 'display', shown || 'block');
  force(el, 'visibility', 'visible');
  force(el, 'opacity', '1');
  // A deck runtime often scales its stage to fit the window: the slide is captured at its
  // authored size, so a scale on it or on any ancestor (transform, scale, zoom) is undone.
  const unscale = (n) => {
    const cs = getComputedStyle(n);
    if (cs.transform && cs.transform !== 'none') force(n, 'transform', 'none');
    if (cs.scale && cs.scale !== 'none') force(n, 'scale', 'none');
    if (cs.zoom && cs.zoom !== '1' && cs.zoom !== 'normal') force(n, 'zoom', '1');
  };
  unscale(el);
  const isSlide = new Set(slides);
  for (let n = el; n && n !== document.body && n !== document.documentElement; n = parentOf(n)) {
    const p = parentOf(n);
    if (!p) break;
    unscale(p);
    if (p !== document.body && p !== document.documentElement) {
      const cs = getComputedStyle(p);
      if (cs.display === 'none') force(p, 'display', 'block');
      if (cs.opacity === '0') force(p, 'opacity', '1');
    }
    for (const sib of childrenOf(p)) {
      if (sib === n || isSlide.has(sib)) continue;
      if (['style', 'script', 'link', 'template', 'slot'].includes(sib.localName)) continue;
      force(sib, 'visibility', 'hidden');
    }
  }
  for (const root of allRoots()) {
    for (const a of root.getAnimations()) {
      try { a.finish(); } catch (e) { a.cancel(); }
    }
  }
  await document.fonts.ready;
  const waits = [];
  const urlRe = /url\("((?:[^"\\]|\\.)*)"\)/g;
  const visit = (n) => {
    if (n.localName === 'img' && n.decode) waits.push(n.decode().catch(() => null));
    const bg = getComputedStyle(n).backgroundImage;
    for (const m of (bg || '').matchAll(urlRe)) {
      const im = new Image(); im.src = m[1]; waits.push(im.decode().catch(() => null));
    }
    for (const c of childrenOf(n)) visit(c);
  };
  visit(el);
  await Promise.all(waits);
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  return true;
}
"""

RESTORE_JS = r"""
() => {
""" + _HELPERS + r"""
  for (const [el, prev] of PZ.saved.reverse()) {
    if (prev === null) el.removeAttribute('style'); else el.setAttribute('style', prev);
  }
  PZ.saved = [];
  return true;
}
"""

# Inherited CSS properties (computed names): an element without its own value takes its
# parent's, so a value equal to the parent's needs no style of its own. Every other property
# falls back to the browser default for the element's tag.
_INHERITED = """
border-collapse border-spacing caption-side caret-color clip-rule color color-interpolation
color-interpolation-filters color-rendering color-scheme cursor direction dominant-baseline
empty-cells fill fill-opacity fill-rule font-family font-feature-settings font-kerning
font-optical-sizing font-palette font-size font-size-adjust font-stretch font-style
font-synthesis-small-caps font-synthesis-style font-synthesis-weight font-variant
font-variant-alternates font-variant-caps font-variant-east-asian font-variant-emoji
font-variant-ligatures font-variant-numeric font-variant-position font-variation-settings
font-weight forced-color-adjust hyphenate-character hyphenate-limit-chars hyphens
image-orientation image-rendering letter-spacing line-break line-height list-style-image
list-style-position list-style-type marker-end marker-mid marker-start math-depth math-shift
math-style orphans overflow-wrap paint-order pointer-events print-color-adjust quotes
ruby-align ruby-position shape-rendering speak stroke stroke-dasharray stroke-dashoffset
stroke-linecap stroke-linejoin stroke-miterlimit stroke-opacity stroke-width tab-size
text-align text-align-last text-anchor text-autospace text-combine-upright
text-decoration-skip-ink text-emphasis-color text-emphasis-position text-emphasis-style
text-indent text-justify text-orientation text-rendering text-shadow text-size-adjust
text-spacing-trim text-transform text-underline-offset text-underline-position text-wrap-mode
text-wrap-style visibility white-space-collapse widows word-break word-spacing writing-mode
accent-color -webkit-border-horizontal-spacing -webkit-border-vertical-spacing
-webkit-font-smoothing -webkit-locale -webkit-rtl-ordering -webkit-tap-highlight-color
-webkit-text-combine -webkit-text-fill-color -webkit-text-orientation -webkit-text-security
-webkit-text-stroke-color -webkit-text-stroke-width -webkit-user-modify -webkit-writing-mode
-webkit-line-break -webkit-hyphenate-character -webkit-highlight
""".split()

# Serialise slide i as static HTML. ``ctx``: {i, base, root, doc} where ``base`` is the URL of
# the folder the new source is written to and ``root`` the work folder's URL (both ending
# in "/"), ``doc`` the source file's URL (the page's base). Returns {html, outside, notes}.
SERIALISE_JS = r"""
async (ctx) => {
""" + _HELPERS + r"""
  const INHERITED = new Set(__INHERITED__);
  const SKIP_TAGS = new Set(['script', 'style', 'link', 'meta', 'template', 'noscript', 'base', 'title']);
  const VOID = new Set(['area', 'br', 'col', 'embed', 'hr', 'img', 'input', 'source', 'track', 'wbr']);
  const URL_ATTRS = new Set(['src', 'poster', 'data', 'href', 'xlink:href']);
  const TOP_DROP = new Set(['position', 'top', 'right', 'bottom', 'left', 'z-index', 'float',
    'transform', 'translate', 'rotate', 'scale', 'margin-top', 'margin-right', 'margin-bottom',
    'margin-left', 'inset-block-start', 'inset-block-end', 'inset-inline-start', 'inset-inline-end',
    'margin-block-start', 'margin-block-end', 'margin-inline-start', 'margin-inline-end']);
  const SVG = 'http://www.w3.org/2000/svg';
  // Logical properties (block/inline, start/end radii) only rename the physical ones, whose
  // computed values are written; colours that default to currentcolor are left out when they
  // equal the element's colour; an origin matters only with a transform or perspective.
  const LOGICAL = /(^|-)(block|inline)(-|$)|^border-(start|end)-(start|end)-radius$/;
  const CURRENT = new Set(['border-top-color', 'border-right-color', 'border-bottom-color',
    'border-left-color', 'outline-color', 'caret-color', 'column-rule-color', 'row-rule-color', 'text-decoration-color',
    'text-emphasis-color', '-webkit-text-fill-color', '-webkit-text-stroke-color']);
  const skipProp = (p) => p.startsWith('--') || p.startsWith('animation') || p.startsWith('transition')
    || p === 'will-change' || p === '-webkit-text-decorations-in-effect' || p === 'content-visibility'
    || p === '-webkit-locale' || LOGICAL.test(p);
  const slide = PZ.slides[ctx.i];
  const outside = new Set(), notes = [];

  // browser defaults per tag, from an empty frame
  if (!PZ.frame) {
    const f = document.createElement('iframe');
    f.setAttribute('aria-hidden', 'true');
    f.style.cssText = 'position:absolute;left:-9999px;top:0;width:10px;height:10px;border:0';
    document.documentElement.appendChild(f);
    const d = f.contentDocument;
    d.open();
    d.write('<!doctype html><html><head><style>.pz::before,.pz::after{content:""}</style></head>'
            + '<body><svg xmlns="' + SVG + '"></svg></body></html>');
    d.close();
    PZ.frame = f;
    PZ.defaults = new Map();
  }
  const snapshot = (cs) => {
    const o = {};
    for (let k = 0; k < cs.length; k++) o[cs[k]] = cs.getPropertyValue(cs[k]);
    return o;
  };
  const defaultsFor = (tag, ns, pseudo) => {
    const key = ns + ' ' + tag + ' ' + (pseudo || '');
    if (PZ.defaults.has(key)) return PZ.defaults.get(key);
    const d = PZ.frame.contentDocument;
    let el;
    if (ns === SVG) { el = d.createElementNS(SVG, tag); d.querySelector('svg').appendChild(el); }
    else { el = d.createElement(tag); if (pseudo) el.className = 'pz'; d.body.appendChild(el); }
    const o = snapshot(PZ.frame.contentWindow.getComputedStyle(el, pseudo || null));
    el.remove();
    PZ.defaults.set(key, o);
    return o;
  };

  // scope of ids: ids inside a shadow root get a prefix, so two slides' "#g" stay apart
  const scopes = new Map();
  const prefixOf = (n) => {
    const r = n.getRootNode();
    if (r === document || !(r instanceof ShadowRoot)) return '';
    if (!scopes.has(r)) scopes.set(r, 'pz' + ctx.i + '-' + scopes.size + '-');
    return scopes.get(r);
  };
  const splitParts = (u) => u.replace(/[?#].*$/, '').split('/').filter((x, k, a) => k < a.length - 1 || x);
  const relative = (from, to) => {
    const a = from.split('/').filter(Boolean), b = to.split('/');
    let k = 0;
    while (k < a.length && k < b.length - 1 && a[k] === b[k]) k++;
    return '../'.repeat(a.length - k) + b.slice(k).join('/');
  };
  // blob: URLs become data: URLs (they die with the page)
  const blobs = new Map();
  const collectBlobs = async (n) => {
    const urls = [];
    if (n.localName === 'img') urls.push(n.currentSrc || n.src);
    for (const m of (n.getAttribute('style') || '').matchAll(/blob:[^"')\s]+/g)) urls.push(m[0]);
    const cs = getComputedStyle(n);
    for (let k = 0; k < cs.length; k++) {
      const v = cs.getPropertyValue(cs[k]);
      if (v.includes('blob:')) for (const m of v.matchAll(/blob:[^"')\s]+/g)) urls.push(m[0]);
    }
    for (const u of urls) {
      if (!u || !u.startsWith('blob:') || blobs.has(u)) continue;
      try {
        const b = await (await fetch(u)).blob();
        blobs.set(u, await new Promise((res, rej) => {
          const fr = new FileReader(); fr.onload = () => res(fr.result); fr.onerror = rej; fr.readAsDataURL(b);
        }));
      } catch (e) { notes.push('a blob: URL could not be read: ' + u); blobs.set(u, u); }
    }
    for (const c of childrenOf(n)) await collectBlobs(c);
  };
  await collectBlobs(slide);

  const pageUrls = [location.href.replace(/#.*$/, ''), ctx.doc];
  const rewrite = (u, node) => {
    if (!u) return u;
    for (const p of pageUrls) if (u.startsWith(p + '#')) u = u.slice(p.length);
    if (u.startsWith('#')) return '#' + prefixOf(node) + u.slice(1);
    if (u.startsWith('data:') || u.startsWith('about:')) return u;
    if (u.startsWith('blob:')) return blobs.get(u) || u;
    if (u.startsWith('file:')) {
      const clean = u.replace(/[?#].*$/, '');
      if (clean.startsWith(ctx.root)) return relative(ctx.base.slice(ctx.root.length), clean.slice(ctx.root.length));
      outside.add(decodeURI(clean));
      return u;
    }
    return u;
  };
  const cssRewrite = (v, node) => v.replace(/url\("((?:[^"\\]|\\.)*)"\)/g, (m, raw) => {
    const u = raw.replace(/\\(.)/g, '$1');
    return 'url("' + rewrite(u, node).replace(/["\\]/g, '\\$&') + '")';
  });
  const esc = (t) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const escAttr = (t) => esc(t).replace(/"/g, '&quot;');
  const declarations = (cs, parent, def, drop) => {
    const out = [];
    for (let k = 0; k < cs.length; k++) {
      const p = cs[k];
      if (skipProp(p) || (drop && drop.has(p))) continue;
      const v = cs.getPropertyValue(p);
      const ref = INHERITED.has(p) ? parent[p] : def[p];
      if (v === ref || v === '') continue;
      if (CURRENT.has(p) && v === cs.getPropertyValue('color')) continue;
      if ((p === 'transform-origin' && cs.getPropertyValue('transform') === 'none')
          || (p === 'perspective-origin' && cs.getPropertyValue('perspective') === 'none')) continue;
      out.push(p + ':' + v);
    }
    return out;
  };
  const pseudoRules = [];
  let pseudoCount = 0;

  const emit = (el, parentStyle, top) => {
    const ns = el.namespaceURI;
    let tag = el.localName;
    if (tag === 'slot') return childrenSerialised(el, parentStyle);
    if (SKIP_TAGS.has(tag)) return '';
    if (tag === 'source' && el.parentElement && el.parentElement.localName === 'picture') return '';
    const cs = getComputedStyle(el);
    const own = snapshot(cs);
    let outTag = tag;
    if (top) outTag = 'section';
    else if (ns !== SVG && (tag.includes('-') || el instanceof HTMLUnknownElement)) outTag = 'div';
    if (tag === 'canvas') outTag = 'img';
    const def = defaultsFor(outTag, ns === SVG ? SVG : 'html');
    const decls = declarations(cs, parentStyle, def, top ? TOP_DROP : null).map(d => cssRewrite(d, el));
    // The slide's own place on the page is dropped (TOP_DROP), but a positioned slide is the
    // containing block of its absolutely positioned children: it stays one, in flow.
    if (top && cs.position !== 'static') decls.push('position:relative');
    if (top && cs.backgroundImage === 'none' && /^(transparent|rgba\(0, 0, 0, 0\))$/.test(cs.backgroundColor)) {
      // a transparent slide shows the stage behind it: the nearest coloured ancestor's colour
      for (let a = parentOf(el); a && a !== document.body && a !== document.documentElement; a = parentOf(a)) {
        const c = getComputedStyle(a).backgroundColor;
        if (!/^(transparent|rgba\(0, 0, 0, 0\))$/.test(c)) { decls.push('background-color:' + c); break; }
      }
    }
    const attrs = [];
    for (const a of Array.from(el.attributes)) {
      const name = a.name;
      if (name === 'style' || name === 'slot' || name === 'part' || name === 'exportparts' || name === 'is'
          || name === 'nonce' || name === 'data-pollinate-orig' || name.startsWith('on')) continue;
      if (tag === 'img' && (name === 'src' || name === 'srcset' || name === 'sizes' || name === 'loading')) continue;
      if (tag === 'canvas' && (name === 'width' || name === 'height')) continue;
      let v = a.value;
      if (name === 'id') v = prefixOf(el) + v;
      else if (URL_ATTRS.has(name) && !(name === 'href' && (tag === 'a' || tag === 'area'))) {
        if (v.startsWith('#')) v = '#' + prefixOf(el) + v.slice(1);
        else if (!/^(data|javascript|mailto|tel|about):/i.test(v)) {
          try { v = rewrite(new URL(v, el.baseURI).href, el); } catch (e) { /* keep it */ }
        }
      }
      attrs.push(name + '="' + escAttr(v) + '"');
    }
    if (tag === 'img') {
      const u = el.currentSrc || el.src;
      if (u) attrs.push('src="' + escAttr(rewrite(u, el)) + '"');
    }
    if (tag === 'canvas') {
      try { attrs.push('src="' + escAttr(el.toDataURL()) + '"'); }
      catch (e) { notes.push('a canvas could not be exported (it shows a picture from a file)'); }
    }
    if (ns !== SVG) {
      const classes = [];
      for (const pseudo of ['::before', '::after']) {
        const pcs = getComputedStyle(el, pseudo);
        const content = pcs.getPropertyValue('content');
        if (!content || content === 'none' || content === 'normal') continue;
        const cls = 'pz-' + ctx.i + '-' + (++pseudoCount);
        classes.push(cls);
        const pdef = defaultsFor('div', 'html', pseudo);
        const pd = declarations(pcs, own, pdef, null).map(d => cssRewrite(d, el));
        if (!pd.some(d => d.startsWith('content:'))) pd.push('content:' + content);
        pseudoRules.push('.' + cls + pseudo + '{' + pd.join(';') + '}');
      }
      if (classes.length) {
        const k = attrs.findIndex(a => a.startsWith('class="'));
        if (k >= 0) attrs[k] = attrs[k].slice(0, -1) + ' ' + classes.join(' ') + '"';
        else attrs.push('class="' + classes.join(' ') + '"');
      }
    }
    if (decls.length) attrs.push('style="' + escAttr(decls.join(';')) + '"');
    const open = '<' + outTag + (attrs.length ? ' ' + attrs.join(' ') : '') + '>';
    if (outTag === 'img' || (ns !== SVG && VOID.has(outTag))) return open;
    let inner;
    if (tag === 'textarea') inner = esc(el.value);
    else inner = childrenSerialised(el.shadowRoot || el, own, el);
    if (top && pseudoRules.length) {
      inner = '<style>' + pseudoRules.join('\n').replace(/<\/(style)/gi, '<\\/$1') + '</style>' + inner;
    }
    return open + inner + '</' + outTag + '>';
  };
  const childrenSerialised = (container, parentStyle) => {
    let out = '';
    const nodes = container.localName === 'slot'
      ? (container.assignedNodes({flatten: true}).length ? container.assignedNodes({flatten: true})
         : Array.from(container.childNodes))
      : Array.from(container.childNodes);
    for (const n of nodes) {
      if (n.nodeType === 3) out += esc(n.data);
      else if (n.nodeType === 1) out += emit(n, parentStyle, false);
    }
    return out;
  };
  const bodyStyle = snapshot(getComputedStyle(document.body));
  const htmlOut = emit(slide, bodyStyle, true);
  return {html: htmlOut, outside: Array.from(outside), notes: notes};
}
""".replace("__INHERITED__", json.dumps(_INHERITED))

# The document around the slides: body and html styles that reach the slides (inherited
# values, backgrounds, colour scheme), compared with an empty page's.
PAGE_JS = r"""
() => {
""" + _HELPERS + r"""
  const INHERITED = new Set(__INHERITED__);
  const d = PZ.frame.contentDocument;
  const pick = (el, ref, keep) => {
    const cs = getComputedStyle(el), dcs = PZ.frame.contentWindow.getComputedStyle(ref);
    const out = [];
    for (let k = 0; k < cs.length; k++) {
      const p = cs[k];
      if (!keep(p)) continue;
      const v = cs.getPropertyValue(p);
      if (v !== dcs.getPropertyValue(p)) out.push(p + ':' + v);
    }
    return out.join(';');
  };
  const bg = (p) => p.startsWith('background') || p === 'color-scheme';
  return {
    body: pick(document.body, d.body, (p) => !p.startsWith('--') && p !== '-webkit-locale' && (INHERITED.has(p) || bg(p))),
    html: pick(document.documentElement, d.documentElement, bg),
  };
}
""".replace("__INHERITED__", json.dumps(_INHERITED))


# ── fonts of the document ──────────────────────────────────────────────────

class _FontFaces(work_render.Inliner):
    """The document's stylesheets with @import followed and every url() rebased for a file
    in ``dest_dir``: local files as paths relative to it, remote ones as absolute URLs."""

    def __init__(self, root: Path, dest_dir: Path, findings: list):
        super().__init__(root, findings)
        self.dest_dir = dest_dir

    def _local_data(self, ref: str, base_dir: Path, root: Path) -> str:
        target = work_render.resolve_local(ref, base_dir, root)
        if target is None:
            return ref
        rel = os.path.relpath(target, self.dest_dir).replace(os.sep, "/")
        return urllib.parse.quote(rel, safe="/-._~!$&'()*+,;=:@")

    def _remote_file_data(self, url: str) -> str:
        return url

    def stylesheet(self, ref: str, base_dir: Path, root, depth: int = 0):
        if not work_render._is_remote(ref):
            return super().stylesheet(ref, base_dir, root, depth)
        url = work_render._abs_url(ref)
        try:
            css_path = work_render.cached_remote_css(url)
        except work_render.FetchError as exc:
            self.findings.append(work_render._finding("font_fetch", "fail", str(exc), where=url))
            return None
        names = json.loads((css_path.parent / "source.json").read_text(encoding="utf-8"))["files"]
        back = {name: absolute for absolute, name in names.items()}
        text = work_render._CSS_URL_RE.sub(
            lambda m: f'url("{back.get(m.group("u").strip(), m.group("u"))}")',
            work_render.read_text(css_path))
        return self.css(text, css_path.parent, css_path.parent, depth)


def _only_font_faces(css: str) -> bool:
    rest = _FONT_FACE_RE.sub("", _CSS_COMMENT_RE.sub("", css))
    rest = re.sub(r"@charset\s+[^;]*;", "", rest, flags=re.I)
    return not rest.strip()


def font_head(text: str, source: Path, src_root: Path, findings: list) -> str:
    """The original's @font-face rules for the new source: a stylesheet holding nothing
    else stays a <link>; the font faces of any other stylesheet or <style> are copied."""
    ff = _FontFaces(src_root, source.parent, findings)
    scan = work_render._TagScanner(text)
    parts = []
    for tag in scan.tags:
        if tag["tag"] != "link":
            continue
        amap = {k: v for k, v in tag["attrs"]}
        href = (amap.get("href") or "").strip()
        if "stylesheet" not in (amap.get("rel") or "").lower().split() or not href:
            continue
        body = ff.stylesheet(href, source.parent, ff.root)
        if body is None:
            continue
        media = amap.get("media")
        if _only_font_faces(body) and _FONT_FACE_RE.search(body):
            new_href = href if work_render._is_remote(href) else ff._local_data(href, source.parent, ff.root)
            attr = f' media="{html.escape(media, quote=True)}"' if media else ""
            parts.append(f'<link rel="stylesheet" href="{html.escape(new_href, quote=True)}"{attr}>')
        else:
            faces = _FONT_FACE_RE.findall(_CSS_COMMENT_RE.sub("", body))
            if faces:
                parts.append("<style>\n" + work_render._style_safe("\n".join(faces)) + "\n</style>")
    for start, end in scan.style_ranges:
        body = ff.css(text[start:end], source.parent)
        faces = _FONT_FACE_RE.findall(_CSS_COMMENT_RE.sub("", body))
        if faces:
            parts.append("<style>\n" + work_render._style_safe("\n".join(faces)) + "\n</style>")
    return "\n".join(parts)


# ── capture ────────────────────────────────────────────────────────────────

def _file_urls(path: Path) -> set:
    """The URLs Chromium may ask for a file under: Python's and the browser's escaping."""
    posix = path.as_posix()
    return {path.as_uri(), "file://" + urllib.parse.quote(posix, safe="/-._~!$&'()*+,;=:@")}


def _allowed_files(src_root: Path) -> set:
    allowed: set = set()
    count = 0
    root = src_root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if p.is_symlink():
                try:
                    p.resolve().relative_to(root)
                except (ValueError, OSError):
                    continue
            allowed |= _file_urls(p)
            count += 1
            if count >= MAX_ALLOWED_FILES:
                return allowed
    return allowed


def _with_base(text: str, base_url: str) -> str:
    """The page with a <base> naming the source file as the first element of its head."""
    tag = f'<base href="{html.escape(base_url, quote=True)}">'
    for pattern in (r"<head\b[^>]*>", r"<html\b[^>]*>", r"<!doctype\b[^>]*>"):
        m = re.search(pattern, text, re.I)
        if m:                       # never before the doctype: that would be quirks mode
            return text[:m.end()] + tag + text[m.end():]
    return tag + text


def _dir_url(path: Path) -> str:
    return path.resolve().as_uri().rstrip("/") + "/"


def capture(src_root: Path, source: Path, w: int, h: int, dest_dir: Path) -> dict:
    """Open the inlined page and return {slides: [{png, html, outside, notes}], page, blocked,
    findings, lang}."""
    findings: list = []
    text = work_render.Inliner(src_root, findings).html(work_render.read_text(source), source.parent)
    text = _with_base(text, source.resolve().as_uri())
    tmpdir = Path(tempfile.mkdtemp(prefix="pollinate-adopt-"))
    browser = None
    try:
        doc = tmpdir / "page.html"
        doc.write_bytes(text.encode("utf-8", "surrogateescape"))
        doc_url = doc.resolve().as_uri()
        allowed = _allowed_files(src_root) | {doc_url}
        browser = work_render._Browser()
        page = browser.open(w, h, doc_url, allowed)
        slides = []
        try:
            page.evaluate(work_render._SETTLE_JS)
            found = page.evaluate(FIND_SLIDES_JS, {"waitMs": BUILD_WAIT_MS, "quietMs": BUILD_QUIET_MS})
            if found["count"] and not found["settled"]:
                raise NormaliseError(
                    f"the page was still adding slides after {BUILD_WAIT_MS // 1000}s "
                    f"({found['count']} so far), so its slides cannot be taken as a whole")
            ctx = {"base": _dir_url(dest_dir), "root": _dir_url(src_root),
                   "doc": source.resolve().as_uri()}
            for i in range(found["count"]):
                page.evaluate(SHOW_SLIDE_JS, i)
                try:
                    png = page.screenshot(f'[data-pollinate-orig="{i}"]')
                except work_render.RenderError as exc:
                    raise NormaliseError(f"slide {i + 1} of the page cannot be captured: "
                                         f"{work_render._one_line(str(exc), 300)}") from None
                res = page.evaluate(SERIALISE_JS, dict(ctx, i=i))
                slides.append(dict(res, png=png))
            page.evaluate(RESTORE_JS)
            page_style = page.evaluate(PAGE_JS) if slides else {"body": "", "html": ""}
        finally:
            page.close()
        blocked = browser.close()
    finally:
        if browser is not None:
            browser._stop(kill=True)
        shutil.rmtree(tmpdir, ignore_errors=True)
    return {"slides": slides, "page": page_style, "blocked": blocked, "findings": findings,
            "lang": found.get("lang") or ""}


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _write_new(dest: Path, data: bytes) -> None:
    """Create ``dest`` and write ``data``; refused when anything (a symlink too) is there."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(dest, flags, 0o644)
    except FileExistsError:
        raise NormaliseError(f"{dest.name} already exists; move it away and adopt again") from None
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def rendered_in_order(slides_dir: Path) -> list:
    """The slide PNGs render wrote (``NN-<id>.png``, NN from 01), in slide order: by the
    number, so slide 100 comes after slide 99, not after slide 10."""
    def number(p: Path) -> int:
        head = p.name.split("-", 1)[0]
        return int(head) if head.isdigit() else 1 << 30
    return sorted(slides_dir.glob("*.png"), key=lambda p: (number(p), p.name))


# ── comparison ─────────────────────────────────────────────────────────────

def slide_diff(a: bytes, b: bytes) -> float:
    """The share of pixels where a colour channel differs by more than PIXEL_TOLERANCE;
    1.0 when the pictures differ in size."""
    from PIL import Image, ImageChops  # Pillow ships with the SwarmAI backend
    ia, ib = Image.open(BytesIO(a)).convert("RGB"), Image.open(BytesIO(b)).convert("RGB")
    if ia.size != ib.size:
        return 1.0
    r, g, bl = ImageChops.difference(ia, ib).split()
    most = ImageChops.lighter(ImageChops.lighter(r, g), bl)
    hist = most.histogram()
    return sum(hist[PIXEL_TOLERANCE + 1:]) / float(ia.size[0] * ia.size[1])


def document(cap: dict, fonts: str, title: str, origin_name: str) -> str:
    lang = f' lang="{html.escape(cap["lang"], quote=True)}"' if cap["lang"] else ""
    html_style = cap["page"].get("html") or ""
    body_style = cap["page"].get("body") or ""
    hs = f' style="{html.escape(html_style, quote=True)}"' if html_style else ""
    bs = f' style="{html.escape(body_style, quote=True)}"' if body_style else ""
    # A comment ends only at "-->" or "--!>": without "<" and ">" no file name can end it.
    shown = re.sub(r"[<>]", "_", origin_name)
    note = (f"<!-- Made by Pollinate's adopt from {shown}, whose slides a script builds: each "
            "section is a built slide with its computed styles. This file is the work's source; "
            "the original is kept as its origin. -->")
    sections = "\n".join(s["html"] for s in cap["slides"])
    return (f"<!doctype html>\n<html{lang}{hs}>\n<head>\n<meta charset=\"utf-8\">\n"
            f"<title>{html.escape(title)}</title>\n{note}\n{fonts + chr(10) if fonts else ''}</head>\n"
            f"<body{bs}>\n{sections}\n</body>\n</html>\n")


def normalise(src_root: Path, rel: str, size: dict, title: str, infer_size: bool = False) -> dict:
    """Write ``<name>.static.html`` next to the source with the built slides as static
    sections, check it renders as the page does, and return the report (``source`` is the
    new file relative to ``src_root``). With *infer_size* (no size was asked for), the
    slides' own authored size, when they all share one, is the canvas: it is in the report
    as ``size``. Raises NormaliseError (nothing left behind)."""
    src_root = Path(src_root).resolve()
    source = (src_root / rel).resolve()
    dest = source.with_name(source.stem + STATIC_SUFFIX + source.suffix)
    dest_rel = dest.relative_to(src_root).as_posix()
    if os.path.lexists(dest):       # a file, or a symlink (even one pointing nowhere)
        raise NormaliseError(f"{dest_rel} already exists; move it away to adopt {rel} again")
    if not _inside(dest.parent.resolve(), src_root):
        raise NormaliseError(f"{dest_rel} would be written outside the work folder")
    w, h = int(size["w"]), int(size["h"])
    cap = capture(src_root, source, w, h, dest.parent)
    report = {"from": rel, "source": dest_rel, "threshold": ADOPT_DIFF_MAX,
              "blocked": cap["blocked"], "slides": []}
    page_fails = [f for f in cap["findings"] if f.get("level") == "fail"]
    if page_fails:
        report["page_findings"] = page_fails
    notes = sorted({n for s in cap["slides"] for n in s["notes"]})
    if notes:
        report["notes"] = notes
    if not cap["slides"]:
        raise NormaliseError(
            f"{rel} has no <section> slides in its source and its script built none that can be "
            "found (top-level <section> elements, or .slide / [data-slide] elements, in the page or "
            "its open shadow roots)"
            + "".join(f"; {f['msg']}" for f in page_fails[:3]), report)
    outside = sorted({u for s in cap["slides"] for u in s["outside"]})
    if outside:
        raise NormaliseError(
            "the built slides use files outside the work folder: " + ", ".join(outside)
            + "; copy them into the work and link them there", report)
    if infer_size:
        from PIL import Image  # Pillow ships with the SwarmAI backend
        sizes = {Image.open(BytesIO(s["png"])).size for s in cap["slides"]}
        if len(sizes) == 1:
            (sw, sh), = sizes
            if (sw, sh) != (w, h):
                size = {"w": sw, "h": sh}
            report["size"] = {"w": sw, "h": sh}
    findings: list = []
    fonts = font_head(work_render.read_text(source), source, src_root, findings)
    _write_new(dest, document(cap, fonts, title, source.name).encode("utf-8", "surrogateescape"))
    try:
        out = Path(tempfile.mkdtemp(prefix="pollinate-adopt-render-"))
        try:
            res = work_render.render(src_root, dest_rel, "deck", size, out, None, ["png"])
            rendered = [p.read_bytes() for p in rendered_in_order(out / "slides")]
        finally:
            shutil.rmtree(out, ignore_errors=True)
        report["render_findings"] = [f for f in res["findings"] if f.get("level") == "fail"]
        for i, s in enumerate(cap["slides"]):
            diff = slide_diff(s["png"], rendered[i]) if i < len(rendered) else 1.0
            report["slides"].append({"slide": i + 1, "diff": round(diff, 5)})
        if len(rendered) != len(cap["slides"]):
            raise NormaliseError(
                f"the page shows {len(cap['slides'])} slides but the static source renders "
                f"{len(rendered)}", report)
        worst = [s for s in report["slides"] if s["diff"] > ADOPT_DIFF_MAX]
        if worst:
            listed = ", ".join(f"slide {s['slide']} ({s['diff']:.2%} of its pixels)" for s in worst)
            raise NormaliseError(
                f"the static source does not render as the page does: {listed} differ by more "
                f"than {ADOPT_DIFF_MAX:.2%}. The page uses something a static copy cannot carry "
                "(a font added by a script, a CSS counter, a canvas drawn from a file): "
                f"give {rel} static <section> slides, or drop what a copy cannot carry, "
                "and adopt again", report)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return report
