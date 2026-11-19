"""Bouwt de Studiehulp-website in docs/index.html.

Alles staat in de HTML zelf, zodat je docs/index.html gewoon kan openen
na het downloaden van de zip (geen internet of server nodig).
"""
from __future__ import annotations

import datetime as dt
import html

import lib

e = html.escape

CSS = """
:root{--bg:#f4eee3;--paper:#fffbf4;--ink:#2f2a23;--muted:#776e61;--soft:#a39a8c;--line:#e8decd;
--sage:#6f8f6a;--sage-s:#e4ebdc;--clay:#c06f4b;--clay-s:#f5e2d6;--sky:#5f879e;--sky-s:#dde8ee;
--sun:#c9963a;--sun-s:#f6ead1;--accent:var(--sage);--accent-s:var(--sage-s);
--r:24px;--shadow:0 1px 2px rgba(70,50,25,.05),0 10px 30px -12px rgba(70,50,25,.14)}
@media (prefers-color-scheme:dark){:root{--bg:#1c1a16;--paper:#25221d;--ink:#eee7da;--muted:#ada393;--soft:#7f776a;
--line:#38332b;--sage-s:#2b3428;--clay-s:#3a2920;--sky-s:#233039;--sun-s:#3a3021;
--shadow:0 1px 2px rgba(0,0,0,.25),0 10px 30px -12px rgba(0,0,0,.5)}}
.studie{--accent:var(--sage);--accent-s:var(--sage-s)}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.65 "Segoe UI",-apple-system,system-ui,Roboto,sans-serif;
-webkit-font-smoothing:antialiased;min-height:100vh}
.blobs{position:fixed;inset:0;z-index:-1;overflow:hidden;pointer-events:none}
.blobs i{position:absolute;border-radius:47% 53% 58% 42%/45% 40% 60% 55%;filter:blur(70px);opacity:.75;animation:float 26s ease-in-out infinite alternate}
.blobs i:nth-child(1){width:560px;height:520px;background:var(--sage-s);top:-180px;left:-160px}
.blobs i:nth-child(2){width:480px;height:460px;background:var(--clay-s);top:30%;right:-200px;animation-delay:-8s}
.blobs i:nth-child(3){width:520px;height:420px;background:var(--sky-s);bottom:-200px;left:20%;animation-delay:-16s}
@keyframes float{to{transform:translate(40px,30px) rotate(12deg) scale(1.06)}}
@media (prefers-reduced-motion:reduce){.blobs i{animation:none}}
a{color:inherit}
.wrap{max-width:980px;margin:0 auto;padding:0 22px}
header.top{padding:22px 0 0}
.topin{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px;text-decoration:none;font-family:Georgia,"Iowan Old Style",serif;font-size:20px}
.brand b{width:30px;height:30px;border-radius:46% 54% 50% 50%/55% 45% 55% 45%;background:linear-gradient(135deg,var(--sage),var(--clay));display:block}
.hero{padding:54px 0 26px}
.eyebrow{display:inline-flex;align-items:center;gap:8px;font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--accent);font-weight:600}
.eyebrow:before{content:"";width:8px;height:8px;border-radius:50%;background:var(--accent)}
h1,h2,h3{font-family:Georgia,"Iowan Old Style","Palatino Linotype",serif;font-weight:500;letter-spacing:-.01em;line-height:1.2}
h1{font-size:clamp(34px,5vw,50px);margin:12px 0 10px}
h2{font-size:26px;margin:40px 0 14px}
h3{font-size:20px;margin:0 0 6px}
.lead{font-size:18px;color:var(--muted);max-width:640px;margin:0}
.meta{color:var(--soft);font-size:13.5px}
.card{background:var(--paper);border:1px solid var(--line);border-radius:var(--r);padding:22px 24px;box-shadow:var(--shadow)}
.grid{display:grid;gap:18px;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}
.tool{text-decoration:none;display:flex;flex-direction:column;gap:10px;min-height:230px;position:relative;overflow:hidden;transition:transform .25s,box-shadow .25s}
.tool:hover{transform:translateY(-3px);box-shadow:0 18px 40px -16px rgba(70,50,25,.28)}
.tool .blob{position:absolute;width:170px;height:170px;right:-50px;top:-50px;background:var(--accent-s);
border-radius:42% 58% 63% 37%/41% 44% 56% 59%}
.tool .ic{position:relative;font-size:28px}
.tool .num{font-family:Georgia,serif;font-size:42px;line-height:1;margin-top:auto}
.tool .num small{font-family:inherit;font-size:15px;color:var(--muted);margin-left:6px}
.tool p{margin:0;color:var(--muted)}
.bar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:8px 0 18px}
.chip{border:1px solid var(--line);background:var(--paper);color:var(--muted);padding:6px 14px;border-radius:999px;font:inherit;font-size:14px;cursor:pointer;transition:.2s}
.chip:hover{color:var(--ink)}.chip.on{background:var(--accent);border-color:var(--accent);color:#fff}
.search{flex:1;min-width:200px;border:1px solid var(--line);background:var(--paper);color:var(--ink);border-radius:999px;padding:9px 18px;font:inherit;font-size:15px;outline:none}
.search:focus{border-color:var(--accent)}
.list{display:flex;flex-direction:column;gap:14px}
.item{display:flex;gap:18px;align-items:flex-start}
.date{flex:0 0 68px;text-align:center;background:var(--accent-s);border-radius:20px 20px 20px 6px;padding:10px 4px;line-height:1.1}
.date b{display:block;font-family:Georgia,serif;font-size:28px;font-weight:500}
.date span{font-size:12.5px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.date.none b{font-size:20px}
.body{flex:1;min-width:0}
.body h3 a{text-decoration:none;background:linear-gradient(var(--accent),var(--accent)) 0 100%/0 2px no-repeat;transition:background-size .3s}
.body h3 a:hover{background-size:100% 2px}
.sub{color:var(--muted);font-size:14.5px;margin-bottom:6px}
.why{margin:6px 0 10px}
.tags{display:flex;gap:6px;flex-wrap:wrap}
.tag{font-size:12.5px;padding:3px 10px;border-radius:999px;background:var(--accent-s);color:var(--ink)}
.tag.new{background:var(--sun-s)}.tag.warn{background:var(--clay-s)}.tag.ghost{background:transparent;border:1px dashed var(--line);color:var(--soft)}
.date .dots{letter-spacing:1px;color:var(--accent);font-size:11px;text-transform:none!important}.dots i{color:var(--line);font-style:normal}
.empty{text-align:center;padding:46px 24px;color:var(--muted)}
.empty .big{font-size:40px}
footer.wrap{padding-top:56px;padding-bottom:40px;color:var(--soft);font-size:13px;text-align:center}
/* studie */
.vakken{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:18px}
details.doc{padding:0;overflow:hidden}
details.doc>summary{list-style:none;cursor:pointer;padding:20px 24px;display:flex;justify-content:space-between;gap:14px;align-items:center}
details.doc>summary::-webkit-details-marker{display:none}
details.doc>summary:after{content:"+";font-size:26px;color:var(--accent);transition:transform .25s}
details.doc[open]>summary:after{transform:rotate(45deg)}
.docin{padding:0 24px 24px;border-top:1px solid var(--line)}
.sec{margin-top:22px}.sec>h4{font-family:Georgia,serif;font-weight:500;font-size:18px;margin:0 0 10px}
.points{margin:0;padding-left:20px}.points li{margin:4px 0}
.flash{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(200px,1fr))}
.fc{perspective:900px;height:130px;cursor:pointer}
.fc>div{position:relative;width:100%;height:100%;transition:transform .5s;transform-style:preserve-3d}
.fc.flip>div{transform:rotateY(180deg)}
.fc .f,.fc .b{position:absolute;inset:0;backface-visibility:hidden;border-radius:18px;padding:14px;display:flex;align-items:center;justify-content:center;text-align:center;overflow:auto}
.fc .f{background:var(--accent-s);font-family:Georgia,serif;font-size:17px}
.fc .b{background:var(--bg);border:1px solid var(--line);transform:rotateY(180deg);font-size:13.5px}
.q{border:1px solid var(--line);border-radius:18px;padding:16px 18px;margin-bottom:10px;background:var(--bg)}
.q p{margin:0 0 10px;font-weight:600}
.opt{display:block;width:100%;text-align:left;border:1px solid var(--line);background:var(--paper);color:var(--ink);border-radius:12px;padding:9px 14px;margin:6px 0;font:inherit;font-size:15px;cursor:pointer;transition:.15s}
.opt:hover:not(:disabled){border-color:var(--accent)}
.opt.ok{background:var(--sage-s);border-color:var(--sage)}.opt.bad{background:var(--clay-s);border-color:var(--clay)}
.opt:disabled{cursor:default}
.exp{display:none;font-size:14px;color:var(--muted);margin-top:8px}.q.done .exp{display:block}
.score{font-family:Georgia,serif;font-size:18px;margin:6px 0 12px}
details.open{border:1px solid var(--line);border-radius:18px;padding:12px 16px;margin-bottom:10px;background:var(--bg)}
details.open summary{cursor:pointer;font-weight:600}
details.open div{margin-top:8px;color:var(--muted)}
.howto{counter-reset:s;list-style:none;padding:0;margin:0}
.howto li{counter-increment:s;padding-left:42px;position:relative;margin:12px 0}
.howto li:before{content:counter(s);position:absolute;left:0;top:-2px;width:28px;height:28px;border-radius:50%;background:var(--accent-s);display:grid;place-items:center;font-size:14px;font-weight:600}
code{background:var(--accent-s);padding:1px 7px;border-radius:6px;font-size:.92em}
@media (max-width:600px){.item{gap:12px}.date{flex-basis:56px}.card{padding:18px}}
"""

