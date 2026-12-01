/* Contrast audit for Nearby Notices (01/12/2026, after the owner said: "you love to do this colour on colour like white on white").
   Run in the page (browser console, or the test browser's evaluate). Measures what a person sees, from computed styles:
   1. SURFACES: every element with its own background, against the colour behind it. Two surfaces that touch must differ
      by at least 1.4:1, unless a border of at least 3:1 marks the edge. Below that it is "colour on colour".
   2. EDGES: borders of controls (inputs, selects, buttons, chips) need 3:1 against the surface they sit on (WCAG 1.4.11).
   3. TEXT: 4.5:1 against its background (3:1 for 24px+, or 19px+ bold) (WCAG 1.4.3).
   Returns {fails: [...], counts}. Not loaded by any page; kept with the code so the check can be re-run after any change. */
(function () {
  function parse(c) {
    const m = c && c.match(/rgba?\(([^)]+)\)/);
    if (!m) { return null; }
    const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1};
  }
  function over(top, under) {
    const a = top.a;
    return {r: top.r * a + under.r * (1 - a), g: top.g * a + under.g * (1 - a), b: top.b * a + under.b * (1 - a), a: 1};
  }
  function lum(c) {
    const f = function (v) { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  }
  function ratio(a, b) { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }
  function hex(c) { return '#' + [c.r, c.g, c.b].map(function (v) { return Math.round(v).toString(16).padStart(2, '0'); }).join(''); }
  function name(el) {
    let s = el.tagName.toLowerCase();
    if (el.id) { s += '#' + el.id; }
    if (el.classList.length) { s += '.' + [].slice.call(el.classList, 0, 3).join('.'); }
    return s;
  }
  function visible(el) {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return r.width > 2 && r.height > 2 && cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity > 0.05;
  }
  // the colour behind an element: walk up, compositing translucent backgrounds; map tiles and images count as "unknown"
  function behind(el) {
    const stack = [];
    for (let p = el.parentElement; p; p = p.parentElement) {
      if (p.classList.contains('leaflet-container')) { return {c: {r: 210, g: 214, b: 210, a: 1}, map: true}; }
      const bg = parse(getComputedStyle(p).backgroundColor);
      if (bg && bg.a > 0) { stack.push(bg); if (bg.a >= 0.99) { break; } }
    }
    let c = {r: 255, g: 255, b: 255, a: 1};
    for (let i = stack.length - 1; i >= 0; i--) { c = over(stack[i], c); }
    return {c: c};
  }
  const fails = [], counts = {surfaces: 0, edges: 0, text: 0};
  const controls = 'input, select, button, .chip, .act, textarea';
  document.querySelectorAll('body *').forEach(function (el) {
    if (!visible(el) || el.closest('.leaflet-tile-pane, svg, .leaflet-control-attribution')) { return; }
    const cs = getComputedStyle(el), bg = parse(cs.backgroundColor), under = behind(el);
    // the strongest of the four edges (a bar ruled off only along its bottom still has an edge)
    let border = null, bw = 0, best = 0;
    ['Top', 'Right', 'Bottom', 'Left'].forEach(function (side) {
      const c = parse(cs['border' + side + 'Color']), w = parseFloat(cs['border' + side + 'Width']);
      if (c && w > 0 && c.a > 0) { const r = ratio(over(c, under.c), under.c); if (r > best) { best = r; border = c; bw = w; } }
    });
    // 1. surfaces
    if (bg && bg.a > 0.05 && cs.backgroundImage === 'none') {
      counts.surfaces++;
      const me = over(bg, under.c), r = ratio(me, under.c);
      const edge = bw > 0 && border ? ratio(over(border, under.c), under.c) : 0;
      if (r > 1.0001 && r < 1.4 && edge < 3) {
        fails.push({check: 'surface on surface', el: name(el), self: hex(me), behind: under.map ? 'map' : hex(under.c), ratio: +r.toFixed(2), edge: +edge.toFixed(2)});
      }
    }
    // 2. edges of controls
    if (el.matches(controls) && bw > 0 && border && border.a > 0) {
      counts.edges++;
      const surface = bg && bg.a > 0.05 ? over(bg, under.c) : under.c;
      const r = Math.max(ratio(over(border, under.c), under.c), ratio(surface, under.c));
      if (r < 3) { fails.push({check: 'control edge', el: name(el), edge: hex(over(border, under.c)), behind: hex(under.c), ratio: +r.toFixed(2)}); }
    }
    // 3. text: elements with their own text
    const own = [].some.call(el.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim().length > 1; });
    if (own) {
      counts.text++;
      const ink = parse(cs.color), surf = bg && bg.a > 0.05 ? over(bg, under.c) : under.c;
      if (!ink || under.map) { return; }
      const size = parseFloat(cs.fontSize), bold = +cs.fontWeight >= 700, large = size >= 24 || (size >= 18.66 && bold);
      const r = ratio(over(ink, surf), surf), need = large ? 3 : 4.5;
      if (r < need) { fails.push({check: 'text', el: name(el), text: el.textContent.trim().slice(0, 40), ink: hex(over(ink, surf)), on: hex(surf), ratio: +r.toFixed(2), need: need}); }
    }
  });
  return {fails: fails, counts: counts};
})();
