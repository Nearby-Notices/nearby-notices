// Shows how far a search has got while the next page is still being built. The server reports each step to
// /progress (finding the place, the Gazette's categories, notices fetched, locations checked); this polls it
// and fills the bar. Without an answer yet it creeps slowly, so the page never looks stuck.
(function () {
  // On the always-on copy of the front page, NN_APP names the server the search runs on; on the server's own pages it is ''.
  var APP = window.NN_APP || '';
  var forms = document.querySelectorAll('form[action$="/search"]');
  if (!forms.length) { return; }
  var timer = null;

  function build(form) {
    var box = document.createElement('div');
    box.className = 'progress progress-search';
    box.setAttribute('role', 'status');
    box.innerHTML =
      '<p class="progress-label" aria-live="polite">Starting the search</p>' +
      '<div class="progress-track" role="progressbar" aria-label="Search progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0">' +
      '<span class="progress-fill"></span></div>' +
      '<p class="progress-note">A place searched for the first time takes a little longer: each notice is fetched from The Gazette and its location checked.</p>';
    (form.closest('.results-head, .results-tools') || form).insertAdjacentElement('afterend', box);   // under the whole line of choices
    box.scrollIntoView({block: 'nearest', behavior: 'smooth'});   // on a phone the bar would otherwise sit below the fold
    return box;
  }

  function start(form) {
    var place = (form.elements.place && form.elements.place.value || '').trim();
    if (!place) { return; }
    var old = document.querySelector('.progress:not(.progress-reading)');
    if (old) { old.remove(); }
    var box = build(form), label = box.querySelector('.progress-label'),
        track = box.querySelector('.progress-track'), fill = box.querySelector('.progress-fill');
    var shown = 0, began = Date.now(), button = form.querySelector('button[type="submit"]');
    if (button) { button.disabled = true; button.textContent = 'Searching'; }
    function show(pct, text) {
      shown = Math.max(shown, Math.min(pct, 100));
      fill.style.width = shown + '%';
      track.setAttribute('aria-valuenow', String(Math.round(shown)));
      if (text) { label.textContent = text; }
    }
    var seen = false;
    // Until the server's first answer, the bar moves on its own along a slowing curve with the search's ordinary steps,
    // so a slow first answer (a quiet server taking a moment to answer) reads as the search under way. It stops as soon
    // as real progress arrives, and never goes past about half way on its own.
    var STEPS = [[0, 'Starting the search'], [2500, 'Finding the place'], [7000, 'Looking for notices published nearby'],
                 [15000, 'Reading the notices']];
    var creep = setInterval(function () {
      if (seen) { clearInterval(creep); return; }
      var t = Date.now() - began, words = STEPS[0][1];
      STEPS.forEach(function (s) { if (t >= s[0]) { words = s[1]; } });
      show(55 * (1 - Math.exp(-t / 12000)), words);
    }, 250);
    function poll() {
      // Stop on our own after three minutes, and as soon as the server has finished (the next page is on its way),
      // so a search that never moves on can never leave this asking the server forever.
      if (Date.now() - began > 180000) { label.textContent = 'This is taking longer than usual. Try again in a moment.'; return; }
      fetch(APP + '/progress?place=' + encodeURIComponent(place), {cache: 'no-store'})
        .then(function (r) { return r.json(); })
        .then(function (s) {
          if (s.stage) { seen = true; show(s.percent, s.label); }
          else if (seen) { show(100, 'Preparing your results'); return 'finished'; }
          // no answer about this search yet: the creep above keeps the bar moving
        })
        .catch(function () {})
        .then(function (state) { if (state !== 'finished') { timer = setTimeout(poll, 600); } });
    }
    show(2, 'Starting the search');
    timer = setTimeout(poll, 300);
  }

  forms.forEach(function (form) { form.addEventListener('submit', function () { start(form); }); });

  // Coming back with the browser's Back button can restore this page as it was left: clear the old bar.
  window.addEventListener('pageshow', function (e) {
    if (!e.persisted) { return; }
    clearTimeout(timer);
    document.querySelectorAll('.progress:not(.progress-reading)').forEach(function (b) { b.remove(); });
    document.querySelectorAll('form[action$="/search"] button[type="submit"]').forEach(function (b) { b.disabled = false; b.textContent = 'Search'; });
  });
  window.addEventListener('pagehide', function () { clearTimeout(timer); });

  // A front page opened from the browser's own copy (or from a page host that is always on) nudges the server, so a
  // server that has gone quiet is already waking while the person types a postcode.
  fetch(APP + '/health', {cache: 'no-store'}).catch(function () {});
})();
