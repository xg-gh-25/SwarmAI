/* s_motion-video film layer: the parts every scene of one film shares.
 *
 * Load after scene-runtime.js, together with the project's generated data:
 *   <script src="/skill/runtime/film-layer.js"></script>
 *   <script src="/project/scenes/film-data.js"></script>     (written by scripts/film.py; re-run after tts.py)
 * and call FL.setup(tl, opts) right after creating the scene's timeline, before its own tweens.
 *
 * Parts (each optional; switched on for the film in film.json, see templates/film.json):
 *   plate     background plate behind #camera (an image from the project's assets/ and/or a class), slow drift
 *   mask      directional shade over the plate (left | right | center | warm)
 *   vignette  edge darkening over the plate
 *   kicker    chapter number, chapter name and section title, top left, static
 *   progress  film-wide progress bar on the bottom edge with chapter marks; neighbours meet exactly
 *   push      shot-long camera push of #camera in log space (constant perceived speed); true (the default) pushes at
 *             PUSH_RATE per second whatever the scene's length, a number is the camera scale at the scene end
 * opts (per scene, all optional): { plate: false | {class, drift}, mask: false | "left" | ..., vignette: false |
 *   true | "classes", kicker: false, progress: false, push: false | true | 1.02, origin: "50% 40%" }.
 * push is at most PUSH_MAX (1.05, the same cap scripts/film.py enforces for film.json): a larger push can crop text
 * at the frame edge. The default (true) grows the scale by PUSH_RATE per second, the old 1.03 over a 6 s scene,
 * capped at PUSH_MAX: content at the style's margins then moves at least as fast as a viewer sees motion (the speed
 * scripts/defects.py's freeze check measures, PERCEIVED_SPEED) in every scene up to the 12 s scene cap, where an end
 * scale would slow down as the scene gets longer (tests/test_freeze.py keeps the numbers agreeing). check.py measures the safe area with the camera at rest, so the push never counts as layout.
 * kicker and progress can only be switched off per scene: they need data that film.py writes only when they
 * are on in film.json.
 *
 * type (film.json "type", a film made from a Pollinate deck: scripts/deck_type.py) is the deck's font stacks: the
 * layer loads their font files (FontFace, so the page is ready only once they are) and sets the style's font tokens
 * (runtime/film-styles.json "type": which token is display, body or label) on :root, where --cap-font resolves too.
 *
 * The look belongs to the style. Each part gets a neutral class (fl-*) whose colours and font are --fl-*
 * variables pointing at the style's own tokens, plus the style's own class when it has one
 * (runtime/film-styles.json, film.json "classes"); the neutral rules have zero specificity (:where), so
 * the style's rules always win. The layer never brings a colour or font of its own.
 *
 * Determinism: every move is a timeline tween at time 0 spanning the scene; nothing reads the clock.
 * The layer reads only window.MV_FILM.layer and window.MV_FILM.scenes[MV.id] (never the film totals), so a
 * scene's picture depends only on its own entry; scripts/derive.py relies on that.
 */
