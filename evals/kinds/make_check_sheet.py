"""A tick-box page for checking notice kinds by hand: 50 held-out notices, drawn at random with a fixed seed, shown
blind (neither the classifier's kind nor the language model's), one choice each. Answers save to kinds_checks.json,
which apply_checks.py (below, `score`) turns into a hand-checked accuracy for both. Kept out of the public copy.

    uv run python evals/kinds/make_check_sheet.py            # writes CHECK_KINDS.html
    uv run python evals/kinds/make_check_sheet.py score <kinds_checks.json>
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
N, SEED = 50, 20261024

HELP = {
    "road closure": "a road, lane or bridge closed to traffic, for a time or for good",
    "parking or waiting restriction": "no waiting, no loading, parking places, permit zones, yellow lines",
    "speed limit": "a new or changed speed limit",
    "one way or turning restriction": "one-way streets, banned turns, bus lanes, no entry",
    "footpath or bridleway": "a footpath, bridleway or right of way created, moved or closed",
    "planning application": "a proposal that has been applied for and can be commented on",
    "planning permission or order": "a decision, permission or order already made",
    "environmental permit": "permits for waste, emissions, pollution or clean air",
    "water or drainage": "water abstraction, discharge, sewers, drainage, water supply",
    "tree or forestry": "felling, tree preservation, forestry or plant health",
    "electricity or energy": "power lines, generating stations, wind or solar farms, pipelines",
    "other": "none of the above fits",
}


def sample() -> list[dict]:
    notices = {n["id"]: n for n in map(json.loads, (HERE / "notices.jsonl").read_text().splitlines())}
    held = sorted(i for i in json.loads((HERE / "split.json").read_text())["held_out"] if i in notices)
    picked = random.Random(SEED).sample(held, N)
    return [{"id": i, "title": notices[i]["title"], "text": " ".join((notices[i]["text"] or "").split()[:220]),
             "link": f"https://www.thegazette.co.uk/notice/{i}"} for i in picked]


def write() -> None:
    from nearby_notices.extract import KINDS
    items = sample()
    kinds = [{"k": k, "help": HELP[k]} for k in KINDS]
    page = PAGE.replace("__DATA__", json.dumps(items).replace("</", "<\\/")).replace("__KINDS__", json.dumps(kinds))
    (HERE / "CHECK_KINDS.html").write_text(page)
    print(f"wrote {HERE / 'CHECK_KINDS.html'}: {len(items)} notices")


def score(path: str) -> None:
    from nearby_notices import kinds as km
    answers = json.loads(Path(path).read_text())["answers"]
    notices = {n["id"]: n for n in map(json.loads, (HERE / "notices.jsonl").read_text().splitlines())}
    labels = {x["id"]: x["kind"] for x in map(json.loads, (HERE / "labels.jsonl").read_text().splitlines())}
    ids = [i for i in answers if answers[i]]
    pred = dict(zip(ids, km.predict([notices[i] for i in ids])))
    m = sum(pred[i] == answers[i] for i in ids)
    llm = sum(labels.get(i) == answers[i] for i in ids)
    sys.path.insert(0, str(ROOT / "evals"))
    from stats import wilson
    lo, hi = wilson(m, len(ids))
    llo, lhi = wilson(llm, len(ids))
    out = [f"# Notice kinds: checked by hand ({len(ids)} held-out notices, chosen at random, judged blind)", "",
           "| | Agrees with the hand check | 95% Wilson interval |", "|---|---|---|",
           f"| The classifier | {m} of {len(ids)} ({m / len(ids):.0%}) | {lo:.0%} to {hi:.0%} |",
           f"| The language model's label (its training data) | {llm} of {len(ids)} ({llm / len(ids):.0%}) | {llo:.0%} to {lhi:.0%} |", "",
           "Disagreements:", ""]
    out += [f"- {i}: hand {answers[i]}; classifier {pred[i]}; language model {labels.get(i)}" for i in ids if pred[i] != answers[i] or labels.get(i) != answers[i]]
    (HERE / "HAND_CHECK.md").write_text("\n".join(out) + "\n")
    print("\n".join(out[:7]))


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Check the kind of each notice</title>
<style>
body{font:17px/1.5 system-ui,sans-serif;margin:0;background:#f4f6f7;color:#14232b}
.wrap{max-width:860px;margin:0 auto;padding:1rem 1.2rem 6rem}
h1{font-size:1.5rem;margin:.5rem 0} .how{background:#fff;border:1px solid #cfd8dc;border-radius:10px;padding:1rem 1.2rem}
.how li{margin:.3rem 0} .bar{position:sticky;top:0;background:#14232b;color:#fff;padding:.6rem 1.2rem;display:flex;gap:.8rem;align-items:center;flex-wrap:wrap;z-index:2}
.bar button{font:inherit;font-weight:700;border:0;border-radius:8px;padding:.5rem .9rem;cursor:pointer} .primary{background:#3fb37f;color:#05230f}
.card{background:#fff;border:1px solid #cfd8dc;border-radius:10px;padding:1rem 1.2rem;margin:1rem 0} .card.done{border-left:8px solid #3fb37f}
.num{font-weight:700;color:#5b6b73} .title{font-size:1.15rem;font-weight:700;margin:.2rem 0}
.text{white-space:pre-wrap;background:#f7f9fa;border-radius:8px;padding:.7rem;max-height:14rem;overflow:auto;font-size:.95rem}
.kinds{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:.4rem;margin-top:.7rem}
.kinds label{display:block;border:1px solid #cfd8dc;border-radius:8px;padding:.45rem .6rem;cursor:pointer}
.kinds label:has(input:checked){background:#e3f5ec;border-color:#3fb37f} .kinds small{display:block;color:#5b6b73}
</style></head><body>
<div class="bar"><span id="count">0 of 50 done</span><button id="next">Next unchecked</button><button id="save" class="primary">Save answers</button></div>
<div class="wrap">
<h1>Check the kind of each notice</h1>
<div class="how"><ol>
<li>Read each notice (the start of it is enough; the link opens the full notice).</li>
<li>Click the ONE kind that fits best. If two fit, pick the one about what is changing. If none fits, pick "other".</li>
<li>Your answers are kept in this browser as you go, so you can stop and come back.</li>
<li>When all 50 are done, press <b>Save answers</b>. A file called <b>kinds_checks.json</b> goes to your Downloads folder.</li>
<li>Then tell Claude: <b>kinds saved</b>.</li>
</ol><p>About 15 minutes. You are not shown what the computer said, on purpose: your answer is the check.</p></div>
<div id="list"></div></div>
<script>
var items = __DATA__, kinds = __KINDS__, KEY = 'nn-kinds-checks-v1', answers = {};
try { answers = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function count(){var n=items.filter(function(x){return answers[x.id];}).length;document.getElementById('count').textContent=n+' of '+items.length+' done';}
var list=document.getElementById('list');
items.forEach(function(x,i){
  var d=document.createElement('div');d.className='card'+(answers[x.id]?' done':'');d.id='c'+x.id;
  d.innerHTML='<div class="num">Notice '+(i+1)+' of '+items.length+'</div><div class="title">'+esc(x.title)+'</div>'+
    '<div class="text">'+esc(x.text)+'</div><p><a href="'+x.link+'" target="_blank" rel="noopener">Open the full notice</a></p><div class="kinds">'+
    kinds.map(function(k){return '<label><input type="radio" name="k'+x.id+'" value="'+esc(k.k)+'"'+(answers[x.id]===k.k?' checked':'')+'> <b>'+esc(k.k)+'</b><small>'+esc(k.help)+'</small></label>';}).join('')+'</div>';
  d.addEventListener('change',function(e){answers[x.id]=e.target.value;d.classList.add('done');try{localStorage.setItem(KEY,JSON.stringify(answers));}catch(err){}count();});
  list.appendChild(d);
});
count();
document.getElementById('next').onclick=function(){var x=items.filter(function(y){return !answers[y.id];})[0];if(x){document.getElementById('c'+x.id).scrollIntoView({behavior:'smooth'});}};
document.getElementById('save').onclick=function(){
  var blob=new Blob([JSON.stringify({saved:new Date().toISOString(),answers:answers},null,1)],{type:'application/json'});
  var a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='kinds_checks.json';document.body.appendChild(a);a.click();a.remove();
};
</script></body></html>"""

if __name__ == "__main__":
    score(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[1] == "score" else write()
