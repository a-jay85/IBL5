// Static before/after drag-slider page for the SHA-keyed VR gallery:
// <key>/visual-review/compare.html?shot=changed/<title>.<index> | manual-rows/<label>.
// Pure, no I/O. bin/vr-build-gallery writes buildCompareHtml() beside index.html;
// vr-pr-body.ts and vr-manual-rows.ts link each pair here through compareShotUrl.
//
// ?shot= is attacker-controllable on the a-jay85.github.io origin that every
// gallery shares. SHOT_PATTERN is the single allowlist: a same-dir changed/ or
// manual-rows/ stem made of [A-Za-z0-9_-] runs joined by single dots, so no
// '..', '/', ':', '%', or space can pass. The page script sets only img.src,
// a.href and textContent, all from the validated string.
//
// Both images share one grid cell, so the stage is as tall as the taller one and
// never overlaps the range input. Each image is clipped to its own side of the
// divider, so a height difference shows the stage background, never the other image.
//
// compare.html?demo=1 loads a built-in pair (red BEFORE, green AFTER) from inline
// data URIs, so a reviewer can see the divider work when a PR's real pair is
// identical. It fetches nothing and reads no other parameter.

export const COMPARE_PAGE_FILE = 'compare.html';
export const SLIDER_LINK_TEXT = 'Open the before/after drag slider';
export const SHOT_MAX_LEN = 200;
export const SHOT_PATTERN = /^(changed|manual-rows)\/[A-Za-z0-9][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*$/;

export const DEMO_HREF = `${COMPARE_PAGE_FILE}?demo=1`;
export const DEMO_LINK_TEXT = 'Try the before/after drag slider on a demo pair';
export const DEMO_TITLE = 'Slider demo (built-in pair, not a screenshot)';

// A 1200x600 tile of one word repeated in a 4x3 grid, so any slice of it shows
// the word. Returned as a data URI; encodeURIComponent leaves no '<' in it.
function demoImage(word: string, background: string, ink: string): string {
  const words: string[] = [];
  for (let row = 0; row < 3; row += 1) {
    for (let col = 0; col < 4; col += 1) {
      words.push(`<text x="${150 + col * 300}" y="${110 + row * 190}">${word}</text>`);
    }
  }
  const svg =
    '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="600" viewBox="0 0 1200 600">' +
    `<rect width="1200" height="600" fill="${background}"/>` +
    `<g fill="${ink}" font-family="Arial,Helvetica,sans-serif" font-size="64" font-weight="700" text-anchor="middle" dominant-baseline="middle">${words.join('')}</g>` +
    '</svg>';
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}

export const DEMO_BEFORE_SRC = demoImage('BEFORE', '#ffebe9', '#cf222e');
export const DEMO_AFTER_SRC = demoImage('AFTER', '#dafbe1', '#1a7f37');

export function isCompareShot(shot: string): boolean {
  return shot.length <= SHOT_MAX_LEN && SHOT_PATTERN.test(shot);
}

export function compareShotUrl(pagesUrl: string, shot: string): string | null {
  if (!isCompareShot(shot)) return null;
  const base = pagesUrl.endsWith('/') ? pagesUrl : pagesUrl + '/';
  return `${base}${COMPARE_PAGE_FILE}?shot=${encodeURIComponent(shot)}`;
}

// changed/<stem>.before.png + changed/<stem>.after.png -> 'changed/<stem>'; anything else -> null.
export function changedSpotShot(spot: { beforeFile: string; afterFile: string }): string | null {
  const m = /^changed\/(.+)\.before\.png$/.exec(spot.beforeFile);
  if (m === null) return null;
  const stem = m[1];
  if (spot.afterFile !== `changed/${stem}.after.png`) return null;
  return `changed/${stem}`;
}

// One markdown link line plus its blank separator; nothing when there is no compare URL.
export function sliderLine(compare: string | null): string[] {
  return compare === null ? [] : [`[${SLIDER_LINK_TEXT}](${compare})`, ''];
}

export const COMPARE_SCRIPT = `(function () {
  'use strict';
  var SHOT_RE = new RegExp(${JSON.stringify(SHOT_PATTERN.source)});
  var SHOT_MAX = ${SHOT_MAX_LEN};
  function vrParseShot(search) {
    var shot = new URLSearchParams(search).get('shot');
    if (shot === null || shot.length > SHOT_MAX || !SHOT_RE.test(shot)) return null;
    var kind = shot.slice(0, shot.indexOf('/'));
    return { shot: shot, before: shot + '.before.png', after: kind === 'changed' ? shot + '.after.png' : shot + '.png' };
  }
  globalThis.vrParseShot = vrParseShot;
  if (typeof document === 'undefined') return;
  var status = document.getElementById('vr-status');
  var view = document.getElementById('vr-view');
  var stage = document.getElementById('vr-stage');
  var before = document.getElementById('vr-before');
  var after = document.getElementById('vr-after');
  var line = document.getElementById('vr-line');
  var pos = document.getElementById('vr-pos');
  function say(msg) { status.textContent = msg; }
  var demo = new URLSearchParams(location.search).get('demo') === '1';
  var parsed = demo
    ? { shot: ${JSON.stringify(DEMO_TITLE)}, before: ${JSON.stringify(DEMO_BEFORE_SRC)}, after: ${JSON.stringify(DEMO_AFTER_SRC)} }
    : vrParseShot(location.search);
  if (parsed === null) { say('No valid shot in this link. Open this page from a pull request link.'); return; }
  document.getElementById('vr-title').textContent = parsed.shot;
  if (demo) {
    document.getElementById('vr-links').hidden = true;
    say('Demo pair: before is red, after is green. Drag the divider to swap them.');
  } else {
    document.getElementById('vr-before-link').href = parsed.before;
    document.getElementById('vr-after-link').href = parsed.after;
  }
  var missing = false;
  var loaded = 0;
  function onMissing() { missing = true; say('Image missing. The gallery may have been pruned.'); }
  function onLoad() {
    loaded += 1;
    if (loaded === 2 && !missing && (before.naturalWidth !== after.naturalWidth || before.naturalHeight !== after.naturalHeight)) {
      say('Before and after differ in size. The after image is scaled to the before width.');
    }
  }
  before.addEventListener('error', onMissing);
  after.addEventListener('error', onMissing);
  before.addEventListener('load', onLoad);
  after.addEventListener('load', onLoad);
  function setPos(v) {
    pos.value = String(v);
    before.style.clipPath = 'inset(0 ' + (100 - pos.value) + '% 0 0)';
    after.style.clipPath = 'inset(0 0 0 ' + pos.value + '%)';
    line.style.left = pos.value + '%';
  }
  pos.addEventListener('input', function () { setPos(pos.value); });
  // A mouse or pen moves the divider on press. A touch waits: the browser may
  // still claim it as a vertical scroll (pointercancel), so the divider moves only
  // once the finger travels sideways past TOUCH_SLOP, or on a tap that ends in place.
  var TOUCH_SLOP = 8;
  var dragging = false;
  var touch = null;
  function fromPointer(e) {
    var r = stage.getBoundingClientRect();
    setPos(Math.round((e.clientX - r.left) / r.width * 100));
  }
  function startDrag(e) { dragging = true; stage.setPointerCapture(e.pointerId); fromPointer(e); }
  stage.addEventListener('pointerdown', function (e) {
    if (e.pointerType === 'touch') { touch = { id: e.pointerId, x: e.clientX, y: e.clientY }; return; }
    startDrag(e);
  });
  stage.addEventListener('pointermove', function (e) {
    if (dragging) { fromPointer(e); return; }
    if (touch === null || e.pointerId !== touch.id) return;
    var dx = Math.abs(e.clientX - touch.x);
    var dy = Math.abs(e.clientY - touch.y);
    if (dx > TOUCH_SLOP && dx > dy) { touch = null; startDrag(e); }
  });
  stage.addEventListener('pointerup', function (e) {
    if (touch !== null && e.pointerId === touch.id) fromPointer(e);
    touch = null;
    dragging = false;
  });
  stage.addEventListener('pointercancel', function () { touch = null; dragging = false; });
  view.hidden = false;
  before.src = parsed.before;
  after.src = parsed.after;
  setPos(50);
})();`;

export function buildCompareHtml(): string {
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>VR before/after slider</title>
<style>
[hidden]{display:none!important}
body{font:14px/1.4 system-ui,sans-serif;margin:12px;color:#1f2328;background:#fff}
h1{font-size:16px;margin:0 0 8px;word-break:break-all}
#vr-stage{position:relative;display:inline-grid;grid-template-columns:minmax(0,auto);align-items:start;max-width:100%;background:#eaeef2;touch-action:pan-y;user-select:none;cursor:ew-resize}
#vr-before,#vr-after{grid-area:1/1;display:block;height:auto}
#vr-before{max-width:100%}
#vr-after{width:0;min-width:100%}
#vr-line{position:absolute;top:0;bottom:0;width:2px;margin-left:-1px;background:#fff;box-shadow:0 0 0 1px #000;pointer-events:none}
.vr-tag{position:absolute;top:4px;padding:2px 6px;font-size:12px;color:#fff;pointer-events:none}
#vr-tag-before{left:4px;background:#cf222e}
#vr-tag-after{right:4px;background:#1a7f37}
#vr-pos{display:block;width:100%;margin:10px 0}
</style></head>
<body>
<h1 id="vr-title">Before/after slider</h1>
<p id="vr-status" role="status"></p>
<div id="vr-view" hidden>
<div id="vr-stage"><img id="vr-before" alt="Before" draggable="false"><img id="vr-after" alt="After" draggable="false"><div id="vr-line"></div><span class="vr-tag" id="vr-tag-before">Before</span><span class="vr-tag" id="vr-tag-after">After</span></div>
<input id="vr-pos" type="range" min="0" max="100" value="50" aria-label="Divider position">
<p id="vr-links"><a id="vr-before-link">Before image</a> · <a id="vr-after-link">After image</a></p>
</div>
<script>${COMPARE_SCRIPT}</script>
</body></html>
`;
}