(function () {
  // key text hold (project-contract.md; the same numbers as check.py HOLD_*: tests/test_film_layer.py keeps them equal)
  var HOLD_CJK_PER_S = 4.5, HOLD_OTHER_PER_S = 15, HOLD_BASE_S = 1.5;
  // camera push cap (project-contract.md; the same number as film.py PUSH_MAX: tests keep them equal)
  var PUSH_MAX = 1.05, PUSH_MIN = 0.5;
  var PUSH_RATE = Math.log(1.03) / 6;   // the default push (true): log-scale growth per second
  var CJK = /[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\uff66-\uff9f]/;
  function hold(text) {
    var cjk = 0, other = 0;
    for (var ch of text) {
      if (CJK.test(ch)) cjk++;
      else if (!/\s/.test(ch) && !/\p{P}/u.test(ch)) other++;
    }
    return cjk / HOLD_CJK_PER_S + other / HOLD_OTHER_PER_S + HOLD_BASE_S;
  }

  "use strict";
  var CSS = [
    ":where(.fl-plate){position:absolute;inset:-3%;overflow:hidden;pointer-events:none;}",
    ":where(.fl-plate)>:where(img){display:block;width:100%;height:100%;object-fit:cover;}",
    ":where(.fl-mask),:where(.fl-vignette){position:absolute;inset:0;pointer-events:none;}",
    ":where(.fl-mask-left){background:linear-gradient(90deg,var(--fl-shade,rgba(0,0,0,.62)) 0%,transparent 75%);}",
    ":where(.fl-mask-right){background:linear-gradient(270deg,var(--fl-shade,rgba(0,0,0,.62)) 0%,transparent 75%);}",
    ":where(.fl-mask-center){background:radial-gradient(ellipse at 50% 45%,transparent 35%,var(--fl-shade,rgba(0,0,0,.5)) 100%);}",
    ":where(.fl-mask-warm){background:radial-gradient(ellipse at 50% 42%,transparent 10%,var(--fl-shade,rgba(0,0,0,.7)) 90%);}",
    ":where(.fl-vignette){box-shadow:inset 0 0 calc(260 * var(--u)) var(--fl-vignette,rgba(0,0,0,.35));}",
    ":where(.fl-kicker){position:absolute;left:var(--safe-x);top:var(--safe-y);display:flex;align-items:baseline;",
    "gap:calc(18 * var(--u));white-space:nowrap;font-family:var(--fl-font,inherit);font-size:var(--fl-kicker-size,calc(26 * var(--u)));",
    "letter-spacing:calc(3 * var(--u));color:var(--fl-ink,currentColor);}",
    ":where(.fl-kicker) :where(.no){color:var(--fl-accent,var(--fl-ink,currentColor));font-weight:700;}",
    ":where(.fl-kicker) :where(.ch){color:var(--fl-muted,var(--fl-ink,currentColor));}",
    ":where(.fl-progress){position:absolute;left:0;right:0;bottom:0;height:var(--fl-progress-h,calc(5 * var(--u)));",
    "background:var(--fl-rule,transparent);}",
    ":where(.fl-progress-fill){position:absolute;inset:0;transform-origin:0 50%;background:var(--fl-accent,var(--fl-ink,currentColor));}",
    ":where(.fl-progress-mark){position:absolute;top:calc(-1 * var(--fl-progress-h,calc(5 * var(--u))));width:calc(2 * var(--u));",
    "height:calc(3 * var(--fl-progress-h,calc(5 * var(--u))));background:var(--fl-muted,var(--fl-ink,currentColor));}"
  ].join("\n");
  var PER_SCENE = { plate: 1, mask: 1, vignette: 1, kicker: 1, progress: 1, push: 1, origin: 1 };
  var GENERIC = { "serif": 1, "sans-serif": 1, "monospace": 1, "cursive": 1, "fantasy": 1, "system-ui": 1, "ui-serif": 1,
    "ui-sans-serif": 1, "ui-monospace": 1, "ui-rounded": 1, "math": 1, "emoji": 1 };
  var MASKS = { left: 1, right: 1, center: 1, warm: 1 };
  var done = false;

  function fail(msg) { throw new Error("FL: " + msg); }
  function injectCss() {
    if (document.getElementById("fl-base")) return;
    var st = document.createElement("style");
    st.id = "fl-base";
    st.textContent = CSS;
    (document.head || document.documentElement).appendChild(st);
  }
  injectCss();

  function el(tag, cls, parent, before) {
    var e = document.createElement(tag);
    e.className = cls.replace(/\s+/g, " ").trim();
    if (before) before.parentNode.insertBefore(e, before); else parent.appendChild(e);
    return e;
  }
  // the deck's type: its faces loaded through the FontFace API (document.fonts.ready waits for them) and the style's
  // font tokens set on :root to the deck's stacks (names film.py let through: plain family names or generic ones)
  function applyType(T) {
    if (!T || typeof FontFace !== "function") return;
    (T.faces || []).forEach(function (f) {
      var d = { weight: f.weight || "normal", style: f.style || "normal", display: "block" };
      if (f.unicode_range) d.unicodeRange = f.unicode_range;
      var face = new FontFace(f.family, "url(" + JSON.stringify(f.src) + ")", d);
      document.fonts.add(face);
      face.load().catch(function () {
        console.error("FL: the font " + f.family + " (" + f.src + ") did not load: re-run scripts/deck_type.py, then film.py");
      });
    });
    var roles = T.roles || {}, stacks = T.stacks || {}, root = document.documentElement;
    Object.keys(roles).forEach(function (role) {
      var st = stacks[role];
      if (!st || !st.length) return;
      var css = st.map(function (n) { return GENERIC[n] ? n : '"' + n + '"'; }).join(", ");
      roles[role].forEach(function (tok) { root.style.setProperty(tok, css); });
    });
  }

  function film() {
    var F = window.MV_FILM;
    if (!F || !F.scenes || !F.layer) fail("no film data: run \"$SWARM_BACKEND_BIN\" py \"$SKILL_DIR/scripts/film.py\" --project <project> and load " +
      "/project/scenes/film-data.js in the page's <head>");
    return F;
  }
  function sceneEntry(F) {
    var s = F.scenes[MV.id];
    if (!s) fail("scene " + MV.id + " is not in scenes/film-data.js: re-run scripts/film.py --project <project>");
    if (Math.abs(+s.duration - MV.duration) > 0.5 / MV.fps + 1e-6)
      fail("scenes/film-data.js is stale: it has " + MV.id + " at " + s.duration + " s, the storyboard says " + MV.duration +
        " s; re-run scripts/film.py --project <project> after tts.py");
    return s;
  }
  function options(base, o) {
    var r = {}, k;
    for (k in base) if (Object.prototype.hasOwnProperty.call(base, k)) r[k] = base[k];
    o = o || {};
    for (k in o) {
      if (!Object.prototype.hasOwnProperty.call(o, k)) continue;
      if (!PER_SCENE[k]) fail("unknown option '" + k + "' (known: " + Object.keys(PER_SCENE).join(", ") + ")");
      if ((k === "kicker" || k === "progress") && o[k] && !base[k]) fail(k + " is off in film.json; switch it on there (then re-run film.py)");
      if (k === "plate" && o[k] && typeof o[k] === "object") {
        if (!base.plate) fail("plate is off in film.json; switch it on there (then re-run film.py)");
        var p = {}, j;
        for (j in base.plate) p[j] = base.plate[j];
        for (j in o[k]) { if (j !== "class" && j !== "drift") fail("plate option '" + j + "' (per scene: class, drift; images are set in film.json)"); p[j] = o[k][j]; }
        r.plate = p;
      } else if (k === "plate" && o[k] === true) {
        if (!base.plate) fail("plate is off in film.json; switch it on there (then re-run film.py)");
      } else r[k] = o[k];
    }
    if (r.mask && !MASKS[r.mask]) fail("mask '" + r.mask + "' (left | right | center | warm)");
    if (r.push && r.push !== true && !(+r.push >= PUSH_MIN && +r.push <= PUSH_MAX))
      fail("push " + JSON.stringify(r.push) + " must be false or the camera scale at the scene end, at most " + PUSH_MAX +
        " (a larger push can crop text at the frame edge)");
    return r;
  }

  function setup(tl, o) {
    if (!window.MV) fail("load /skill/runtime/scene-runtime.js before the film layer");
    if (!tl || typeof tl.fromTo !== "function") fail("FL.setup(tl, opts): pass the scene's paused timeline");
    if (done) fail("FL.setup was called twice; once per scene");
    var F = film(), s = sceneEntry(F), L = F.layer, C = L.classes || {}, opt = options(L.options || {}, o);
    var stage = document.getElementById("stage"), cam = document.getElementById("camera");
    if (!stage || !cam) fail("the page needs #stage with #camera inside (see templates/scene.html)");
    done = true;
    var T = MV.duration, W = MV.width, H = {};
    var tk = L.tokens || {};
    Object.keys(tk).forEach(function (k) { stage.style.setProperty("--fl-" + k, "var(" + tk[k] + ")"); });
    applyType((L.options || {}).type);

    if (opt.plate) {
      H.plate = el("div", "fl-plate " + (C.plate || "") + " " + (opt.plate["class"] || ""), stage, cam);
      if (s.plate_image) { var img = document.createElement("img"); img.alt = ""; img.src = s.plate_image.src; H.plate.appendChild(img); }
      var d = +opt.plate.drift || 0;
      if (d > 0) {   // slow Ken Burns, alternating direction scene by scene
        var sg = s.parity ? 1 : -1;
        tl.fromTo(H.plate, { scale: 1 + d, x: sg * 0.01 * W }, { scale: 1, x: -sg * 0.01 * W, duration: T, ease: "none" }, 0);
      }
    }
    if (opt.mask) H.mask = el("div", "fl-mask fl-mask-" + opt.mask + " " + (C.mask || "").replace(/\{mask\}/g, opt.mask), stage, cam);
    if (opt.vignette) H.vignette = el("div", "fl-vignette " + (C.vignette || "") + " " + (typeof opt.vignette === "string" ? opt.vignette : ""), stage, cam);

    if (opt.kicker && s.kicker) {
      H.kicker = el("div", "fl-kicker " + (C.kicker || ""), stage);
      [["no", s.kicker.no], ["ch", s.kicker.name], ["sec", s.kicker.section]].forEach(function (p) {
        if (!p[1]) return;
        var sp = document.createElement("span"); sp.className = p[0]; sp.textContent = p[1]; H.kicker.appendChild(sp);
      });
    }
    if (opt.progress && s.progress) {
      H.progress = el("div", "fl-progress " + (C.progress || ""), stage);
      var fill = el("div", "fl-progress-fill " + (C.progress_fill || ""), H.progress);
      (s.progress.marks || []).forEach(function (m) {
        el("div", "fl-progress-mark " + (C.progress_mark || ""), H.progress).style.left = (100 * m) + "%";
      });
      tl.fromTo(fill, { scaleX: s.progress.from }, { scaleX: s.progress.to, duration: T, ease: "none" }, 0);
      H.progressFill = fill;
    }
    var pushEnd = opt.push === true ? Math.min(PUSH_MAX, Math.exp(PUSH_RATE * T)) : +opt.push;
    if (opt.push && pushEnd !== 1) {   // log space: the same perceived speed from start to end
      var z = { v: 0 }, zEnd = Math.log(pushEnd);
      gsap.set(cam, { scale: 1, transformOrigin: opt.origin || "50% 45%" });
      tl.fromTo(z, { v: 0 }, { v: zEnd, duration: T, ease: "none",
        onUpdate: function () { gsap.set(cam, { scale: Math.exp(z.v) }); } }, 0);
    }
    H.camera = cam;
    return H;
  }

  window.FL = {
    setup: setup,
    // this scene's entry in the film data (title, chapter, section, next, kicker, progress); read-only
    get scene() { return sceneEntry(film()); },
    // a cue (a storyboard cue id, or a keyword in a scene without cues: whatever MV.cue takes) clamped so a move of
    // `move` seconds still settles by MV.end(); with `text` (the key text the move reveals) also so that text stays
    // readable for its hold before the scene ends (project-contract.md, key text hold: CJK / 4.5 + other / 15 +
    // 1.5 s), the rule check.py fails a scene on
    at: function (keyword, move, text) {
      var m = move == null ? 0.6 : +move, latest = MV.end() - m;
      if (text != null) latest = Math.min(latest, MV.duration - hold(String(text)) - m);
      return Math.max(0, Math.min(MV.cue(keyword), latest));
    }
  };
})();