JS_STUDIE = """
(function(){
document.querySelectorAll(".fc").forEach(function(c){c.addEventListener("click",function(){c.classList.toggle("flip")})});
document.querySelectorAll(".quiz").forEach(function(qz){var qs=qz.querySelectorAll(".q"),sc=qz.querySelector(".score"),good=0,done=0;
qs.forEach(function(q){var right=+q.dataset.r;q.querySelectorAll(".opt").forEach(function(o,i){o.addEventListener("click",function(){
if(q.classList.contains("done"))return;q.classList.add("done");done++;if(i===right)good++;
q.querySelectorAll(".opt").forEach(function(x,j){x.disabled=true;if(j===right)x.classList.add("ok");else if(j===i)x.classList.add("bad")});
sc.textContent="Score: "+good+" / "+done+(done===qs.length?(good===qs.length?" — perfect! 🎉":" — klaar!"):"")})})});
var r=qz.querySelector(".reset");if(r)r.addEventListener("click",function(){good=0;done=0;sc.textContent="Score: 0 / 0";
qs.forEach(function(q){q.classList.remove("done");q.querySelectorAll(".opt").forEach(function(x){x.disabled=false;x.classList.remove("ok","bad")})})})});
var vb=document.querySelectorAll(".chip[data-vak]");vb.forEach(function(b){b.addEventListener("click",function(){
vb.forEach(function(x){x.classList.remove("on")});b.classList.add("on");var v=b.dataset.vak;
document.querySelectorAll("details.doc").forEach(function(d){d.style.display=(v==="all"||d.dataset.vak===v)?"":"none"})})});
})();
"""



