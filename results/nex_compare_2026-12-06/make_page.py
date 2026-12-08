"""Builds nex_vs_baselines.html from report_heldout.md and report_hardab.md (written by scripts/report.py)
and the graded Terra runs listed in terra_hardab_runs.txt."""
import re, html, json, pathlib
D = pathlib.Path(__file__).parent
ROOT = D.parents[1]
pct = lambda s: float(s.split("%")[0]) if "%" in s else None
md = (D / "report_heldout.md").read_text()
rows = []
for line in md.splitlines():
    c = [x.strip() for x in line.strip().strip("|").split("|")]
    if len(c) == 10 and re.match(r"(ef_|oc_|gen_)", c[0]):
        p = pct
        rows.append(dict(d=c[0], nex=p(c[2]), part=p(c[3]), terra=p(c[5]), opus=p(c[8]), fable=p(c[9]), fg=c[4].startswith("0")))

# hard_ab designs: NEX vs raw Terra (4 suites per design)
md2 = (D / "report_hardab.md").read_text()
rows2 = []
for line in md2.splitlines():
    c = [x.strip() for x in line.strip().strip("|").split("|")]
    if len(c) == 6 and c[0].startswith("gen_"):
        rows2.append(dict(d=c[0], nex=pct(c[2]), part=pct(c[3]), terra=pct(c[5]), fg=c[4].startswith("0")))
rows2.sort(key=lambda r: (int(re.search(r"r(\d+)", r["d"]).group(1)), r["d"]))
over2 = re.search(r"Strict score, mean over suites \| \*\*([\d.]+)%", md2).group(1)
passed2 = re.search(r"Suites that pass on the correct design \| (\d+ of \d+)", md2).group(1)
tr = [json.loads(l) for r in (D / "terra_hardab_runs.txt").read_text().split() for l in open(ROOT / r / "results.jsonl")]
t_by = {}
for x in tr: t_by.setdefault(x["seed"], []).append(x)
t_part = 100 * sum(sum(x["partial_score"] for x in v) / len(v) for v in t_by.values()) / len(t_by)
t_pass = sum(x.get("status") == "graded" for x in tr)
terra2 = sum(r["terra"] for r in rows2) / len(rows2)
wins2 = sum(r["nex"] > r["terra"] for r in rows2)
ties2 = sum(r["nex"] == r["terra"] for r in rows2)
avg = lambda k: sum(r[k] for r in rows if r[k] is not None) / max(1, sum(r[k] is not None for r in rows))
over = re.search(r"Strict score, mean over suites \| \*\*([\d.]+)%", md).group(1)
partial = re.search(r"Partial score, mean over suites \| ([\d.]+)%", md).group(1)
caught = re.search(r"Bugs caught by those suites, mean \| ([\d.]+)%", md).group(1)
passed = re.search(r"Suites that pass on the correct design \| (\d+ of \d+)", md).group(1)
terra_avg = avg("terra")
wins = sum(r["nex"] > r["terra"] for r in rows)
gen = [r for r in rows if r["d"].startswith("gen")]
gavg = lambda k: sum(r[k] for r in gen) / len(gen)

def bar(v, cls, label):
    if v is None: return f'<div class="bar"><span class="lab">{label}</span><div class="track"><span class="na">no run</span></div></div>'
    return f'<div class="bar"><span class="lab">{label}</span><div class="track"><div class="fill {cls}" style="width:{v}%"></div></div><span class="val">{v:.1f}%</span></div>'

cards = ""
for r in rows:
    note = f'<p class="fg">Failed on the correct design → strict 0. Partial score: {r["part"]:.1f}%</p>' if r["fg"] else ""
    cards += f'''<section class="card"><h3>{html.escape(r["d"])}<span class="kind">{"AI-written" if r["d"].startswith("gen") else "human-written"}</span></h3>
{bar(r["nex"], "nex", "NEX (Terra)")}{bar(r["terra"], "terra", "Raw Terra")}{bar(r["opus"], "opus", "Claude Opus")}{bar(r["fable"], "fable", "Claude Fable")}{note}</section>'''

cards2 = ""
for r in rows2:
    cards2 += f'''<section class="card"><h3>{html.escape(r["d"])}<span class="kind">AI-written</span></h3>
{bar(r["nex"], "nex", "NEX (Terra)")}{bar(r["terra"], "terra", "Raw Terra")}</section>'''

