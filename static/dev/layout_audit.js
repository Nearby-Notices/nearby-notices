/* Layout audit for Nearby Notices (02/12/2026, after the owner's screenshot from a very wide monitor showed the results
   page's town picture pinned to the far right of the window, away from the content).
   Run it in the page at several window widths (390, 1440, 1920, 2560, 3840), as contrast_audit.js is run:
     fetch('/static/dev/layout_audit.js').then(r => r.text()).then(t => (0, eval)(t))
   Checks:
   1. NO SIDEWAYS SCROLL: nothing is wider than the window.
   2. ART STAYS WITH THE CONTENT: the decorative pictures (.page-art, .header-art, .page-banner-art, .brand-stage) lie
      inside the content column (within 2 px), and NO element wider than the column carries a picture (url background).
   3. IMAGES ARE NOT CUT OR STRETCHED: every visible <img> keeps its own shape (within 2%) and sits inside the window.
   Returns {fails: [...], width}. Not loaded by any page. */
(function () {
  const fails = [], W = document.documentElement.clientWidth;
  const box = (el) => el && el.getBoundingClientRect();
  if (document.documentElement.scrollWidth > W + 1) {
    fails.push({check: 'sideways scroll', width: document.documentElement.scrollWidth, window: W});
  }
  // the content column: the first .wrap inside the page's main area or banner
  const column = box(document.querySelector('.search-bar .wrap, main .wrap, .brand-band .wrap, .wrap'));
  // 2b. ANY picture set on a strip wider than the content column is pinned to the window and drifts on a wide screen
  //     (02/12/2026: About's header scene and banner town did this, and a list of known pictures missed them).
  const head = box(document.querySelector('header.site .wrap'));
  if (head) {
    document.querySelectorAll('body *').forEach(function (el) {
      const cs = getComputedStyle(el);
      if (!/url\(/.test(cs.backgroundImage) || cs.display === 'none' || el.closest('.leaflet-container')) { return; }
      // a window-filling backdrop is allowed: fixed to the window, centred and scaled to cover it, so it cannot drift
      if (cs.position === 'fixed' && cs.backgroundSize === 'cover' && cs.backgroundPosition === '50% 50%') { return; }
      const r = box(el);
      if (r.width < 4 || r.height < 4) { return; }
      if (r.left < head.left - 24 || r.right > head.right + 24) {
        fails.push({check: 'picture on a full-width strip', el: el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.split(' ').join('.') : ''),
                    box: [Math.round(r.left), Math.round(r.right)], column: [Math.round(head.left), Math.round(head.right)]});
      }
    });
  }
  [['.page-art', 'results picture'], ['.brand-stage', 'landing picture'], ['.header-art', 'header picture'], ['.page-banner-art', 'banner picture']].forEach(function (pair) {
    const el = document.querySelector(pair[0]);
    if (!el || getComputedStyle(el).display === 'none' || !column) { return; }
    const ecs = getComputedStyle(el);
    if (ecs.position === 'fixed' && ecs.backgroundSize === 'cover' && ecs.backgroundPosition === '50% 50%') { return; }   // a centred window backdrop
    const r = box(el);
    const left = Math.max(0, column.left), right = Math.min(W, column.right);
    // the landing picture may use the whole window on narrow screens, but never more than the window
    const okLeft = r.left >= left - 2 || (pair[0] === '.brand-stage' && r.left >= -2);
    const okRight = r.right <= right + 2 || (pair[0] === '.brand-stage' && r.right <= W + 2);
    if (!okLeft || !okRight) {
      fails.push({check: 'art outside the content', what: pair[1], art: [Math.round(r.left), Math.round(r.right)],
                  column: [Math.round(left), Math.round(right)]});
    }
  });
  document.querySelectorAll('img').forEach(function (img) {
    const r = box(img);
    if (!img.complete || !img.naturalWidth || r.width < 4 || r.height < 4 || getComputedStyle(img).visibility === 'hidden') { return; }
    if (img.closest('.leaflet-container')) { return; }   // map tiles and markers are placed by the map itself
    const fit = getComputedStyle(img).objectFit;
    const shown = r.width / r.height, own = img.naturalWidth / img.naturalHeight;
    if ((fit === 'fill' || !fit) && Math.abs(shown / own - 1) > 0.02) {
      fails.push({check: 'image stretched', src: img.currentSrc.split('/').pop(), shown: +shown.toFixed(3), own: +own.toFixed(3)});
    }
    if (r.left < -2 || r.right > W + 2) {
      fails.push({check: 'image outside the window', src: img.currentSrc.split('/').pop(), box: [Math.round(r.left), Math.round(r.right)], window: W});
    }
  });
  return {fails: fails, width: W};
})();
