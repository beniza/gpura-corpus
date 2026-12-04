/* Full-text search of the books: the one place for the matching rules, shared by the search page (search/), the
   reader's "Search in this book" (read/) and the library's filter (library/). Load it with
     <script src=".../search/find.js"></script>
   It defines window.GpuraFind. The index it reads is written by pipeline/tools/search_index.py (format described
   there): search/data/index.json (the books) and one shard per book, search/data/<item>.json, fetched only when
   that book is searched.

   Matching (both the query and the text go through norm()):
   - Unicode NFC; zero-width joiner and non-joiner and soft hyphen ignored;
   - old and new Malayalam spellings are equal: atomic chillus (ൺ ൻ ർ ൽ ൾ ൿ ൔ ൕ ൖ) = consonant + virama, so
     ൻറ = ന്റ and ൻ = ന്‍ = ന്; dot reph (ൎ) = ര്; the old au sign ൌ = ൗ; ു് (samvruthokaram, as in ആണു്) = ്;
     a doubled virama (from ൻ്റ) counts once;
   - Latin letters ignore case; runs of white space count as one space;
   - substring: a word is found inside a longer, inflected word (ന്യൂട്ടൻ finds ന്യൂട്ടന്റെ). There is no stemming: a
     word whose ending changes when inflected is found by its unchanging part (കോട്ടയ finds കോട്ടയം and കോട്ടയത്ത്);
   - several words: a line matches when it has all of them; "quoted words" must appear together.
   A match is found within one line only: a word broken across two lines is not found.

   Exact spelling (terms(q, true); the pages' ?exact=1): the query and the text are only put in Unicode NFC. Every
   other rule above is off: ൻറ, ന്റ and ൻ്റ are three different spellings, joiners count, capitals count. Still
   substring, still several words. The terms array carries the mode (ts.exact), so matches(), mark() and
   searchShard() need no extra argument. */
