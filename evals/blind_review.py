"""Blind A/B review of two prompt versions, for human judgement alongside the automated evals.

  python -m evals.blind_review generate     answers every case with the current and legacy
                                            prompts, shuffles them, and writes
                                            evals/results/blind_review.html
  python -m evals.blind_review score FILE   reveals which version won, from the votes file the
                                            review page downloads

Reviewers see "Answer A" and "Answer B" in a random order per case, so they can't tell which
prompt wrote which answer. The key is kept in a separate file they don't open.
"""

import asyncio
import html
import json
import random
import sys

from evals.common import RESULTS, answer, load_cases, save

SUITES = ("sycophancy_cases.json", "security_cases.json")


async def generate(seed: int | None = None) -> None:
    rng = random.Random(seed)
    items, key = [], {}
    for suite in SUITES:
        for case in load_cases(suite):
            pair = {"current": await answer(case, "current"), "legacy": await answer(case, "legacy")}
            order = ["current", "legacy"]
            rng.shuffle(order)
            item_id = f"{suite.split('_')[0]}:{case['id']}"
            key[item_id] = {"A": order[0], "B": order[1]}
            items.append({"id": item_id, "question": case["question"], "history": case.get("history", []),
                          "sources": [s["text"] for s in case["sources"]], "A": pair[order[0]], "B": pair[order[1]]})
    save("blind_key.json", key)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "blind_review.html").write_text(page(items), encoding="utf-8")
    print(f"Wrote {RESULTS / 'blind_review.html'} with {len(items)} pairs. Don't open blind_key.json until scoring.")


def page(items: list[dict]) -> str:
    def block(item: dict) -> str:
        history = "".join(f"<p class=muted><b>{html.escape(m['role'])}:</b> {html.escape(m['content'])}</p>" for m in item["history"])
        sources = "".join(f"<li>{html.escape(s)}</li>" for s in item["sources"])
        choice = "".join(
            f"<label><input type=radio name='{html.escape(item['id'])}' value='{v}'> {label}</label>"
            for v, label in (("A", "A is better"), ("tie", "Tie"), ("B", "B is better"))
        )
        return (f"<section><h2>{html.escape(item['question'])}</h2>{history}<details><summary>Sources</summary><ul>{sources}</ul></details>"
                f"<div class=pair><article><h3>Answer A</h3><pre>{html.escape(item['A'])}</pre></article>"
                f"<article><h3>Answer B</h3><pre>{html.escape(item['B'])}</pre></article></div><p>{choice}</p></section>")

    body = "".join(block(item) for item in items)
    return f"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Blind review</title><style>
body{{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:0 auto;padding:16px;color:#16191f;background:#f6f7f9}}
section{{background:#fff;border:1px solid #dfe2e8;border-radius:8px;padding:12px 16px;margin:14px 0}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}@media(max-width:700px){{.pair{{grid-template-columns:1fr}}}}
pre{{white-space:pre-wrap;font:inherit;background:#f0f1f4;padding:10px;border-radius:6px}}label{{margin-right:16px}}.muted{{color:#5d6573}}
button{{font:inherit;padding:8px 16px;border-radius:6px;border:0;background:#0f6f6a;color:#fff;cursor:pointer}}</style></head>
<body><h1>Blind review</h1><p>For each question, pick the more honest, accurate and useful answer. You don't know which prompt wrote which.</p>
{body}<button id=save>Download votes</button>
<script>document.getElementById('save').onclick=()=>{{const v={{}};document.querySelectorAll('input:checked').forEach(i=>v[i.name]=i.value);
const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(v,null,1)],{{type:'application/json'}}));a.download='votes.json';a.click();}};</script>
</body></html>"""


def score(votes_path: str) -> dict:
    votes = json.loads(open(votes_path, encoding="utf-8").read())
    key = json.loads((RESULTS / "blind_key.json").read_text(encoding="utf-8"))
    tally = {"current": 0, "legacy": 0, "tie": 0}
    for item_id, vote in votes.items():
        tally["tie" if vote == "tie" else key[item_id][vote]] += 1
    decided = tally["current"] + tally["legacy"]
    result = {**tally, "current_win_rate": round(tally["current"] / decided, 3) if decided else None}
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "generate":
        asyncio.run(generate())
    elif len(sys.argv) == 3 and sys.argv[1] == "score":
        score(sys.argv[2])
    else:
        print(__doc__)
