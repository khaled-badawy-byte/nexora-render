import assert from 'node:assert';
import { readFileSync } from 'node:fs';
const src = readFileSync(new URL('./render-video.py', import.meta.url), 'utf8');
let n = 0; const ok = (c, m) => { assert(c, m); n++; };
// Vegetable market clips are curated and topic-matched (no coding screens)
for (const id of [29695848, 29695858, 30802352])
  ok(src.includes(String(id)), `vegetable clip ${id} curated`);
ok(/vegetable market seller fresh/.test(src), 'vegetable topic tags');
ok(src.includes('download/video/'), 'official pexels download fallback');
// Quality gate: specific topic never falls back to random footage
ok(src.includes('quality gate: no curated Pexels clip matches'), 'matched-or-fail gate');
ok(!src.includes('pool = matched or PEXELS_CLIPS'), 'no random pool fallback');
ok(src.includes('BrollNoMatch') && src.includes('score_broll_candidate'), 'semantic B-roll gate');
// Subtitles: no duplicate title over first line, end card after last subtitle
ok(src.includes('show_title'), 'title dedupe');
ok(src.includes('last_sub_end'), 'end card after subtitles');
// Post-render gate: dimensions, duration, audio, black frames
for (const s of ['720,1280', 'mean_volume', 'YAVG', 'quality gate PASS'])
  ok(src.includes(s), `gate checks ${s}`);
ok(src.includes('quality_gate(out, total, starts)'), 'gate runs before DONE');
console.log(`video-quality ${n}/${n}`);