(function () {
  'use strict';
  var me = document.currentScript || document.querySelector('script[src$="find.js"]');
  var DATA = new URL('data/', me.src).href;

  var MAP = {
    'ൺ': 'ണ്', 'ൻ': 'ന്', 'ർ': 'ര്', 'ൽ': 'ല്',
    'ൾ': 'ള്', 'ൿ': 'ക്', 'ൔ': 'മ്', 'ൕ': 'യ്',
    'ൖ': 'ഴ്', 'ൎ': 'ര്', 'ൌ': 'ൗ'
  };
  var SKIP = /[‌‍­]/;
  var SPACE = /\s/;
  var VIRAMA = '്';

  /* Normalise s. With withMap, also return for each character of the result its index in s.normalize('NFC'). */
  function normalise(s, withMap) {
    s = String(s == null ? '' : s).normalize('NFC');
    var out = '', map = withMap ? [] : null, last = ' ';
    for (var i = 0; i < s.length; i++) {
      var c = s[i];
      if (SKIP.test(c)) continue;
      if (c === 'ു' && s[i + 1] === VIRAMA) continue;           // ു് → ്
      var rep;
      if (SPACE.test(c)) { if (last === ' ') continue; rep = ' '; }
      else rep = MAP[c] || (c < 'ഀ' || c > 'ൿ' ? c.toLowerCase() : c);
      for (var k = 0; k < rep.length; k++) {
        var r = rep[k];
        if (r === VIRAMA && last === VIRAMA) continue;              // ൻ്റ: one virama
        out += r; last = r;
        if (map) map.push(i);
      }
    }
    if (last === ' ' && out) { out = out.slice(0, -1); if (map) map.pop(); }
    return withMap ? { s: out, map: map, src: s } : out;
  }
  function norm(s) { return normalise(s, false); }
  /* Exact spelling: NFC and nothing else. */
  function exactNorm(s) { return String(s == null ? '' : s).normalize('NFC'); }

  /* The query as normalised terms: words, or "quoted words" kept together. With exact, the terms are only in NFC
     and the array has exact = true. */
  function terms(q, exact) {
    var out = [], re = /"([^"]*)"|(\S+)/g, m, f = exact ? exactNorm : norm;
    q = String(q || '').replace(/[“”]/g, '"');
    if (exact) q = q.normalize('NFC');
    while ((m = re.exec(q))) {
      var t = f(m[1] != null ? m[1] : m[2]);
      if (exact) t = t.trim();
      if (t && out.indexOf(t) < 0) out.push(t);
    }
    // a word that is part of another term adds nothing
    out = out.filter(function (t) { return !out.some(function (u) { return u !== t && u.indexOf(t) >= 0; }); });
    if (exact) out.exact = true;
    return out;
  }
  var MIN = 2;
  // exact spelling may look for one sign (ൌ, ൎ): any non-empty query is long enough
  function tooShort(ts) { return !ts.length || ts.join('').replace(/ /g, '').length < (ts.exact ? 1 : MIN); }
  function matches(n, ts) {
    for (var i = 0; i < ts.length; i++) if (n.indexOf(ts[i]) < 0) return false;
    return ts.length > 0;
  }

  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
  // Malayalam signs that belong to the letter before them: a highlight never starts or ends inside a letter.
  var COMBINING = /[ഀ-ഃ഻഼ാ-്ൗൢൣ‌‍]/;
  var CONSONANT = /[ക-ഺ]/;

  /* text as HTML with every match of the terms in <mark>. */
  function mark(text, ts) {
    if (typeof ts === 'string') ts = terms(ts);
    var exact = !!(ts && ts.exact);
    var n = exact ? { s: exactNorm(text), src: exactNorm(text) } : normalise(text, true), t = n.src;
    if (!ts || !ts.length) return esc(t);
    var spans = [];
    ts.forEach(function (q) {
      var from = 0, at;
      while ((at = n.s.indexOf(q, from)) !== -1) {
        if (exact) { spans.push([at, at + q.length]); from = at + q.length; continue; }   // exactly the code points found
        var a = n.map[at], b = n.map[at + q.length - 1] + 1;
        while (a > 0 && (COMBINING.test(t[a]) || t[a - 1] === VIRAMA || t[a - 1] === '‍')) a--;
        while (b < t.length && (COMBINING.test(t[b]) || (t[b - 1] === VIRAMA && CONSONANT.test(t[b])))) b++;
        spans.push([a, b]);
        from = at + q.length;
      }
    });
    if (!spans.length) return esc(t);
    spans.sort(function (x, y) { return x[0] - y[0]; });
    var html = '', last = 0, cur = null;
    spans.forEach(function (s) {
      if (cur && s[0] <= cur[1]) { cur[1] = Math.max(cur[1], s[1]); return; }
      if (cur) { html += esc(t.slice(last, cur[0])) + '<mark>' + esc(t.slice(cur[0], cur[1])) + '</mark>'; last = cur[1]; }
      cur = s.slice();
    });
    html += esc(t.slice(last, cur[0])) + '<mark>' + esc(t.slice(cur[0], cur[1])) + '</mark>';
    return html + esc(t.slice(cur[1]));
  }

  // ---- the index ----
  var cache = {};
  function json(url) {
    return cache[url] || (cache[url] = fetch(url).then(function (r) {
      if (!r.ok) { delete cache[url]; throw new Error(r.status === 404 ? 'not in the search index' : 'HTTP ' + r.status); }
      return r.json();
    }, function (e) { delete cache[url]; throw e; }));
  }
  function books() { return json(DATA + 'index.json').then(function (d) { return d.books || []; }); }
  /* One book's pages with their lines, each line with its normalised text (computed once per page visit). */
  var shards = {};
  function shard(item) {
    return shards[item] || (shards[item] = json(DATA + encodeURIComponent(item) + '.json').then(function (d) {
      return { b: d.b, pages: d.p.map(function (p) {
        return { id: p[0], printed: p[1], lines: p[2].map(function (l) { return { id: p[0] + '_' + l[0], text: l[1], n: norm(l[1]) }; }) };
      }) };
    }, function (e) { delete shards[item]; throw e; }));
  }
  /* Search one book: {count, pages (number with a hit), hits: the first `limit` [{page, printed, id, text}]}. */
  function searchShard(s, ts, limit) {
    var count = 0, pages = 0, hits = [], exact = !!(ts && ts.exact);
    limit = limit == null ? Infinity : limit;
    s.pages.forEach(function (p) {
      var on = false;
      p.lines.forEach(function (l) {
        if (exact && l.x == null) l.x = exactNorm(l.text);         // the line in NFC, made on the first exact search
        if (!matches(exact ? l.x : l.n, ts)) return;
        count++; on = true;
        if (hits.length < limit) hits.push({ page: p.id, printed: p.printed, id: l.id, text: l.text });
      });
      if (on) pages++;
    });
    return { count: count, pages: pages, hits: hits };
  }
  /* Search every book, `limit` hits kept per book. onProgress(done, total) after each book. Resolves to
     [{book, count, pages, hits}] for the books with a hit (unsorted) and the books that failed to load.
     opts.only: a list of book ids (the index's "b"); when given, only those books are searched. */
  function searchAll(ts, opts) {
    opts = opts || {};
    return books().then(function (list) {
      if (opts.only && opts.only.length) list = list.filter(function (b) { return opts.only.indexOf(b.b) >= 0; });
      var out = [], failed = [], next = 0, done = 0, workers = [];
      function work() {
        if (next >= list.length) return Promise.resolve();
        var b = list[next++];
        return shard(b.b).then(function (s) {
          var r = searchShard(s, ts, opts.limit);
          if (r.count) out.push({ book: b, count: r.count, pages: r.pages, hits: r.hits });
        }, function () { failed.push(b); }).then(function () {
          done++;
          if (opts.onProgress) opts.onProgress(done, list.length);
          return work();
        });
      }
      for (var i = 0; i < (opts.concurrency || 6); i++) workers.push(work());
      return Promise.all(workers).then(function () { return { results: out, failed: failed, books: list }; });
    });
  }

  window.GpuraFind = { norm: norm, exactNorm: exactNorm, normalise: normalise, terms: terms, tooShort: tooShort, matches: matches, mark: mark,
                       esc: esc, books: books, shard: shard, searchShard: searchShard, searchAll: searchAll, MIN: MIN };
})();
