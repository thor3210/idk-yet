#!/usr/bin/env python3
"""Weekly innovation digest.

1. Haalt artikels van de laatste X dagen op uit RSS-feeds en Google News.
2. Laat Gemini (gratis tier) de belangrijkste kiezen en kort samenvatten.
3. Bouwt een statische website in docs/ (voor GitHub Pages), met archief.

Lukt de AI-stap niet, dan wordt toch een digest gemaakt op basis van zoekwoorden,
zodat de site nooit leeg blijft.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config"
DOCS = ROOT / "docs"
ARCHIVE = DOCS / "archive"
DATA = DOCS / "data"
TZ = ZoneInfo("Europe/Brussels")
UA = "Mozilla/5.0 (compatible; WeeklyDigestBot/1.0)"

MONTHS_NL = ["januari", "februari", "maart", "april", "mei", "juni", "juli",
             "augustus", "september", "oktober", "november", "december"]


def log(msg: str) -> None:
    print(msg, flush=True)


def load_settings() -> dict:
    return json.loads((CONFIG / "settings.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- planning

def should_run(now: dt.datetime) -> bool:
    """GitHub start om 4u én 5u UTC. Zo is het altijd 6u in Brussel,
    zomer- of wintertijd. De run die te vroeg is, stopt hier gewoon."""
    if os.environ.get("FORCE") == "1":
        return True
    if now.weekday() != 0:
        log("Geen maandag in Brussel, stop.")
        return False
    if now.hour < 6:
        log(f"Het is pas {now:%H:%M} in Brussel, de volgende run doet het werk.")
        return False
    if (DATA / f"{now:%Y-%m-%d}.json").exists():
        log("Digest van vandaag bestaat al, stop.")
        return False
    return True


# ---------------------------------------------------------------- feeds

def parse_feeds_file() -> list[tuple[str, str]]:
    feeds = []
    for raw in (CONFIG / "feeds.txt").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("news:"):
            q = line[5:].strip()
            url = ("https://news.google.com/rss/search?q="
                   + urllib.parse.quote(f"{q} when:7d")
                   + "&hl=en-US&gl=US&ceid=US:en")
            feeds.append((f"Google News: {q}", url))
        elif "|" in line:
            name, url = (p.strip() for p in line.split("|", 1))
            feeds.append((name, url))
    return feeds


def clean_text(s: str, limit: int = 280) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] + ("…" if len(s) > limit else "")


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", t.lower())[:80]


def fetch_articles(settings: dict, now: dt.datetime) -> list[dict]:
    cutoff = now - dt.timedelta(days=settings["days_back"])
    seen, articles = set(), []
    for name, url in parse_feeds_file():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                feed = feedparser.parse(r.read())
        except Exception as e:  # noqa: BLE001
            log(f"  ! {name}: {e}")
            continue
        count = 0
        for e in feed.entries:
            t = e.get("published_parsed") or e.get("updated_parsed")
            if not t:
                continue
            published = dt.datetime(*t[:6], tzinfo=dt.timezone.utc).astimezone(TZ)
            if published < cutoff:
                continue
            title = clean_text(e.get("title", ""), 200)
            source = name
            if name.startswith("Google News") and e.get("source"):
                source = e.source.get("title", name)
                title = re.sub(r"\s+-\s+[^-]+$", "", title)  # " - Bron" weghalen
            key = norm_title(title)
            if not title or key in seen:
                continue
            seen.add(key)
            articles.append({
                "title": title,
                "url": e.get("link", ""),
                "source": source,
                "feed": name,
                "published": published.isoformat(),
                "snippet": clean_text(e.get("summary", "")),
            })
            count += 1
        log(f"  {name}: {count} artikels")
    articles.sort(key=lambda a: a["published"], reverse=True)
    return articles


def preselect(articles: list[dict], settings: dict) -> list[dict]:
    """Houd de lijst klein genoeg voor de gratis AI. Gerichte zoekopdrachten
    krijgen voorrang, daarna artikels met de meeste zoekwoorden."""
    kws = [k.lower() for k in settings["fallback_keywords"]]

    def score(a: dict) -> float:
        text = f"{a['title']} {a['snippet']}".lower()
        s = sum(1 for k in kws if k.lower() in text)
        if a["feed"].startswith("Google News"):
            s += 2
        return s

    ranked = sorted(articles, key=score, reverse=True)
    return ranked[: settings["max_candidates"]]


# ---------------------------------------------------------------- Gemini

def build_prompt(cands: list[dict], settings: dict) -> str:
    base = (CONFIG / "prompt.md").read_text(encoding="utf-8").strip()
    lines = [f"[{i}] {a['title']} ({a['source']}, {a['published'][:10]}) — {a['snippet']}"
             for i, a in enumerate(cands)]
    cats = ", ".join(f'"{c}"' for c in settings["categories"])
    return f"""{base}

