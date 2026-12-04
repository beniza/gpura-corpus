/* The Sarvam requirements page: every figure and table comes from data.json (pipeline/tools/sarvam_requirements.py).
   Nothing here holds a number of its own; elements with data-k="<path>" get the value at that path. */
(function () {
  'use strict';
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };
  var fmt = function (v) {
    if (typeof v === 'number') return v.toLocaleString('en-GB');
    if (Array.isArray(v)) return v.join(', ');
    return v == null ? '–' : String(v);
  };
  var ml = function (s) { return '<span lang="ml">' + esc(s) + '</span>'; };
  // escape, then put every run of Malayalam into a lang="ml" span (the old/new script switch and the Malayalam font)
  var mlw = function (s) { return esc(s).replace(/([\u0D00-\u0D7F\u200C\u200D]+(?:[ \u200C\u200D]+[\u0D00-\u0D7F]+)*)/g, '<span lang="ml">$1</span>'); };
  var $ = function (sel) { return document.querySelector(sel); };
  var STATUS = function (s) { return '<span class="status ' + s + '">' + s + '</span>'; };

  function fill(d) {
    var S = d.summary, runs = d.runs, R = {};
    runs.forEach(function (r) { R[r.id] = r; });
    var pachu = d.layout.coverage.filter(function (c) { return c.run === 'run2' && c.book === '1877-kerala-bhashavyakaranam-glp'; })[0] || {};
    var ctx = { generated: d.generated, pages_gpura: d.pages_gpura, repeat_min: d.repeat_min,
                pachu: { first_canvas: pachu.export_page_1_canvas || pachu.first_canvas, pages: pachu.pages, pages_total: pachu.pages_total }};
    runs.forEach(function (r) { ctx[r.id] = Object.assign({ label: r.label }, S[r.id]); });
    document.querySelectorAll('[data-k]').forEach(function (el) {
      var v = el.getAttribute('data-k').split('.').reduce(function (o, k) { return o == null ? o : o[k]; }, ctx);
      el.textContent = fmt(v);
    });
    return { S: S, R: R, runs: runs };
  }

  function table(sel, head, rows) {
    var t = $(sel);
    if (!t) return;
    if (head) t.tHead.innerHTML = '<tr>' + head.map(function (h, i) { return '<th scope="col"' + (h.num ? ' class="num"' : '') + '>' + h.t + '</th>'; }).join('') + '</tr>';
    t.tBodies[0].innerHTML = rows.map(function (r) {
      return '<tr>' + r.map(function (c, i) {
        var o = typeof c === 'object' && c !== null && !Array.isArray(c) ? c : { v: c };
        var tag = i === 0 ? 'th scope="row"' : 'td';
        return '<' + tag + (o.num ? ' class="num"' : '') + '>' + (o.html != null ? o.html : esc(fmt(o.v))) + '</' + tag.split(' ')[0] + '>';
      }).join('') + '</tr>';
    }).join('');
  }
  var N = function (v) { return { v: v, num: true }; };
  var H = function (h, num) { return { t: h, num: !!num }; };
  var book = function (d, s) { return (d.books[s] && d.books[s].short) || s; };

  function summary(d, c) {
    var s = c.S;
    var rows = [
      ['P0-1a', 'NTA: one sequence per printed shape', 'P0', ['confirmed', 'measured'], 'NTA sequences in neither sheet column', 'nta_not_in_sheet', '#p0-1a'],
      ['P0-1b', 'TTA: one sequence per printed shape', 'P0', ['measured', 'suspected'], 'words spelled 2+ ways in one book (NTA/TTA)', 'respelled', '#p0-1b'],
      ['P0-2', 'Dot reph returned as U+0D4E', 'P0', ['confirmed', 'suspected'], 'U+0D4E in the output', 'u0d4e', '#p0-2'],
      ['P0-3', 'No text that is not on the page', 'P0', ['confirmed', 'suspected'], 'lines below the last printed line', 'below_lines', '#p0-3'],
      ['P0-4', 'No characters from other scripts', 'P0', ['confirmed', 'suspected'], 'characters from other Indic scripts', 'other_script_chars', '#p0-4'],
      ['Other', 'Line breaks, conjuncts and older forms kept as printed', 'P0', ['suspected'], 'paragraph blocks with lines merged or missing', 'merged_blocks', '#other'],
      ['Layout', 'Text tied to printed lines', '–', ['measured'], 'table cells returned instead of lines', 'table_cells', '#layout'],
      ['P2', 'Line coordinates, confidence, normalised text, documentation, model version', 'P2', ['measured'], 'line coordinates in the output', null, '#p2']
    ];
    table('#t-summary', null, rows.map(function (r) {
      var cells = [{ html: '<a href="' + r[6] + '">' + r[0] + '</a>' }, { html: esc(r[1]) + '<span class="nm">' + esc(r[4]) + '</span>' }, r[2],
                   { html: r[3].map(STATUS).join(' ') }];
      c.runs.forEach(function (run) { cells.push(r[5] ? N(s[run.id][r[5]]) : { html: d.p2[run.id] && d.p2[run.id].line_coordinates ? 'yes' : 'none', num: true }); });
      return cells;
    }));
    var th = $('#t-summary thead tr');
    th.innerHTML = '<th scope="col">ID</th><th scope="col">Requirement and measure</th><th scope="col">Priority</th><th scope="col">Status</th>' +
      c.runs.map(function (r) { return '<th scope="col" class="num">' + esc(r.short) + '</th>'; }).join('');
  }

  function sheet(d) {
    var rows = [];
    for (var i = 0; i < d.sheet_nta.side.length; i++) {
      rows.push([d.sheet_nta.side[i], d.sheet_nta.stacked[i], d.sheet_tta.side[i], d.sheet_tta.stacked[i]].map(function (x, j) {
        return { html: ml(x.seq) + ' <span class="cp">' + esc(x.cps) + '</span>' };
      }));
    }
    table('#t-sheet', null, rows);
    // the first column is data, not a row header, in this table
    document.querySelectorAll('#t-sheet tbody th').forEach(function (th) { var td = document.createElement('td'); td.innerHTML = th.innerHTML; th.replaceWith(td); });
  }

  function kinds(d, c, sel, list, key, extraGpura) {
    var head = [H('Kind')].concat(c.runs.map(function (r) { return H(esc(r.short), true); }));
    var g = extraGpura ? Object.keys(d.gpura_text).filter(function (s) { return d.gpura_text[s].pages > 1; }) : [];
    g.forEach(function (s) { head.push(H('Gpura’s text, ' + esc(book(d, s)), true)); });
    table(sel, head, list.map(function (k) {
      var row = [{ html: mlw(k.label) }];
      c.runs.forEach(function (r) { row.push(N(r[key][k.id] || 0)); });
      g.forEach(function (s) { row.push(N((d.gpura_text[s][key] || {})[k.id] || 0)); });
      return row;
    }).concat([[{ html: 'All' }].concat(c.runs.map(function (r) { return N(r[key === 'nta_kind' ? 'nta_total' : 'tta_total']); }))
      .concat(g.map(function (s) { var t = 0, o = d.gpura_text[s][key] || {}; for (var k in o) t += o[k]; return N(t); }))]));
  }

  function ntaSeq(d, c) {
    table('#t-nta-seq', [H('Sequence'), H('Code points'), H('Sheet column')].concat(c.runs.map(function (r) { return H(esc(r.short), true); })),
      d.nta_sequences.map(function (q) {
        return [{ html: ml(q.seq) }, { html: '<span class="cp">' + esc(q.cps) + '</span><span class="nm">' + esc(q.names) + '</span>' }, q.sheet || 'neither']
          .concat(c.runs.map(function (r) { return N(r.nta[q.seq] || 0); }));
      }));
    var books = {};
    c.runs.forEach(function (r) { Object.keys(r.by_book).forEach(function (s) { books[s] = 1; }); });
    var head = [H('Book'), H('Run')].concat(d.nta_kinds.map(function (k) { return { t: k.label.split(' type')[0].split(' with')[0], num: true }; })).concat([H('All', true)]);
    var rows = [];
    Object.keys(books).sort().forEach(function (s) {
      c.runs.forEach(function (r) {
        var b = r.by_book[s];
        if (!b) return;
        rows.push([book(d, s), r.id.replace('run', 'Run ')].concat(d.nta_kinds.map(function (k) { return N(b.nta_kind[k.id] || 0); })).concat([N(b.nta_total)]));
      });
    });
    table('#t-nta-books', head.map(function (h) { return { t: mlw(h.t), num: h.num }; }), rows);
  }

  function newton(d, c) {
    var nt = d.newton_table, forms = nt.forms;
    var head = [H('Word'), H('Counted by')].concat(forms.map(function (f) { return { t: ml(f.seq) + '<span class="nm">' + esc(f.cps) + '</span>', num: true }; })).concat([H('All', true)]);
    var rows = [];
    nt.rows.forEach(function (row) {
      var srcs = [['doc', 'The document']].concat(c.runs.filter(function (r) { return row[r.id]; }).map(function (r) { return [r.id, r.short]; }));
      srcs.forEach(function (sr, i) {
        var v = row[sr[0]];
        rows.push([{ html: i === 0 ? ml(row.word) + ' <span class="muted">/' + esc(row.roman) + '/ (' + esc(row.gloss) + ')</span>' : '' }, sr[1]]
          .concat(v.map(N)).concat([N(v.reduce(function (a, b) { return a + b; }, 0))]));
      });
    });
    table('#t-newton', head, rows);
    var t = c.S.newton_table;
    $('#nt-run1').textContent = t.doc_equals.indexOf('run1') >= 0 ? 'gives exactly the document’s figures, so the document’s table describes run 1' :
      'differs from the document’s figures in ' + t.rows_changed.run1 + ' rows';
    $('#nt-run2').textContent = (t.same_totals.indexOf('run2') >= 0 ? 'each word has the same total as in run 1, but ' : '') +
      t.rows_changed.run2 + ' of ' + nt.rows.length + ' rows split differently between the forms.';
  }

  function respelled(d, c) {
    var books = {};
    c.runs.forEach(function (r) { Object.keys(r.by_book).forEach(function (s) { books[s] = 1; }); });
    table('#t-respelled', [H('Book')].concat(c.runs.map(function (r) { return H(esc(r.short) + ': words', true); })),
      Object.keys(books).sort().map(function (s) {
        return [book(d, s)].concat(c.runs.map(function (r) { return r.by_book[s] ? N(r.by_book[s].respelled) : '–'; }));
      }));
    var html = '';
    c.runs.forEach(function (r) {
      Object.keys(r.by_book).sort().forEach(function (s) {
        var L = r.by_book[s].respelled_list;
        if (!L.length) return;
        html += '<h4>' + esc(book(d, s)) + ', ' + esc(r.short) + '</h4><div class="tw"><table><caption class="visually-hidden">Words spelled more than one way</caption>' +
          '<thead><tr><th scope="col">Spellings (count, first page)</th></tr></thead><tbody>' +
          L.map(function (x) {
            return '<tr><td>' + x.spellings.map(function (y) { return ml(y.word) + ' ' + y.n + '× <span class="muted">p. ' + y.page + '</span>'; }).join(' · ') + '</td></tr>';
          }).join('') + '</tbody></table></div>';
      });
    });
    $('#respelled-lists').innerHTML = html;
  }

  function leibniz(d, c) {
    var words = {};
    c.runs.forEach(function (r) { (d.leibniz.all[r.id] || []).forEach(function (o) { words[o.word] = o.cps; }); });
    table('#t-leibniz', [H('Word as returned'), H('Code points')].concat(c.runs.map(function (r) { return H(esc(r.short), true); })),
      Object.keys(words).sort().map(function (w) {
        return [{ html: ml(w) }, { html: '<span class="cp">' + esc(words[w]) + '</span>' }].concat(c.runs.map(function (r) {
          var o = (d.leibniz.all[r.id] || []).filter(function (x) { return x.word === w; })[0];
          return N(o ? o.n : 0);
        }));
      }));
    var parts = c.runs.map(function (r) {
      var L = d.thozhilali.words[r.id] || [];
      return esc(r.short) + ': ' + (L.length ? L.map(function (o) { return ml(o.word) + ' ' + o.n + '×'; }).join(', ') : 'none');
    });
    $('#thoz-words').innerHTML = 'Its words of this kind, as returned: ' + parts.join('; ') + '.';
  }

  function reph(d, c) {
    var rows = [];
    c.runs.forEach(function (r) {
      Object.keys(r.by_book).sort().forEach(function (s) {
        var L = r.by_book[s].reph_candidates;
        if (!L) return;
        var tot = L.reduce(function (a, x) { return a + x.n; }, 0);
        rows.push([book(d, s), r.short, N(r.by_book[s].pages), N(tot), N(L.length),
                   { html: L.slice(0, 8).map(function (x) { return ml(x.word) + ' ' + x.n + '×'; }).join(', ') || '–' }]);
      });
    });
    table('#t-reph', [H('Book'), H('Run'), H('Pages', true), H('Candidates', true), H('Words', true), H('Commonest words')], rows);
  }

  function scripts(d, c) {
    var rows = [];
    c.runs.forEach(function (r) {
      Object.keys(r.by_book).sort().forEach(function (s) {
        var o = r.by_book[s].other_scripts, by = {};
        o.forEach(function (x) { x.scripts.forEach(function (sc) { by[sc] = (by[sc] || 0) + 1; }); });
        if (!o.length) return;
        rows.push([book(d, s), r.short, N(o.reduce(function (a, x) { return a + x.n; }, 0)),
                   N(o.map(function (x) { return x.page; }).filter(function (v, i, a) { return a.indexOf(v) === i; }).length),
                   Object.keys(by).sort().join(', ')]);
      });
    });
    table('#t-scripts', [H('Book'), H('Run'), H('Characters', true), H('Pages', true), H('Scripts')], rows);
  }

  function oldForms(d, c) {
    var keys = ['samvruthokaram ു്', 'old AU sign ൌ (0D4C)', 'AU length mark ൗ (0D57)', 'atomic chillus (0D7A-0D7F)', 'chillu with ZWJ (്‍)', 'dot reph ൎ (0D4E)', 'text not in NFC (lines)'];
    var books = {};
    c.runs.forEach(function (r) { Object.keys(r.by_book).forEach(function (s) { if ((d.books[s].date || '9') < '1950') books[s] = 1; }); });
    var head = [H('Form')].concat(c.runs.map(function (r) { return H(esc(r.short) + ', all books', true); }));
    var cols = [];
    Object.keys(books).sort().forEach(function (s) { c.runs.forEach(function (r) { if (r.by_book[s]) { cols.push([r, s]); head.push(H(esc(book(d, s)) + ', ' + esc(r.id.replace('run', 'run ')), true)); } }); });
    table('#t-old', head.map(function (h) { return { t: h.t, num: h.num }; }), keys.map(function (k) {
      return [{ html: mlw(k) }]
        .concat(c.runs.map(function (r) { return N(r.old_forms[k] || 0); }))
        .concat(cols.map(function (x) { return N(x[0].by_book[x[1]].old_forms[k] || 0); }));
    }));
  }

  function layout(d, c) {
    table('#t-unplaced', [H('Book'), H('Run-2 lines on a printed line', true), H('Run-2 lines on no printed line', true), H('Pages with no printed line found', true)],
      d.layout.unplaced.map(function (u) {
        var nl = d.layout.nolines.filter(function (x) { return x.book === u.book; }).length;
        return [book(d, u.book), N(u.placed), N(u.unplaced), N(nl)];
      }));
    var p = d.p2, r1 = c.runs[0].id;
    var yes = function (k) { return c.runs.map(function (r) { return esc(r.short) + ': ' + (p[r.id][k] ? 'yes' : 'no'); }).join('; '); };
    table('#t-p2', null, [
      ['Text for each printed line, with its coordinates', { html: 'Coordinates for blocks only, not for lines (' + yes('line_coordinates') + ')' }],
      ['A confidence score per line or word', { html: 'One score per block (' + yes('block_confidence') + ')' }],
      ['Modern spelling, if offered, as a separate field', { html: 'No separate field (' + yes('normalised_field') + ')' }],
      ['Documentation of any normalisation the model applies', 'None found'],
      ['A model version that archives can record', { html: 'No model or version field (' + yes('model_version') + ')' }],
      ['A request flag for diplomatic (as-printed) output', 'Not offered']
    ]);
    c.runs.forEach(function (r) {
      var el = $('#fields-' + r.id);
      if (el) el.textContent = ['top: ' + p[r.id].fields.top.join(', '), 'page: ' + p[r.id].fields.page.join(', '), 'block: ' + p[r.id].fields.block.join(', ')].join(' · ');
    });
  }

  function pass(d, c) {
    var LABEL = { sheet: 'Every test case comes back as its listed sequence (checked Newton words as ൻെറ)',
                  one_spelling: 'Each word spelled one way within a book for NTA and TTA',
                  reph: 'The dot reph returned as U+0D4E wherever it is printed',
                  script: 'No characters of another script on Malayalam pages unless printed',
                  blank: 'No text below the last printed line on Newton pp. 37, 126 and 135' };
    var ids = d.pass[0].rows.map(function (x) { return x.id; });
    table('#t-pass', [H('Criterion')].concat(d.pass.map(function (p) { var r = c.R[p.run]; return H(esc(r ? r.short : p.run)); })),
      ids.map(function (id) {
        return [{ html: mlw(LABEL[id] || id) }].concat(d.pass.map(function (p) {
          var x = p.rows.filter(function (y) { return y.id === id; })[0];
          return { html: '<span class="' + (x.ok ? 'ok' : 'fail') + '">' + (x.ok ? 'pass' : 'fail') + '</span>: ' + esc(x.measure) + '<span class="nm">' + esc(x.detail) + '</span>' };
        }));
      }));
  }

  function examples(d, c) {
    var runName = {};
    c.runs.forEach(function (r) { runName[r.id] = r.short; });
    document.querySelectorAll('.examples[data-section]').forEach(function (box) {
      var sec = box.getAttribute('data-section');
      var list = d.examples.filter(function (e) { return e.section === sec; });
      box.innerHTML = list.map(function (e) {
        var where = esc(book(d, e.book)) + ', viewer page ' + e.page + (e.line_id ? ', line ' + esc(e.line_id) : '');
        var img = e.crop ? '<img loading="lazy" src="' + esc(e.crop.url) + '" width="' + e.crop.w + '" height="' + e.crop.h + '"' +
          (e.crop.h > 400 ? ' class="tall"' : '') + ' alt="Scan crop from Gpura: ' + where.replace(/"/g, '') + ' (' + esc(e.crop_of) + ')">' : '';
        var outs = Object.keys(e.outputs).map(function (rid) {
          var o = e.outputs[rid];
          var many = o.length > 4;
          var cell = (sec === 'invented' || sec === 'merged') ?
            '<ol class="lines">' + o.slice(0, 4).map(function (x) { return '<li>' + ml(x.word) + '</li>'; }).join('') + '</ol>' +
              (many ? '<span class="muted">' + o.length + ' lines in all</span>' : '') :
            o.map(function (x) { return ml(x.word) + (x.cps ? ' <span class="cp">' + esc(x.cps) + '</span>' : '') + (x.names ? '<span class="nm">' + esc(x.names) + '</span>' : ''); }).join('<br>');
          return '<tr><th scope="row">' + esc(runName[rid] || rid) + '</th><td>' + cell + '</td></tr>';
        }).join('');
        var exp = e.expected || {};
        outs += '<tr><th scope="row">Expected</th><td>' + mlw(exp.text) +
          (exp.cps ? ' <span class="cp">' + esc(exp.cps) + '</span>' : '') + (exp.names ? '<span class="nm">' + esc(exp.names) + '</span>' : '') + '</td></tr>';
        return '<figure class="ex" id="' + esc(e.id) + '">' + img + '<figcaption><p class="ex-title"><span>' + mlw(e.title) + '</span>' + STATUS(e.status) + '</p>' +
          '<p class="muted" style="margin:0">' + where + '</p>' +
          '<div class="tw"><table><caption class="visually-hidden">Output and expected sequence</caption><tbody>' + outs + '</tbody></table></div>' +
          (e.note ? '<p class="note">' + mlw(e.note) + '</p>' : '') +
          '<p class="links"><a href="' + esc(e.corpus) + '">Corpus ' + (e.line_id ? 'line' : 'page') + '</a><a href="' + esc(e.gpura) + '">Gpura page ' + e.page + '</a>' +
          (e.crop ? '<a href="' + esc(e.crop.url) + '">Crop (IIIF)</a>' : '') + '</p></figcaption></figure>';
      }).join('') || '<p class="muted">No example in the data.</p>';
    });
  }

  fetch('data.json').then(function (r) { return r.json(); }).then(function (d) {
    var c = fill(d);
    summary(d, c); sheet(d);
    kinds(d, c, '#t-nta-kinds', d.nta_kinds, 'nta_kind', true);
    kinds(d, c, '#t-tta-kinds', d.tta_kinds, 'tta_kind', true);
    ntaSeq(d, c); newton(d, c); respelled(d, c); leibniz(d, c); reph(d, c); scripts(d, c); oldForms(d, c); layout(d, c); pass(d, c);
    examples(d, c);
    if (location.hash) { var t = document.getElementById(location.hash.slice(1)); if (t) t.scrollIntoView(); }
  }).catch(function (e) {
    var p = document.createElement('p');
    p.className = 'draft-label';
    p.textContent = 'The figures could not be loaded (data.json): ' + e.message;
    document.querySelector('.article-body').prepend(p);
  });
})();