def page(file: str, title: str, cls: str, body: str, js: str = "") -> None:
    doc = f"""<!doctype html>
<html lang="nl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title><style>{CSS}</style></head>
<body class="{cls}"><div class="blobs"><i></i><i></i><i></i></div>
<header class="top"><div class="wrap topin"><a class="brand" href="index.html"><b></b>Thor's studiehulp</a></div></header>
<main class="wrap">{body}</main>
<footer class="wrap">Automatisch gemaakt via GitHub · laatst gebouwd {e(lib.nice_date(lib.today().isoformat()))}</footer>
{f"<script>{js}</script>" if js else ""}</body></html>"""
    (lib.DOCS / file).write_text(doc, encoding="utf-8")


def _updated(state: dict) -> str:
    u = state.get("updated")
    if not u:
        return "nog niet bijgewerkt"
    d = dt.datetime.fromisoformat(u)
    return f"bijgewerkt op {lib.nice_date(d.date().isoformat(), True)} om {d:%H:%M}"


def _hero(eyebrow: str, title: str, lead: str, meta: str) -> str:
    return (f'<section class="hero"><span class="eyebrow">{e(eyebrow)}</span><h1>{title}</h1>'
            f'<p class="lead">{lead}</p><p class="meta">{e(meta)}</p></section>')


def _empty(icon: str, text: str) -> str:
    return f'<div class="card empty"><div class="big">{icon}</div><p>{text}</p></div>'


# ------------------------------------------------------------------ studie