Kies maximaal {settings['max_items']} artikels uit de lijst.
Schrijf elke tekst in DRIE talen: Nederlands (nl), Frans (fr) en Engels (en).
Zelfde inhoud, natuurlijke vertaling, kort en simpel.

Antwoord ALLEEN met JSON in dit formaat:
{{
  "tldr": {{"nl": "2 à 3 korte zinnen: wat is deze week het belangrijkste?", "fr": "...", "en": "..."}},
  "items": [
    {{
      "id": <nummer uit de lijst>,
      "category": <een van: {cats}>,
      "headline": {{"nl": "korte, duidelijke titel", "fr": "...", "en": "..."}},
      "summary": {{"nl": "1 à 2 zinnen: wat is er gebeurd?", "fr": "...", "en": "..."}},
      "why": {{"nl": "1 zin: waarom is dit relevant voor Euroconsumers?", "fr": "...", "en": "..."}},
      "priority": <1 = must read, 2 = interessant>
    }}
  ]
}}

ARTIKELS:
""" + "\n".join(lines)


def call_gemini(prompt: str, settings: dict) -> dict | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        log("Geen GEMINI_API_KEY gevonden, ik gebruik de reservemethode.")
        return None
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
    }).encode()
    for model in settings["models"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, data=body, method="POST", headers={
                    "Content-Type": "application/json", "x-goog-api-key": key})
                with urllib.request.urlopen(req, timeout=180) as r:
                    data = json.loads(r.read())
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
                result = json.loads(text)
                log(f"AI-selectie gelukt met {model}.")
                result["model"] = model
                return result
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="ignore")[:300]
                log(f"  ! {model} HTTP {e.code}: {detail}")
                if e.code in (429, 500, 503) and attempt < 2:
                    time.sleep(20 * (attempt + 1))
                    continue
                break  # ander probleem (bv. model bestaat niet) -> volgend model
            except Exception as e:  # noqa: BLE001
                log(f"  ! {model}: {e}")
                break
    return None


def build_items(ai: dict | None, cands: list[dict], settings: dict) -> dict:
    cats = settings["categories"]
    items = []
    if ai:
        for it in ai.get("items", []):
            try:
                a = cands[int(it["id"])]
            except (KeyError, ValueError, IndexError, TypeError):
                continue  # AI verzon een nummer -> negeren
            cat = it.get("category") if it.get("category") in cats else cats[-1]
            items.append({
                "category": cat,
                "headline": tri(it.get("headline"), a["title"]),
                "summary": tri(it.get("summary")),
                "why": tri(it.get("why")),
                "priority": 1 if str(it.get("priority")) == "1" else 2,
                "url": a["url"], "source": a["source"], "published": a["published"],
                "original_title": a["title"],
            })
    if items:
        return {"tldr": tri(ai.get("tldr")), "items": items[: settings["max_items"]],
                "method": f"AI ({ai.get('model')})"}
    # reservemethode
    for a in cands[: settings["max_items"]]:
        items.append({"category": "Grote ontwikkelingen", "headline": tri(a["title"]),
                      "summary": tri(a["snippet"]), "why": tri(""), "priority": 2,
                      "url": a["url"], "source": a["source"], "published": a["published"],
                      "original_title": a["title"]})
    return {"tldr": {
                "nl": "Deze week kon de AI-samenvatting niet gemaakt worden. Hieronder de artikels die het best scoren op onze zoekwoorden.",
                "fr": "Le résumé IA n'a pas pu être généré cette semaine. Voici les articles qui correspondent le mieux à nos mots-clés.",
                "en": "The AI summary could not be generated this week. Below are the articles that best match our keywords."},
            "items": items, "method": "zoekwoorden (reserve)"}


# ---------------------------------------------------------------- talen

LANGS = ["nl", "fr", "en"]

MONTHS = {
    "nl": MONTHS_NL,
    "fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
           "août", "septembre", "octobre", "novembre", "décembre"],
    "en": ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"],
}

UI = {
    "week":     {"nl": "Week van", "fr": "Semaine du", "en": "Week of"},
    "subtitle": {"nl": "De belangrijkste ontwikkelingen van de week voor Euroconsumers",
                 "fr": "Les développements les plus importants de la semaine pour Euroconsumers",
                 "en": "The most important developments of the week for Euroconsumers"},
    "tldr":     {"nl": "Deze week in het kort", "fr": "Cette semaine en bref", "en": "This week in short"},
    "why":      {"nl": "Waarom relevant:", "fr": "Pourquoi c'est important :", "en": "Why it matters:"},
    "must":     {"nl": "Must read", "fr": "À lire absolument", "en": "Must read"},
    "archive":  {"nl": "Archief", "fr": "Archives", "en": "Archive"},
    "made":     {"nl": "Automatisch gemaakt op", "fr": "Généré automatiquement le", "en": "Automatically generated on"},
    "chosen":   {"nl": "artikels gekozen uit", "fr": "articles choisis parmi", "en": "articles selected from"},
}

# Vertaling van de categorieën. Nieuwe categorie in settings.json? Zet ze hier ook bij
# (doe je het niet, dan wordt gewoon de Nederlandse naam getoond).
CAT_I18N = {
    "Nieuwe tech & producten": {"fr": "Nouvelles technologies & produits", "en": "New tech & products"},
    "Regelgeving": {"fr": "Réglementation", "en": "Regulation"},
    "Grote ontwikkelingen": {"fr": "Grandes évolutions", "en": "Major developments"},
    "Inspiratie & kansen": {"fr": "Inspiration & opportunités", "en": "Inspiration & opportunities"},
}


def tri(v, fallback: str = "") -> dict:
    """Maak van eender wat een {nl, fr, en}-tekst (ontbreekt een taal: neem NL)."""
    if isinstance(v, dict):
        base = v.get("nl") or v.get("en") or v.get("fr") or fallback
        return {l: (v.get(l) or base) for l in LANGS}
    return {l: (v or fallback) for l in LANGS}


def fmt_date(d: dt.date, lang: str) -> str:
    m = MONTHS[lang][d.month - 1]
    return f"{m} {d.day}, {d.year}" if lang == "en" else f"{d.day} {m} {d.year}"


def nl_date(d: dt.date) -> str:
    return fmt_date(d, "nl")


def T(texts: dict) -> str:
    """Drie <span>s; de site toont alleen de gekozen taal."""
    return "".join(f'<span class="t {l}" lang="{l}">{html.escape(texts.get(l, ""))}</span>' for l in LANGS)


def date_T(d: dt.date) -> str:
    return T({l: fmt_date(d, l) for l in LANGS})


# ---------------------------------------------------------------- website
# Stijl: Euroconsumers-huisstijl (wit, donkerblauw #005A9A, geel #FBB900, ronde vormen).

UI.update({
    "search":   {"nl": "Zoek in alle artikels…", "fr": "Rechercher dans tous les articles…", "en": "Search all articles…"},
    "all":      {"nl": "Alles", "fr": "Tout", "en": "All"},
    "allweeks": {"nl": "Alle weken", "fr": "Toutes les semaines", "en": "All weeks"},
    "mustonly": {"nl": "Alleen must reads", "fr": "Seulement à lire absolument", "en": "Must reads only"},
    "none":     {"nl": "Geen artikels gevonden. Probeer een ander zoekwoord of filter.",
                 "fr": "Aucun article trouvé. Essayez un autre mot-clé ou filtre.",
                 "en": "No articles found. Try another keyword or filter."},
    "count":    {"nl": "artikels", "fr": "articles", "en": "articles"},
    "reset":    {"nl": "Wis filters", "fr": "Effacer les filtres", "en": "Clear filters"},
    "team":     {"nl": "Euroconsumers · Innovatieteam", "fr": "Euroconsumers · Équipe innovation", "en": "Euroconsumers · Innovation team"},
})

CSS = """
:root{--navy:#005a9a;--navy2:#00477a;--ink:#121212;--muted:#4d4d4d;--soft:#696969;--sky:#e6f4ff;--sky2:#e0eeff;
--yellow:#fbb900;--grey:#f5f5f5;--line:#e3e8ee;--card:#fff}
*{box-sizing:border-box}
body{margin:0;background:#fff;color:var(--ink);font:16px/1.55 ProximaNova,"Proxima Nova","Helvetica Neue",Helvetica,Arial,sans-serif}
a{color:var(--navy)}
.t{display:none}html[data-lang="nl"] .t.nl,html[data-lang="fr"] .t.fr,html[data-lang="en"] .t.en{display:inline}
.wrap{max-width:880px;margin:0 auto;padding:0 22px}
/* top bar */
.top{border-bottom:1px solid var(--line);background:#fff;position:sticky;top:0;z-index:5}
.top .wrap{display:flex;align-items:center;justify-content:space-between;height:64px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;color:var(--navy);text-decoration:none;font-size:15px}
.brand i{width:26px;height:26px;border-radius:50%;border:4px solid var(--navy);position:relative;display:inline-block}
.brand i:after{content:"";position:absolute;right:-9px;bottom:-9px;width:14px;height:14px;border-radius:50%;border:4px solid var(--yellow)}
.langs{display:flex;gap:4px;background:var(--grey);border-radius:999px;padding:4px}
.langs button{font:700 12px/1 inherit;font-family:inherit;letter-spacing:.06em;padding:8px 12px;border-radius:999px;border:0;background:transparent;color:var(--soft);cursor:pointer}
html[data-lang="nl"] .langs [data-l="nl"],html[data-lang="fr"] .langs [data-l="fr"],html[data-lang="en"] .langs [data-l="en"]{background:var(--navy);color:#fff}
/* hero */
.hero{position:relative;overflow:hidden;background:linear-gradient(180deg,var(--sky) 0%,#fff 100%);padding:46px 0 34px}
.hero:before,.hero:after{content:"";position:absolute;border-radius:50%;pointer-events:none}
.hero:before{width:260px;height:260px;right:-70px;top:-90px;border:26px solid var(--navy);opacity:.9}
.hero:after{width:120px;height:120px;right:130px;top:90px;border:16px solid var(--yellow)}
.kicker{font-size:13px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--soft)}
.hero h1{font-size:44px;line-height:1.08;margin:8px 0 10px;color:var(--navy);font-weight:800;max-width:560px}
.hero p{margin:0;color:var(--muted);font-size:18px;max-width:560px}
@media(max-width:640px){.hero h1{font-size:34px}.hero:before{width:160px;height:160px;border-width:18px;right:-60px;top:-60px}.hero:after{display:none}}
/* toolbar */
.tools{margin:26px 0 8px;display:grid;gap:12px}
.searchbox{position:relative}
.searchbox input{width:100%;font:inherit;font-size:17px;padding:15px 18px 15px 50px;border:2px solid var(--line);border-radius:999px;background:#fff;color:var(--ink);outline:none;transition:border-color .15s}
.searchbox input:focus{border-color:var(--navy)}
.searchbox svg{position:absolute;left:18px;top:50%;transform:translateY(-50%);width:20px;height:20px;stroke:var(--navy)}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.chip{font:inherit;font-size:14px;font-weight:600;padding:8px 15px;border-radius:999px;border:1.5px solid var(--line);background:#fff;color:var(--ink);cursor:pointer}
.chip:hover{border-color:var(--navy);color:var(--navy)}
.chip.on{background:var(--navy);border-color:var(--navy);color:#fff}
.chip.mustbtn.on{background:var(--yellow);border-color:var(--yellow);color:var(--ink)}
select.chip{appearance:none;padding-right:34px;background:#fff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='8'%3E%3Cpath d='M1 1l5 5 5-5' stroke='%23005a9a' stroke-width='2' fill='none'/%3E%3C/svg%3E") no-repeat right 14px center}
.status{display:flex;justify-content:space-between;align-items:center;font-size:14px;color:var(--soft);min-height:24px}
.status button{font:inherit;font-size:14px;background:none;border:0;color:var(--navy);cursor:pointer;text-decoration:underline;padding:0}
/* content */
.tldr{background:var(--navy);color:#fff;border-radius:18px;padding:20px 24px;margin:18px 0 6px;position:relative;overflow:hidden}
.tldr:after{content:"";position:absolute;right:-30px;bottom:-30px;width:90px;height:90px;border-radius:50%;border:12px solid var(--yellow)}
.tldr b{display:block;font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:var(--yellow);margin-bottom:6px}
.tldr div{font-size:17px;padding-right:60px}
h2{font-size:22px;color:var(--navy);margin:34px 0 14px;display:flex;align-items:center;gap:10px}
h2:before{content:"";width:10px;height:10px;border-radius:50%;background:var(--yellow)}
.item{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 22px;margin-bottom:12px;transition:box-shadow .15s,border-color .15s}
.item:hover{border-color:#c9d6e3;box-shadow:0 6px 18px rgba(0,90,154,.08)}
.item h3{margin:0 0 6px;font-size:19px;line-height:1.3}
.item h3 a{color:var(--ink);text-decoration:none}.item h3 a:hover{color:var(--navy);text-decoration:underline}
.item p{margin:0 0 8px;color:var(--muted)}
.why{background:var(--sky);border-radius:10px;padding:9px 12px;color:var(--ink)!important}.why b{color:var(--navy)}
.meta{font-size:13px;color:var(--soft);display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.tag{font-size:12px;font-weight:700;padding:3px 9px;border-radius:999px;background:var(--grey);color:var(--muted)}
.must{display:inline-block;font-size:11px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;background:var(--yellow);color:var(--ink);border-radius:999px;padding:3px 10px;margin-bottom:8px}
.empty{display:none;text-align:center;padding:40px 10px;color:var(--soft)}
mark{background:#fff1c2;color:inherit;border-radius:3px;padding:0 1px}
footer{margin:46px 0 40px;padding-top:16px;border-top:1px solid var(--line);font-size:12px;color:var(--soft)}
"""

SEARCH_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke-width="2.4" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/></svg>'

JS = r"""
(function(){var L=["nl","fr","en"],h=document.documentElement;
function set(l,save){h.setAttribute("data-lang",l);h.lang=l;if(save){try{localStorage.setItem("digest-lang",l)}catch(e){}}
 var i=document.getElementById("q");if(i)i.placeholder=i.getAttribute("data-ph-"+l)||"";
 [].forEach.call(document.querySelectorAll("option[data-nl]"),function(o){o.textContent=o.getAttribute("data-"+l)});if(window.__f)window.__f();}
var q=(new URLSearchParams(location.search).get("lang")||"").toLowerCase(),s=null;
try{s=localStorage.getItem("digest-lang")}catch(e){}
var b=(navigator.language||"nl").slice(0,2).toLowerCase();
set(L.indexOf(q)>-1?q:L.indexOf(s)>-1?s:L.indexOf(b)>-1?b:"nl",L.indexOf(q)>-1);
document.addEventListener("click",function(e){var t=e.target.closest("[data-l]");if(t)set(t.getAttribute("data-l"),true)});

document.addEventListener("DOMContentLoaded",function(){
 set(h.getAttribute("data-lang"));
 var input=document.getElementById("q"),week=document.getElementById("week"),must=document.getElementById("must"),
     cats=[].slice.call(document.querySelectorAll("[data-cat-btn]")),items=[].slice.call(document.querySelectorAll(".item")),
     secs=[].slice.call(document.querySelectorAll("section.cat")),tldrs=[].slice.call(document.querySelectorAll(".tldr")),
     count=document.getElementById("count"),empty=document.querySelector(".empty"),reset=document.getElementById("reset"),
     cat="",onlyMust=false,def=week.value;
 var p=new URLSearchParams(location.search);if(p.get("q"))input.value=p.get("q");if(p.get("week")&&week.querySelector('option[value="'+p.get("week")+'"]'))week.value=p.get("week");
 function norm(x){return (x||"").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g,"")}
 function f(){var words=norm(input.value).split(/\s+/).filter(Boolean),w=week.value,n=0;
  items.forEach(function(it){var ok=(w==="all"||it.dataset.week===w)&&(!cat||it.dataset.cat===cat)&&(!onlyMust||it.dataset.must==="1");
   if(ok&&words.length){var t=it.dataset.text;ok=words.every(function(x){return t.indexOf(x)>-1})}
   it.hidden=!ok;if(ok)n++;});
  secs.forEach(function(sc){sc.hidden=!sc.querySelector(".item:not([hidden])")});
  tldrs.forEach(function(t){t.hidden=!(w!=="all"&&t.dataset.week===w&&!words.length&&!cat&&!onlyMust)});
  count.textContent=n;empty.style.display=n?"none":"block";
  reset.hidden=!(words.length||cat||onlyMust||w!==def);}
 window.__f=f;
 input.addEventListener("input",f);week.addEventListener("change",f);
 must.addEventListener("click",function(){onlyMust=!onlyMust;must.classList.toggle("on",onlyMust);f()});
 cats.forEach(function(c){c.addEventListener("click",function(){cat=c.getAttribute("data-cat-btn");cats.forEach(function(x){x.classList.toggle("on",x===c)});f()})});
 reset.addEventListener("click",function(){input.value="";cat="";onlyMust=false;must.classList.remove("on");week.value=def;cats.forEach(function(x,i){x.classList.toggle("on",i===0)});f()});
 document.addEventListener("keydown",function(e){if(e.key==="/"&&document.activeElement!==input){e.preventDefault();input.focus()}});
 f();});
})();
"""


def _search_text(i: dict) -> str:
    parts = [i["source"], i["category"], " ".join(CAT_I18N.get(i["category"], {}).values())]
    for k in ("headline", "summary", "why"):
        parts += list(tri(i[k]).values())
    txt = " ".join(parts).lower()
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", txt) if unicodedata.category(c) != "Mn")


def render_page(digests: list[dict], settings: dict, current: str, prefix: str) -> str:
    e = html.escape
    cur = next(d for d in digests if d["date"] == current)
    d = dt.date.fromisoformat(current)
    cats = settings["categories"]
    cat_t = lambda c: T({l: CAT_I18N.get(c, {}).get(l, c) for l in LANGS})

    # alle artikels van alle weken (filters doen de rest in de browser)
    sections = []
    for c in cats:
        rows = []
        for dg in digests:  # nieuwste week eerst
            for i in sorted([x for x in dg["items"] if x["category"] == c], key=lambda x: x["priority"]):
                pub = dt.datetime.fromisoformat(i["published"]).date()
                head, summ_t, why_t = tri(i["headline"]), tri(i["summary"]), tri(i["why"])
                must = f'<div class="must">{T(UI["must"])}</div>' if i["priority"] == 1 else ""
                summ = f"<p>{T(summ_t)}</p>" if summ_t["nl"] else ""
                why = f'<p class="why"><b>{T(UI["why"])}</b> {T(why_t)}</p>' if why_t["nl"] else ""
                wk = dt.date.fromisoformat(dg["date"])
                rows.append(
                    f'<article class="item" data-week="{dg["date"]}" data-cat="{e(c)}" data-must="{1 if i["priority"] == 1 else 0}" '
                    f'data-text="{e(_search_text(i))}">{must}<h3><a href="{e(i["url"])}" target="_blank" rel="noopener">{T(head)}</a></h3>'
                    f'{summ}{why}<div class="meta"><span>{e(i["source"])}</span>·<span>{date_T(pub)}</span>'
                    f'<span class="tag">{T(UI["week"])} {date_T(wk)}</span></div></article>')
        if rows:
            sections.append(f'<section class="cat"><h2>{cat_t(c)}</h2>{"".join(rows)}</section>')

    tldrs = "".join(
        f'<div class="tldr" data-week="{dg["date"]}"><b>{T(UI["tldr"])}</b><div>{T(tri(dg["tldr"]))}</div></div>'
        for dg in digests)
    def opt_attrs(texts: dict) -> str:
        return " ".join(f'data-{l}="{e(texts[l])}"' for l in LANGS)
    weeks = "".join(
        f'<option value="{dg["date"]}"{" selected" if dg["date"] == current else ""} '
        f'{opt_attrs({l: UI["week"][l] + " " + fmt_date(dt.date.fromisoformat(dg["date"]), l) for l in LANGS})}>'
        f'{UI["week"]["nl"]} {fmt_date(dt.date.fromisoformat(dg["date"]), "nl")}</option>' for dg in digests)
    weeks += f'<option value="all" {opt_attrs(UI["allweeks"])}>{UI["allweeks"]["nl"]}</option>'
    chips = f'<button class="chip on" data-cat-btn="">{T(UI["all"])}</button>' + "".join(
        f'<button class="chip" data-cat-btn="{e(c)}">{cat_t(c)}</button>' for c in cats)
    ph = " ".join(f'data-ph-{l}="{e(UI["search"][l])}"' for l in LANGS)

    if cur.get("generated_at"):
        g = dt.datetime.fromisoformat(cur["generated_at"])
        made = T({l: f"{fmt_date(g.date(), l)} {g:%H:%M}" for l in LANGS})
    else:
        made = e(cur.get("generated", ""))

    return f"""<!DOCTYPE html>
<html lang="nl" data-lang="nl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(settings['site_title'])} · {nl_date(d)}</title><style>{CSS}</style><script>{JS}</script></head>
<body>
<div class="top"><div class="wrap"><a class="brand" href="{prefix}index.html"><i></i>{T(UI['team'])}</a>
<nav class="langs" aria-label="Taal / Langue / Language"><button data-l="nl">NL</button><button data-l="fr">FR</button><button data-l="en">EN</button></nav></div></div>
<header class="hero"><div class="wrap"><div class="kicker">{T(UI['week'])} {date_T(d)}</div>
<h1>{e(settings['site_title'])}</h1><p>{T(UI['subtitle'])}</p></div></header>
<main class="wrap">
<div class="tools">
 <label class="searchbox">{SEARCH_ICON}<input id="q" type="search" autocomplete="off" {ph} aria-label="Search"></label>
 <div class="row">{chips}</div>
 <div class="row"><select id="week" class="chip" aria-label="Week">{weeks}</select>
 <button id="must" class="chip mustbtn">★ {T(UI['mustonly'])}</button></div>
 <div class="status"><span><b id="count">0</b> {T(UI['count'])}</span><button id="reset" hidden>{T(UI['reset'])}</button></div>
</div>
{tldrs}
{''.join(sections)}
<div class="empty">{T(UI['none'])}</div>
<footer>{T(UI['made'])} {made} · {len(cur['items'])} {T(UI['chosen'])} {cur['candidates']} · {e(cur['method'])}</footer>
</main></body></html>"""


def render_site(settings: dict) -> None:
    dates = sorted((p.stem for p in DATA.glob("*.json")), reverse=True)
    if not dates:
        return
    digests = [json.loads((DATA / f"{x}.json").read_text(encoding="utf-8")) for x in dates]
    for dg, x in zip(digests, dates):
        dg["date"] = x
        (ARCHIVE / f"{x}.html").write_text(render_page(digests, settings, x, "../"), encoding="utf-8")
    (DOCS / "index.html").write_text(render_page(digests, settings, dates[0], ""), encoding="utf-8")
    log(f"Website gebouwd: {len(dates)} digest(s).")


# ---------------------------------------------------------------- main

def main() -> int:
    settings = load_settings()
    now = dt.datetime.now(TZ)
    for p in (DOCS, ARCHIVE, DATA):
        p.mkdir(parents=True, exist_ok=True)
    if os.environ.get("RENDER_ONLY") == "1":
        render_site(settings)
        return 0
    if not should_run(now):
        return 0
    log("Artikels ophalen…")
    articles = fetch_articles(settings, now)
    log(f"Totaal: {len(articles)} unieke artikels.")
    if not articles:
        log("Geen artikels gevonden, niets te doen.")
        return 1
    cands = preselect(articles, settings)
    ai = call_gemini(build_prompt(cands, settings), settings)
    digest = build_items(ai, cands, settings)
    digest.update({"date": now.date().isoformat(), "generated_at": now.isoformat(timespec="minutes"),
                   "candidates": len(articles)})
    (DATA / f"{now:%Y-%m-%d}.json").write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
    render_site(settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
