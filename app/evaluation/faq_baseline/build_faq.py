import html
import json
from pathlib import Path

d = Path(__file__).parent
faq = json.loads((d / "faq.json").read_text(encoding="utf-8"))
cats = list(dict.fromkeys(e["category"] for e in faq))
items = "".join(
    f'<section class="a" data-cat="{html.escape(e["category"])}" id="q{i}" hidden><h3>{html.escape(e["question"])}</h3>'
    f'<p>{html.escape(e["answer"])}</p><p class="s">Sources: '
    + ", ".join(
        f'<a href="{s["url"]}">{html.escape(s["title"])}</a>' for s in e["sources"]
    )
    + "</p></section>"
    for i, e in enumerate(faq)
)
menu = "".join(
    f"<details><summary>{html.escape(c)}</summary><ul>"
    + "".join(
        f'<li><a href="#q{i}" data-q="q{i}">{html.escape(e["question"])}</a></li>'
        for i, e in enumerate(faq)
        if e["category"] == c
    )
    + "</ul></details>"
    for c in cats
)
page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dubai business setup FAQ (static baseline)</title>
<style>body{{font:16px/1.5 system-ui;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#241d2b}}h1{{color:#5f466c}}
summary{{font-weight:600;cursor:pointer;margin:.6rem 0}}.s{{color:#6a6173;font-size:.9rem}}a{{color:#5f466c}}
.a{{border-left:4px solid #5f466c;padding-left:1rem;margin:1.5rem 0}}</style>
<h1>Dubai business setup: 10 common questions</h1>
<p>A fixed decision tree. It answers these 10 questions and nothing else. Each answer cites an official source.</p>
{menu}<div id="out"></div>{items}
<script>document.querySelectorAll('[data-q]').forEach(a=>a.onclick=e=>{{e.preventDefault();
document.querySelectorAll('.a').forEach(s=>s.hidden=true);document.getElementById(a.dataset.q).hidden=false}})</script></html>"""
(d / "index.html").write_text(page, encoding="utf-8")
print("wrote", d / "index.html")