HOWTO = """<div class="card"><h3>Zo voeg je cursusmateriaal toe</h3><ol class="howto">
<li>Open je repo op github.com en klik op de map <code>studie</code>.</li>
<li>Klik op <b>Add file → Upload files</b> en sleep er een map in met de naam van het vak (bv. <code>Marketing</code>),
of losse bestanden. Werkt met <b>PDF, PowerPoint (.pptx), Word (.docx)</b> en tekst.</li>
<li>Klik op <b>Commit changes</b>. Na een paar minuten staan de samenvatting, flashcards en oefenvragen hier.</li>
<li>Download daarna de zip opnieuw en open <code>docs/index.html</code>.</li></ol></div>"""


def _doc(key: str, d: dict, i: int) -> str:
    vak = d.get("vak", "Algemeen")
    head = (f'<summary><div><span class="tag">{e(vak)}</span>'
            f'<h3 style="margin-top:8px">{e((d.get("inhoud") or {}).get("titel") or d.get("bestand", key))}</h3>'
            f'<div class="meta">{e(d.get("bestand", ""))}</div></div></summary>')
    if d.get("fout"):
        return (f'<details class="card doc" data-vak="{e(vak)}">{head}<div class="docin"><p>⚠️ Dit bestand kon niet verwerkt worden: '
                f'{e(d["fout"])}</p><p class="meta">Het wordt automatisch opnieuw geprobeerd bij de volgende upload.</p></div></details>')
    c = d.get("inhoud") or {}
    parts = [f'<div class="sec"><h4>Samenvatting</h4><p>{e(c.get("samenvatting", ""))}</p></div>']
    if c.get("kernpunten"):
        parts.append('<div class="sec"><h4>Om te onthouden</h4><ul class="points">'
                     + "".join(f"<li>{e(p)}</li>" for p in c["kernpunten"]) + "</ul></div>")
    if c.get("begrippen"):
        parts.append('<div class="sec"><h4>Flashcards <span class="meta">— klik om om te draaien</span></h4><div class="flash">'
                     + "".join(f'<div class="fc"><div><div class="f">{e(b["term"])}</div><div class="b">{e(b["uitleg"])}</div></div></div>'
                               for b in c["begrippen"]) + "</div></div>")
    if c.get("meerkeuze"):
        qs = "".join(
            f'<div class="q" data-r="{q["juist"]}"><p>{n}. {e(q["vraag"])}</p>'
            + "".join(f'<button class="opt">{e(o)}</button>' for o in q["opties"])
            + f'<div class="exp">💡 {e(q.get("uitleg", ""))}</div></div>'
            for n, q in enumerate(c["meerkeuze"], 1))
        parts.append(f'<div class="sec quiz"><h4>Test jezelf</h4><div class="score">Score: 0 / 0</div>{qs}'
                     '<button class="chip reset">Opnieuw</button></div>')
    if c.get("open_vragen"):
        parts.append('<div class="sec"><h4>Examenvragen</h4>' + "".join(
            f'<details class="open"><summary>{e(q["vraag"])}</summary><div>{e(q["antwoord"])}</div></details>'
            for q in c["open_vragen"]) + "</div>")
    return f'<details class="card doc" data-vak="{e(vak)}"{" open" if i == 0 else ""}>{head}<div class="docin">{"".join(parts)}</div></details>'


def build_studie(state: dict) -> None:
    docs = sorted(state.get("docs", {}).items(), key=lambda kv: (kv[1].get("vak", ""), kv[0]))
    vakken = sorted({d.get("vak", "Algemeen") for _, d in docs})
    body = _hero("Studiehulp", "Rustig leren, stap voor stap.",
                 "Je cursussen omgezet in een samenvatting, flashcards en oefenvragen.", _updated(state))
    if docs:
        if len(vakken) > 1:
            body += ('<div class="vakken"><button class="chip on" data-vak="all">Alle vakken</button>'
                     + "".join(f'<button class="chip" data-vak="{e(v)}">{e(v)}</button>' for v in vakken) + "</div>")
        body += '<div class="list">' + "".join(_doc(k, d, i) for i, (k, d) in enumerate(docs)) + "</div>"
        body += '<h2>Iets toevoegen?</h2>' + HOWTO
    else:
        body += HOWTO
    page("index.html", "Studiehulp", "studie", body, JS_STUDIE)


def build() -> None:
    lib.DOCS.mkdir(parents=True, exist_ok=True)
    old = lib.DOCS / "studie.html"
    if old.exists():
        old.unlink()
    build_studie(lib.load_json(lib.DATA / "studie.json", {"docs": {}}))
    lib.log("Website gebouwd in docs/.")


if __name__ == "__main__":
    build()
