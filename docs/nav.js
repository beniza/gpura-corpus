/* Site header and footer, theme and Malayalam script switches. Every page loads it in <head>, without defer:
     <link rel="stylesheet" href=".../site.css"><script src=".../nav.js"></script>
   so the reader's choices are restored before the page paints, then the header and footer are added once the
   body exists.
   - Theme: light by default; dark only when the reader turns it on (kept in localStorage 'gpura-theme'). The
     system's colour-scheme preference is never read.
   - Script: old (traditional orthography; the default) or new (reformed), for all Malayalam on the site (kept in
     'gpura-lipi'). Same Unicode text either way: only the fonts change (site.css), so search and copy are unaffected.
   Pages can listen for the 'gpura-lipi' and 'gpura-theme' events on document. */
(function () {
  'use strict';
  var me = document.currentScript || document.querySelector('script[src$="nav.js"]');
  var root = new URL('.', me.src);
  var u = function (p) { return new URL(p, root).href; };
  var de = document.documentElement;
  var store = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  };

  // ---- restore before paint ----
  var theme = store.get('gpura-theme') === 'dark' ? 'dark' : 'light';
  var lipi = store.get('gpura-lipi') === 'new' ? 'new' : 'old';
  if (theme === 'dark') de.setAttribute('data-theme', 'dark'); else de.removeAttribute('data-theme');
  de.setAttribute('data-lipi', lipi);
  if (!document.querySelector('link[rel~=icon]')) {          // pages without their own <link rel="icon">
    var ic = document.createElement('link'); ic.rel = 'icon'; ic.type = 'image/svg+xml'; ic.href = u('favicon.svg');
    document.head.appendChild(ic);
  }

  // Gpura's IIIF image server refuses to upscale: /full/1200,/ is HTTP 400 on a scan narrower than 1200 px. Pages
  // ask for min(wanted width, scan width) when they know the width (GpuraSite.scan); any IIIF image that still
  // fails is retried once at the scan's own size (/full/max/) before the page's own error handler sees it.
  var IIIF_SIZED = /^(https:\/\/iiif\.gpura\.org\/.+\/full\/)\d+,(\/\d+\/default\.jpg)$/;
  document.addEventListener('error', function (e) {
    var el = e.target, attr = el && el.tagName && el.tagName.toLowerCase() === 'image' ? 'href' : 'src';
    var src = el && el.getAttribute && el.getAttribute(attr), m = src && IIIF_SIZED.exec(src);
    if (!m || el.getAttribute('data-iiif-retry') === src) return;
    var max = m[1] + 'max' + m[2];
    el.setAttribute('data-iiif-retry', max);
    e.stopImmediatePropagation();
    el.setAttribute(attr, max);
  }, true);

  var Site = window.GpuraSite = {
    root: root.href,
    // the one wording for how far a book's text has been checked (badges on every page)
    STATUS: { automatic: 'Automatic: not reviewed by a person',
              reviewed: 'Checked line by line by an AI model (Claude); not verified by a person' },
    // the one wording for where a line's text comes from
    SOURCES: { gpura: 'Gpura’s text (machine-made)', sarvam: 'Sarvam’s text (machine-made, Sarvam Vision)', ai: 'AI reading of the line image',
               tesseract: 'Tesseract only (uncertain)', reviewed: 'checked line by line by an AI model' },
    // the one page label: "Scan page 17 · printed p. 1"
    pageLabel: function (n, printed) { return 'Scan page ' + n + (printed ? ' · printed p. ' + printed : ''); },
    theme: function () { return theme; },
    lipi: function () { return lipi; },
    setTheme: function (t) {
      theme = t === 'dark' ? 'dark' : 'light';
      if (theme === 'dark') de.setAttribute('data-theme', 'dark'); else de.removeAttribute('data-theme');
      store.set('gpura-theme', theme);
      sync();
      document.dispatchEvent(new CustomEvent('gpura-theme', { detail: theme }));
    },
    setLipi: function (l) {
      lipi = l === 'new' ? 'new' : 'old';
      de.setAttribute('data-lipi', lipi);
      store.set('gpura-lipi', lipi);
      sync();
      document.dispatchEvent(new CustomEvent('gpura-lipi', { detail: lipi }));
    },
    // A scan on Gpura's IIIF server: `want` px wide (1200 by default), or the scan's own width when narrower.
    scan: function (imageBase, canvas, width, want) {
      want = want || 1200;
      var w = width ? Math.min(want, Math.round(width)) : want;
      return imageBase + String(canvas).padStart(4, '0') + '.jpg/full/' + w + ',/0/default.jpg';
    },
    // Segmented "Old script | New script" switch for toolbars; kept in step with the header by data-lipi-btn.
    lipiSeg: function () {
      return '<span class="seg lipi-seg" role="group" aria-label="Malayalam script">' +
        '<button type="button" data-lipi-btn="old" aria-pressed="' + (lipi === 'old') + '" title="പഴയ ലിപി: traditional orthography, for all Malayalam on the site">Old script</button>' +
        '<button type="button" data-lipi-btn="new" aria-pressed="' + (lipi === 'new') + '" title="പുതിയ ലിപി: reformed orthography, for all Malayalam on the site">New script</button></span>';
    }
  };
  function sync() {
    document.querySelectorAll('[data-lipi-btn]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-lipi-btn') === lipi)); });
    document.querySelectorAll('[data-theme-switch]').forEach(function (b) { b.setAttribute('aria-pressed', String(theme === 'dark')); });
  }
  // one delegated handler, so switches added later by a page need no wiring
  document.addEventListener('click', function (e) {
    var lb = e.target.closest && e.target.closest('[data-lipi-btn]');
    if (lb) { Site.setLipi(lb.getAttribute('data-lipi-btn')); return; }
    if (e.target.closest && e.target.closest('[data-theme-switch]')) Site.setTheme(theme === 'dark' ? 'light' : 'dark');
  });

  // ---- header and footer ----
  var esc = function (s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };
  var here = location.href.split('#')[0].split('?')[0].replace(/index\.html$/, '');
  var FEEDBACK = 'https://github.com/beniza/gpura-corpus/issues/new?template=corpus-feedback.md';
  var ICON = {
    search: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m20 20-4.8-4.8"/></svg>',
    menu: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>',
    theme: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" style="width:18px;height:18px"><circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 0 0 16z" fill="currentColor"/></svg>'
  };
  function cur(href, also) {
    var h = u(href).replace(/index\.html$/, '');
    return h === here || (also && also.test(here)) ? ' aria-current="page"' : '';
  }
  var ABOUT = [['proposal/', 'Proposal', 'A draft proposal prepared for Gpura, for public review: what a corpus would let people do'],
               ['how-it-works/', 'How it’s made', 'The pipeline, its standards and tools, and why we chose them'],
               ['experiments/', 'What we tried', 'Every experiment so far, with its numbers, including what failed'],
               ['sarvam-requirements/', 'Sarvam OCR requirements', 'Draft for Gpura: where Sarvam’s Malayalam output departs from the printed page, with evidence'],
               ['paper/', 'Paper', 'The first technical write-up, as of 3 November 2026'],
               ['walkthrough/', 'Walkthrough', 'Three pages of one book, from scan to corpus'],
               ['https://github.com/beniza/gpura-corpus', 'Code', 'The pipeline on GitHub (code MIT)']];

  function header() {
    var aboutCur = ABOUT.some(function (x) { return !/^https?:/.test(x[0]) && cur(x[0]); });
    var q = /\/search\/$/.test(here) ? (new URLSearchParams(location.search).get('q') || '') : '';
    return '<a class="skip-link" href="#main">Skip to content</a>' +
      '<header class="site-header"><div class="header-inner">' +
      '<a class="brand" href="' + u('') + '" aria-label="Gpura Corpus, home"><span class="word">Gpura <span>Corpus</span></span>' +
      '<small>Independent project · not gpura.org</small></a>' +
      '<button type="button" class="icon-btn menu-toggle" aria-label="Menu" aria-expanded="false" aria-controls="site-panel">' + ICON.menu + '</button>' +
      '<div class="header-panel" id="site-panel">' +
      '<nav aria-label="Site"><ul>' +
      '<li><a href="' + u('library/') + '"' + cur('library/', /\/(library|book|read)\//) + '>Library</a></li>' +
      '<li><a href="' + u('showcase/') + '"' + cur('showcase/') + '>Showcase</a></li>' +
      '<li><a href="' + u('results/') + '"' + cur('results/') + '>Results</a></li>' +
      '<li><a href="' + u('specimen/american-aikyanadu-1971/') + '" title="Each page’s PAGE-XML, ALTO and TEI beside the scan"' + cur('specimen/american-aikyanadu-1971/', /\/specimen\//) + '>Page inspector</a></li>' +
      '<li><details' + (aboutCur ? ' class="current"' : '') + '><summary>About</summary><div class="menu">' +
      ABOUT.map(function (x) {
        return '<a href="' + (/^https?:/.test(x[0]) ? x[0] : u(x[0])) + '"' + (/^https?:/.test(x[0]) ? '' : cur(x[0])) + '><span>' + x[1] + '</span><small>' + esc(x[2]) + '</small></a>';
      }).join('') + '</div></details></li>' +
      '<li><a href="' + FEEDBACK + '">Feedback</a></li>' +
      '</ul></nav>' +
      '<search><form class="group" role="search" action="' + u('search/') + '" method="get">' +
      '<label class="visually-hidden" for="site-q">Search the text and titles of the books</label>' +
      '<input id="site-q" type="search" name="q" placeholder="Search the books" autocomplete="off" value="' + esc(q) + '">' +
      '<button type="submit" class="btn" aria-label="Search">' + ICON.search + '</button></form></search>' +
      '<div class="header-tools">' +
      '<button type="button" data-theme-switch aria-pressed="' + (theme === 'dark') + '" title="Dark mode (on or off)">' + ICON.theme + '<span class="tool-text">Dark mode</span></button>' +
      '<span class="sep" aria-hidden="true"></span>' +
      '<span role="group" aria-label="Malayalam script" class="lipi-group">' +
      '<button type="button" class="lipi-btn" data-lipi-btn="old" aria-pressed="' + (lipi === 'old') + '" title="Old script (പഴയ ലിപി): all Malayalam on the site in the traditional orthography"><span lang="ml" aria-hidden="true">രു</span><span class="tool-text">Old script</span></button>' +
      '<span class="lipi-bar" aria-hidden="true">|</span>' +
      '<button type="button" class="lipi-btn" data-lipi-btn="new" aria-pressed="' + (lipi === 'new') + '" title="New script (പുതിയ ലിപി): all Malayalam on the site in the reformed orthography"><span lang="ml" aria-hidden="true">രു</span><span class="tool-text">New script</span></button>' +
      '</span></div>' +
      '</div></div></header>';
  }
  function footer() {
    var col = function (h, items) {
      return '<div><h2>' + h + '</h2><ul>' + items.map(function (x) {
        return '<li><a href="' + (/^https?:/.test(x[1]) ? x[1] : u(x[1])) + '"' + (x[2] ? ' id="' + x[2] + '"' : '') + '>' + x[0] + '</a></li>';
      }).join('') + '</ul></div>';
    };
    return '<footer class="site-footer"><div class="footer-grid">' +
      '<div class="about"><span class="word">Gpura <span>Corpus</span></span>' +
      '<p>An independent project, made with the agreement of Gpura (<span lang="ml">ഗ്രന്ഥപ്പുര</span>), the Keralam Digital Archive ' +
      '(<a href="https://gpura.org/">gpura.org</a>), run by the Indic Digital Archive Foundation. This site is not gpura.org. ' +
      'Its <a href="' + u('proposal/') + '">proposal</a> is a draft prepared for Gpura, for public review; Gpura has not yet approved it. ' +
      'The scans and catalogue records are Gpura’s. Gpura states no licence for the individual items: ' +
      'check a work’s copyright status before reuse (<a href="https://gpura.org/gpura-copyright-notice/">Gpura’s copyright notice</a>).' +
      '</p></div>' +
      '<nav class="footer-nav" aria-label="Footer">' +
      col('Explore', [['Library', 'library/'], ['Showcase', 'showcase/'], ['Results', 'results/'], ['Working specimen', 'specimen/american-aikyanadu-1971/'],
                      ['Download all books (ZIP)', 'https://github.com/beniza/gpura-corpus/releases/download/corpus-sample/gpura-corpus-sample.zip', 'footer-zip']]) +
      col('About', [['Proposal (draft)', 'proposal/'], ['How it’s made', 'how-it-works/'], ['What we tried', 'experiments/'], ['Sarvam OCR requirements', 'sarvam-requirements/'], ['Paper', 'paper/'], ['Walkthrough', 'walkthrough/']]) +
      col('Project', [['Give feedback', FEEDBACK], ['Code on GitHub', 'https://github.com/beniza/gpura-corpus'], ['Gpura (gpura.org)', 'https://gpura.org/'],
                      ['Gpura’s copyright notice', 'https://gpura.org/gpura-copyright-notice/']]) +
      '</nav></div></footer>';
  }
  function mount() {
    var body = document.body;
    if (!body || body.querySelector('.site-header')) return;
    var main = document.querySelector('main') || document.querySelector('.wrap');
    if (main && !main.id) main.id = 'main';
    else if (main && main.id !== 'main' && !document.getElementById('main')) {
      var a = document.createElement('span'); a.id = 'main'; main.parentNode.insertBefore(a, main);
    }
    body.insertAdjacentHTML('afterbegin', header());
    de.classList.add('has-header');
    if (!body.hasAttribute('data-no-footer')) body.insertAdjacentHTML('beforeend', footer());
    var h = body.querySelector('.site-header'), t = h.querySelector('.menu-toggle'), about = h.querySelector('nav details');
    t.addEventListener('click', function () {
      var open = h.classList.toggle('open');
      t.setAttribute('aria-expanded', String(open));
    });
    document.addEventListener('click', function (e) { if (about && !about.contains(e.target)) about.open = false; });
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      if (about && about.open) { about.open = false; about.querySelector('summary').focus(); }
      else if (h.classList.contains('open')) {          // the phone menu: close it, back to its button
        h.classList.remove('open'); t.setAttribute('aria-expanded', 'false'); t.focus();
      }
    });
    // the all-books ZIP's link comes from downloads/index.json (written by package.py)
    fetch(u('downloads/index.json')).then(function (r) { return r.json(); }).then(function (d) {
      var all = d.filter(function (x) { return x.item === '*'; })[0], a = document.getElementById('footer-zip');
      if (all && all.url && a) a.href = /^https?:/.test(all.url) ? all.url : u(all.url);
    }).catch(function () {});
    sync();
  }
  if (document.body) mount(); else document.addEventListener('DOMContentLoaded', mount);
})();