page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NEX vs Raw Models</title>
<style>
:root{{--bg:#f7f7f4;--card:#fff;--fg:#1d2321;--mute:#66706b;--line:#e2e4df;--track:#eceee9;--nex:#1f7a5c;--terra:#8a94a6;--opus:#c4743a;--fable:#b89b4c;--bad:#b3412e}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151917;--card:#1e2421;--fg:#e8ece9;--mute:#9aa49f;--line:#2e3632;--track:#2a312d;--nex:#3fb58a;--terra:#7d879a;--opus:#d98b52;--fable:#cdb062;--bad:#e06a54;color-scheme:dark}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,system-ui,sans-serif;padding:32px max(16px,env(safe-area-inset-left))}}
main{{max-width:1000px;margin:auto}} h1{{margin:0 0 4px;font-size:26px}} .sub{{color:var(--mute);margin:0 0 24px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin-bottom:28px}}
.kpi{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}} .kpi b{{display:block;font-size:28px}} .kpi span{{color:var(--mute);font-size:13px}}
.kpi.hi b{{color:var(--nex)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}}
.card h3{{margin:0 0 10px;font-size:15px;font-family:ui-monospace,Menlo,monospace;display:flex;justify-content:space-between}}
.kind{{font:12px system-ui;color:var(--mute)}}
.bar{{display:grid;grid-template-columns:96px 1fr 52px;align-items:center;gap:8px;margin:5px 0;font-size:13px}}
.lab{{color:var(--mute)}} .track{{background:var(--track);height:12px;border-radius:6px;overflow:hidden;position:relative}}
.fill{{height:100%;border-radius:6px}} .nex{{background:var(--nex)}} .terra{{background:var(--terra)}} .opus{{background:var(--opus)}} .fable{{background:var(--fable)}}
.val{{text-align:right;font-variant-numeric:tabular-nums}} .na{{font-size:11px;color:var(--mute);padding-left:6px;line-height:12px;position:absolute}}
.fg{{color:var(--bad);font-size:12.5px;margin:8px 0 0}} h2{{font-size:18px;margin:32px 0 10px}}
.sec{{margin-top:40px;padding-top:16px;border-top:1px solid var(--line)}}
.note{{color:var(--mute);font-size:13.5px;max-width:70ch}}
</style></head><body><main>
<h1>NEX vs raw models: spec-only test suites</h1>
<p class="sub">26 designs in two parts · each suite graded on the correct design and 40 hidden buggy versions · strict score = share of bugs caught, 0 if any test fails on the correct design</p>
<div class="kpis">
<div class="kpi hi"><b>{over}%</b><span>NEX strict score (GPT-6.1 Terra)</span></div>
<div class="kpi"><b>{terra_avg:.1f}%</b><span>Raw GPT-6.1 Terra, same designs</span></div>
<div class="kpi"><b>{wins} of {len(rows)}</b><span>designs where NEX beat raw Terra</span></div>
<div class="kpi"><b>{caught}%</b><span>bugs caught by the {passed} suites that passed on the correct design</span></div>
</div>
<h2 class="sec">Part 1 · 10 held-out designs</h2>
<div class="grid">{cards}</div>
<h2 class="sec">Part 2 · 16 new hard_ab designs (SPI target, LIN responder, watchdog, timer)</h2>
<p class="sub">Same task and grader; hidden bugs are each design's standard set of 40. Raw Terra: 4 suites per design, run for this comparison.</p>
<div class="kpis">
<div class="kpi hi"><b>{over2}%</b><span>NEX (Terra) strict score</span></div>
<div class="kpi"><b>{terra2:.1f}%</b><span>Raw GPT-6.1 Terra, same designs</span></div>
<div class="kpi"><b>{wins2} of {len(rows2)}</b><span>designs where NEX beat raw Terra ({ties2} tied)</span></div>
<div class="kpi"><b>{passed2}</b><span>NEX suites passing on the correct design (raw Terra: {t_pass} of {len(tr)})</span></div>
</div>
<div class="grid">{cards2}</div>
<h2>Read this carefully</h2>
<p class="note">NEX wrote one suite per design; baselines average 8 or 13 suites per design, from earlier runs. One sample per design is noisy: treat the overall lead as a signal, not a result. Partial score (failing tests dropped) is {partial}%. On the 6 AI-written designs, NEX averaged {gavg("nex"):.1f}% vs Claude Opus {gavg("opus"):.1f}% and Claude Fable {gavg("fable"):.1f}% (one reply, no tools). NEX took about 18 minutes for all 10.</p>
<p class="note">Part 2: NEX again wrote one suite per design, raw Terra four. Raw Terra's gap is partly suites that fail on the correct design: dropping those failing tests, raw Terra averages {t_part:.1f}% vs NEX {over2}%. Most of these 40 hidden bugs are easy for random tests to catch, so high scores here are expected; the harder hard_ab bug sets are not built yet. NEX took about 8 minutes for all 16.</p>
</main></body></html>'''
(D / "nex_vs_baselines.html").write_text(page)
print("wrote", D / "nex_vs_baselines.html", over, round(terra_avg,1), wins)
