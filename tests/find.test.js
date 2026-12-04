#!/usr/bin/env node
/* Tests for docs/search/find.js, the site's search matching.

     node tests/find.test.js                          # the checks below
     node tests/find.test.js --against OLD/find.js    # also: default search gives the same results as OLD, on every
                                                      # line of every book in docs/search/data/

   The second form is how a change to find.js shows that default search is unchanged: get the old file with
   `git show origin/main:docs/search/find.js > old-find.js`. */
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
const DATA = path.join(ROOT, 'docs', 'search', 'data');

function load(file) {
  const ctx = { window: {}, URL, console, fetch: () => Promise.reject(new Error('no fetch in tests')) };
  ctx.document = { currentScript: { src: 'file:///search/find.js' }, querySelector: () => null };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(file, 'utf8'), ctx, { filename: file });
  return ctx.window.GpuraFind;
}

let failures = 0, checks = 0;
function eq(got, want, what) {
  checks++;
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g !== w) { failures++; console.log(`FAIL ${what}\n  got  ${g}\n  want ${w}`); }
}

const F = load(path.join(ROOT, 'docs', 'search', 'find.js'));

// a tiny shard in the index's format, read the way F.shard() reads it
function shardOf(lines) {
  return { b: 't', pages: [{ id: 'p001', printed: null, lines: lines.map((t, i) => ({ id: `p001_l${i + 1}`, text: t, n: F.norm(t) })) }] };
}
const S = shardOf(['തൻറെ വീട്', 'തന്റെ വീട്', 'തൻ്റെ വീട്', 'അൎത്ഥം', 'അർത്ഥം', 'ആണു്', 'ആണ്', 'Newton', 'newton',
                   'ന്‍റെ', 'ഇതു‍കൂടി', 'ൻറെ'.normalize('NFD')]);
const ids = (q, exact) => F.searchShard(S, F.terms(q, exact)).hits.map(h => h.id);

// default: the Malayalam equivalences
eq(ids('ൻറെ'), ['p001_l1', 'p001_l2', 'p001_l3', 'p001_l10', 'p001_l12'], 'default ൻറെ finds every -nte spelling');
eq(ids('അർത്ഥം'), ['p001_l4', 'p001_l5'], 'default: dot reph = chillu r');
eq(ids('ആണ്'), ['p001_l6', 'p001_l7'], 'default: samvruthokaram');
eq(ids('NEWTON'), ['p001_l8', 'p001_l9'], 'default: capitals ignored');
eq(F.terms('ൻറെ').exact, undefined, 'default terms carry no exact flag');

// exact: code points as typed, NFC only
eq(ids('ൻറെ', true), ['p001_l1', 'p001_l12'], 'exact ൻറെ: only 0D7B 0D31 0D46 (NFD text found after NFC)');
eq(ids('ന്റെ', true), ['p001_l2'], 'exact ന്റെ');
eq(ids('ൻ്റെ', true), ['p001_l3'], 'exact ൻ്റെ');
eq(ids('ന്‍റെ', true), ['p001_l10'], 'exact: ZWJ counts');
eq(ids('അൎത്ഥം', true), ['p001_l4'], 'exact: dot reph only');
eq(ids('അർത്ഥം', true), ['p001_l5'], 'exact: chillu r only');
eq(ids('ആണു്', true), ['p001_l6'], 'exact: samvruthokaram kept');
eq(ids('Newton', true), ['p001_l8'], 'exact: capitals count');
eq(ids('"തൻറെ വീട്"', true), ['p001_l1'], 'exact: quoted words together');
eq(ids('വീട് തൻ്റെ', true), ['p001_l3'], 'exact: several words, all needed');
eq(F.terms('ൻറെ', true).exact, true, 'exact terms carry the flag');
eq(F.tooShort(F.terms('ൌ', true)), false, 'exact: one sign is long enough');
eq(F.tooShort(F.terms('ൌ')), true, 'default: one sign is still too short');
eq(ids('ു്', true), ['p001_l6'], 'exact: a single sign sequence');
eq(F.mark('തൻറെ വീട്', F.terms('ൻറെ', true)), 'ത<mark>ൻറെ</mark> വീട്', 'exact mark: exactly the code points found');
eq(F.mark('തന്റെ വീട്', F.terms('ൻറെ', true)), 'തന്റെ വീട്', 'exact mark: no equivalent marked');
eq(F.mark('തന്റെ വീട്', F.terms('ൻറെ')), 'ത<mark>ന്റെ</mark> വീട്', 'default mark: equivalent spelling marked');

// --against OLD: every line of every shard, a set of queries, default mode, old and new give the same
const at = process.argv.indexOf('--against');
if (at > 0) {
  const OLD = load(path.resolve(process.argv[at + 1]));
  const Q = ['ൻറെ', 'ന്റെ', 'ൻ്റെ', 'ൻെറ', 'ററ', 'റ്റ', 'അർത്ഥ', 'അൎത്ഥ', 'ആണു്', 'കോട്ടയ', 'ന്യൂട്ടൻ', 'Newton', 'TRAVANCORE',
             '"സർ ഐസക്"', 'തിരുവിതാംകൂർ', 'ൌ', 'ൗ', 'ു്', 'ൿ', 'a', 'the king', 'ക്ക', '൧൦', '1957', 'ഇ‍തു'];
  let lines = 0;
  for (const f of fs.readdirSync(DATA).filter(f => f.endsWith('.json') && f !== 'index.json').sort()) {
    const d = JSON.parse(fs.readFileSync(path.join(DATA, f), 'utf8'));
    const mk = Fx => ({ b: d.b, pages: d.p.map(p => ({ id: p[0], printed: p[1], lines: p[2].map(l => ({ id: p[0] + '_' + l[0], text: l[1], n: Fx.norm(l[1]) })) })) });
    const a = mk(OLD), b = mk(F);
    a.pages.forEach((p, i) => p.lines.forEach((l, j) => {
      lines++;
      const m = b.pages[i].lines[j];
      if (l.n !== m.n) { failures++; console.log(`FAIL norm differs: ${f} ${l.id}`); }
    }));
    for (const q of Q) {
      const ra = OLD.searchShard(a, OLD.terms(q)), rb = F.searchShard(b, F.terms(q));
      checks++;
      if (JSON.stringify(ra) !== JSON.stringify(rb)) { failures++; console.log(`FAIL search differs: ${f} "${q}"`); }
      checks++;
      const ma = ra.hits.map(h => OLD.mark(h.text, OLD.terms(q))).join('\n'), mb = rb.hits.map(h => F.mark(h.text, F.terms(q))).join('\n');
      if (ma !== mb) { failures++; console.log(`FAIL marks differ: ${f} "${q}"`); }
    }
  }
  for (const q of Q) eq(JSON.stringify(F.terms(q)), JSON.stringify(OLD.terms(q)), `terms("${q}") as before`);
  console.log(`compared with ${process.argv[at + 1]}: ${lines} lines, ${Q.length} queries`);
}

console.log(`${checks} checks, ${failures} failed`);
process.exit(failures ? 1 : 0);
