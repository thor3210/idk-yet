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
            if "reddit.com" in url:
                continue  # Reddit heeft een eigen tabblad (config/reddit.txt)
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


def _json_from_text(text: str):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip()).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        a, b = text.find("{"), text.rfind("}")  # soms staat er tekst rond de JSON
        if a >= 0 and b > a:
            return json.loads(text[a:b + 1])
        raise


def call_gemini(prompt: str, settings: dict, models: list | None = None, timeout: int = 240,
                max_tokens: int = 16000) -> dict | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        log("Geen GEMINI_API_KEY gevonden, ik gebruik de reservemethode.")
        return None
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3,
                             "maxOutputTokens": max_tokens},
    }).encode()
    for model in (models or settings["models"]):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, data=body, method="POST", headers={
                    "Content-Type": "application/json", "x-goog-api-key": key})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = json.loads(r.read())
                cand = data["candidates"][0]
                text = "".join(p.get("text", "") for p in cand["content"]["parts"])
                result = _json_from_text(text)
                log(f"AI gelukt met {model}.")
                result["model"] = model
                return result
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="ignore")[:300]
                log(f"  ! {model} HTTP {e.code}: {detail}")
                if e.code in (429, 500, 503) and attempt < 2:
                    time.sleep(20 * (attempt + 1))
                    continue
                break  # ander probleem (bv. model bestaat niet) -> volgend model
            except (TimeoutError, OSError) as e:
                log(f"  ! {model}: duurde te lang of verbinding weg ({e})")
                if attempt < 1:
                    continue
                break
            except Exception as e:  # noqa: BLE001
                log(f"  ! {model}: antwoord onbruikbaar ({str(e)[:120]})")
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
    "tab_digest": {"nl": "Weekly digest", "fr": "Weekly digest", "en": "Weekly digest"},
    "tab_reddit": {"nl": "Reddit-radar", "fr": "Radar Reddit", "en": "Reddit radar"},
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
.tabs{display:flex;gap:4px;margin-left:auto;margin-right:14px}
.tab{white-space:nowrap;font-size:14px;font-weight:700;color:var(--soft);text-decoration:none;padding:8px 14px;border-radius:999px}
.tab:hover{color:var(--navy);background:var(--sky)}.tab.on{color:var(--navy);background:var(--sky2)}
@media(max-width:700px){.brandtxt{display:none}.tab{padding:7px 10px;font-size:13px}}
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


ONLY_TABS: set = set()  # leeg = alle bestaande tabbladen tonen


def topbar(prefix: str, active: str) -> str:
    tabs = [("digest", "index.html", UI["tab_digest"]), ("reddit", "reddit.html", UI["tab_reddit"]),
            ("ai", "ai.html", UI["tab_ai"])]
    # alleen tabbladen tonen die echt bestaan (zo werkt bv. een losse Reddit-radar ook)
    tabs = [t for t in tabs if t[0] == active or (DOCS / t[1]).exists()]
    if ONLY_TABS:
        tabs = [t for t in tabs if t[0] in ONLY_TABS]
    nav = "".join(f'<a class="tab{" on" if k == active else ""}" href="{prefix}{href}">{T(lab)}</a>'
                  for k, href, lab in tabs) if len(tabs) > 1 else ""
    return (f'<div class="top"><div class="wrap"><a class="brand" href="{prefix}{tabs[0][1] if tabs else "index.html"}"><i></i>'
            f'<span class="brandtxt">{T(UI["team"])}</span></a><nav class="tabs">{nav}</nav>'
            '<nav class="langs" aria-label="Taal / Langue / Language"><button data-l="nl">NL</button>'
            '<button data-l="fr">FR</button><button data-l="en">EN</button></nav></div></div>')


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
<meta name="robots" content="noindex,nofollow"><title>{e(settings['site_title'])} · {nl_date(d)}</title><style>{CSS}</style><script>{JS}</script></head>
<body>
{topbar(prefix, "digest")}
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


# ---------------------------------------------------------------- Reddit-radar
# Haalt elke week de populairste posts op uit Belgische subreddits, laat de AI
# consumentenvragen herkennen, en toont ze op een aparte pagina (reddit.html).
# Gebruikersnamen worden NIET bewaard of getoond.

RDATA = DOCS / "reddit" / "data"
REDDIT_UA = "web:innovation-weekly-digest:v1.0 (internal consumer-trends radar)"

UI.update({
    "r_title":    {"nl": "Wat vragen Belgen op Reddit?", "fr": "Que demandent les Belges sur Reddit ?", "en": "What are Belgians asking on Reddit?"},
    "r_sub":      {"nl": "Consumentenvragen en klachten uit Belgische subreddits, gekoppeld aan wat we al weten.",
                   "fr": "Questions et plaintes de consommateurs sur les subreddits belges, liées à ce que nous savons déjà.",
                   "en": "Consumer questions and complaints from Belgian subreddits, linked to what we already know."},
    "r_7":        {"nl": "Laatste 7 dagen", "fr": "7 derniers jours", "en": "Last 7 days"},
    "r_30":       {"nl": "30 dagen", "fr": "30 jours", "en": "30 days"},
    "r_q":        {"nl": "Consumentenvragen", "fr": "Questions de consommateurs", "en": "Consumer questions"},
    "r_q_sub":    {"nl": "in {n} gevolgde subreddits", "fr": "dans {n} subreddits suivis", "en": "across {n} tracked subreddits"},
    "r_ans":      {"nl": "We hebben al een antwoord", "fr": "Nous avons déjà une réponse", "en": "We already have an answer"},
    "r_ans_sub":  {"nl": "een test, gids of klachtendossier", "fr": "un test, un guide ou un dossier de plainte", "en": "a test, guide or complaints file"},
    "r_ment":     {"nl": "Test Aankoop vermeld", "fr": "Test Achats mentionné", "en": "Test Aankoop mentioned"},
    "r_ment_sub": {"nl": "keer op heel Reddit", "fr": "fois sur tout Reddit", "en": "times across Reddit"},
    "r_rise":     {"nl": "Snelste stijger", "fr": "Plus forte hausse", "en": "Fastest riser"},
    "r_most":     {"nl": "Meest besproken", "fr": "Le plus discuté", "en": "Most discussed"},
    "r_vs":       {"nl": "t.o.v. vorige week", "fr": "par rapport à la semaine dernière", "en": "vs. last week"},
    "r_posts":    {"nl": "vragen", "fr": "questions", "en": "questions"},
    "r_top":      {"nl": "Topvragen", "fr": "Questions principales", "en": "Top questions"},
    "r_have":     {"nl": "We hebben een antwoord", "fr": "Nous avons une réponse", "en": "We have an answer"},
    "r_nohave":   {"nl": "Nog geen antwoord", "fr": "Pas encore de réponse", "en": "No answer yet"},
    "r_sugg":     {"nl": "Voorstel:", "fr": "Suggestion :", "en": "Suggested:"},
    "r_themes":   {"nl": "Klachtenthema's", "fr": "Thèmes de plaintes", "en": "Complaint themes"},
    "r_us":       {"nl": "Wat zeggen ze over ons?", "fr": "Que disent-ils de nous ?", "en": "What do they say about us?"},
    "r_pos":      {"nl": "positief", "fr": "positif", "en": "positive"},
    "r_neu":      {"nl": "neutraal", "fr": "neutre", "en": "neutral"},
    "r_neg":      {"nl": "negatief", "fr": "négatif", "en": "negative"},
    "r_nodata":   {"nl": "Nog geen gegevens. De radar vult zich na de eerste run.",
                   "fr": "Pas encore de données. Le radar se remplit après la première exécution.",
                   "en": "No data yet. The radar fills up after the first run."},
    "r_paraphr":  {"nl": "Citaten zijn door AI samengevat, zonder namen.", "fr": "Citations résumées par l'IA, sans noms.",
                   "en": "Quotes are paraphrased by AI, without names."},
    "r_upv":      {"nl": "upvotes", "fr": "votes", "en": "upvotes"},
    "r_com":      {"nl": "reacties", "fr": "commentaires", "en": "comments"},
    "r_failed":   {"nl": "⚠️ De AI-analyse lukte deze keer niet. Je ziet alleen de populairste posts, zonder thema's of percentages. Start de run opnieuw (Actions → Run workflow).",
                   "fr": "⚠️ L'analyse IA a échoué cette fois. Vous ne voyez que les posts les plus populaires. Relancez l'exécution (Actions → Run workflow).",
                   "en": "⚠️ The AI analysis failed this time. You only see the most popular posts, without themes or percentages. Run it again (Actions → Run workflow)."},
    "r_none":     {"nl": "Geen vragen voor deze filter.", "fr": "Aucune question pour ce filtre.", "en": "No questions for this filter."},
})


def load_reddit_settings() -> dict:
    return json.loads((CONFIG / "reddit_settings.json").read_text(encoding="utf-8"))


def parse_reddit_file() -> tuple[list[str], list[str]]:
    subs, mentions = [], []
    for raw in (CONFIG / "reddit.txt").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("sub:"):
            subs.append(line[4:].strip().removeprefix("r/").strip())
        elif line.lower().startswith("mention:"):
            mentions.append(line[8:].strip())
    return subs, mentions


def reddit_get(url: str):
    """Reddit beperkt snelle verzoeken (fout 429). Dus: rustig aan en opnieuw proberen."""
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": REDDIT_UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read()
            time.sleep(7)
            return body
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                wait = 30 * (attempt + 1)
                log(f"    (Reddit: even wachten, {wait}s)")
                time.sleep(wait)
                continue
            raise


def _post_from_json(d: dict, sub_hint: str = "") -> dict | None:
    if d.get("stickied") or d.get("over_18"):
        return None
    return {
        "id": d.get("id"),
        "sub": d.get("subreddit") or sub_hint,
        "title": clean_text(d.get("title", ""), 220),
        "snippet": clean_text(d.get("selftext", ""), 300),
        "url": "https://www.reddit.com" + d.get("permalink", ""),
        "score": d.get("score"),
        "comments": d.get("num_comments"),
        "created": dt.datetime.fromtimestamp(d.get("created_utc", 0), dt.timezone.utc).isoformat(),
    }


def fetch_reddit_sub(sub: str) -> list[dict]:
    """Eerst JSON (met upvotes), anders RSS (zonder upvotes)."""
    try:
        data = json.loads(reddit_get(f"https://www.reddit.com/r/{sub}/top.json?t=week&limit=100&raw_json=1"))
        posts = [_post_from_json(c["data"], sub) for c in data["data"]["children"]]
        return [p for p in posts if p]
    except Exception as e:  # noqa: BLE001
        log(f"    JSON lukt niet voor r/{sub} ({e}), ik probeer RSS")
    feed = feedparser.parse(reddit_get(f"https://www.reddit.com/r/{sub}/top/.rss?t=week&limit=100"))
    out = []
    for e in feed.entries:
        t = e.get("updated_parsed") or e.get("published_parsed")
        out.append({"id": e.get("id", e.get("link")), "sub": sub, "title": clean_text(e.get("title", ""), 220),
                    "snippet": clean_text(e.get("summary", ""), 300), "url": e.get("link", ""),
                    "score": None, "comments": None,
                    "created": dt.datetime(*t[:6], tzinfo=dt.timezone.utc).isoformat() if t else ""})
    return out


def fetch_reddit_mentions(q: str) -> list[dict]:
    url = "https://www.reddit.com/search.json?" + urllib.parse.urlencode(
        {"q": q, "sort": "new", "t": "month", "limit": 100, "raw_json": 1})
    data = json.loads(reddit_get(url))
    posts = [_post_from_json(c["data"]) for c in data["data"]["children"]]
    return [p for p in posts if p]


def reddit_prompt(posts: list[dict], mentions: list[dict], rs: dict) -> str:
    answers = "\n".join(l.strip() for l in (CONFIG / "our_answers.txt").read_text(encoding="utf-8").splitlines()
                        if l.strip() and not l.strip().startswith("#"))
    themes = ", ".join(f'"{k}" ({v["nl"]})' for k, v in rs["themes"].items())
    plines = [f"[{i}] r/{p['sub']} | score {p['score']} | {p['comments']} reacties | {p['title']} — {p['snippet'][:160]}"
              for i, p in enumerate(posts)]
    mlines = [f"[m{i}] r/{p['sub']} | {p['title']} — {p['snippet']}" for i, p in enumerate(mentions)]
    return f"""Je werkt voor Testaankoop / Test Achats (Belgische consumentenorganisatie, deel van Euroconsumers).
Hieronder staan Reddit-posts uit Belgische subreddits van de voorbije week.

TAAK 1: Herken welke posts een CONSUMENTENVRAAG of KLACHT zijn (aankopen, prijzen, contracten, levering,
huur, energie, telecom, bank, verzekering, oplichting, productkeuze, rechten als consument...).
Gewone nieuws-, politiek- of meme-posts tellen NIET.
Geef per consumentenpost: id, thema (een van: {themes}) en "have": true of false.
"have" is TRUE zodra het onderwerp van de vraag past bij EEN regel uit onderstaande lijst
(een test, vergelijker, gids, dossier, juridisch advies of het klachtenplatform). Wees ruim:
een vraag over een energiecontract, telecomprijs, bankkosten, huurwaarborg of een toestel
heeft bijna altijd een antwoord. Alleen als niets in de lijst past, is "have" false.
Wat we al hebben:
{answers}

TAAK 2: Kies de {rs['top_questions']} consumentenvragen die het interessantst zijn voor Testaankoop
(veel interactie, en/of een kans om te helpen of iets nieuws te testen). Geef per vraag in nl, fr en en:
- "what": als we een antwoord hebben: wat we hebben (bv. "4 modellen in onze vergelijking + koopgids");
  anders: wat er ontbreekt (bv. "Geen recente test van compacte modellen")
- "action": een korte actie van 2 à 6 woorden (bv. "Antwoord posten met link naar onze test",
  "Nieuwe test voorstellen", "Juridisch team verwittigen", "Campagne over leveringsrechten")

TAAK 3: Bekijk de posts die Test Aankoop / Test Achats vermelden (de lijst met [m..]).
Tel hoeveel positief, neutraal en negatief zijn over ONS. Schrijf 1 zin samenvatting en maximaal 2 korte,
geparafraseerde citaten (NOOIT namen of gebruikersnamen, max 20 woorden), in nl, fr en en.
Zijn er geen relevante vermeldingen, geef dan nullen en lege teksten.

Antwoord ALLEEN met JSON:
{{
  "consumer": [{{"id": <id>, "theme": "<thema>", "have": true/false}}, ...],
  "top": [{{"id": <id>, "theme": "<thema>", "have": true/false,
           "what": {{"nl": "...", "fr": "...", "en": "..."}},
           "action": {{"nl": "...", "fr": "...", "en": "..."}}}}],
  "mentions": {{"pos": 0, "neu": 0, "neg": 0,
               "summary": {{"nl": "...", "fr": "...", "en": "..."}},
               "quotes": [{{"nl": "...", "fr": "...", "en": "..."}}]}}
}}

POSTS:
{chr(10).join(plines)}

VERMELDINGEN VAN ONS:
{chr(10).join(mlines) if mlines else "(geen)"}
"""


def run_reddit(settings: dict, now: dt.datetime) -> None:
    rs = load_reddit_settings()
    subs, mention_qs = parse_reddit_file()
    if not subs:
        return
    RDATA.mkdir(parents=True, exist_ok=True)
    log("Reddit-radar: posts ophalen…")
    posts, ok_subs, seen = [], [], set()
    for sub in subs:
        try:
            got = fetch_reddit_sub(sub)
            log(f"  r/{sub}: {len(got)} posts")
            if got:
                ok_subs.append(sub)
            for p in got:
                if p["id"] not in seen:
                    seen.add(p["id"])
                    posts.append(p)
        except Exception as e:  # noqa: BLE001
            log(f"  ! r/{sub}: {e}")
    mentions = []
    for q in mention_qs:
        try:
            got = fetch_reddit_mentions(q)
            log(f"  vermeldingen ({q[:30]}…): {len(got)}")
            mentions += [p for p in got if p["id"] not in {m["id"] for m in mentions}]
        except Exception as e:  # noqa: BLE001
            log(f"  ! vermeldingen: {e}")
    if not posts:
        log("Reddit-radar: geen posts, niets te doen.")
        return
    posts.sort(key=lambda p: (p["score"] or 0) + 2 * (p["comments"] or 0), reverse=True)
    posts = posts[: rs["max_posts_for_ai"]]
    us = re.compile(r"test[\s-]?aankoop|test[\s-]?achats", re.I)
    for p in posts:  # ook vermeldingen in de gevolgde subreddits meetellen
        if us.search(p["title"] + " " + p["snippet"]) and p["id"] not in {m["id"] for m in mentions}:
            mentions.append(p)
    week_ago = (now - dt.timedelta(days=7)).astimezone(dt.timezone.utc).isoformat()
    m7 = [m for m in mentions if m["created"] >= week_ago]

    lite_first = [m for m in settings["models"] if "lite" in m] + [m for m in settings["models"] if "lite" not in m]
    ai = None
    for n in (rs.get("max_posts_for_ai", 200), 100, 50):  # lukt het niet, dan met minder posts
        posts_n = posts[:n]
        log(f"Reddit-radar: AI-analyse van {len(posts_n)} posts…")
        ai = call_gemini(reddit_prompt(posts_n, mentions[:40], rs), settings, models=lite_first)
        if ai and ai.get("consumer"):
            posts = posts_n
            break
        ai = None
    themes = rs["themes"]
    data = {"date": now.date().isoformat(), "generated_at": now.isoformat(timespec="minutes"),
            "subs": ok_subs, "n_posts": len(posts), "mentions_7": len(m7), "mentions_30": len(mentions)}
    if ai:
        def truthy(v) -> int:
            return 1 if str(v).strip().lower() in ("1", "true", "yes", "ja", "y") else 0

        cmap: dict[int, list] = {}
        for row in ai.get("consumer", []):
            try:
                if isinstance(row, dict):
                    i, th, have = int(row["id"]), str(row.get("theme", "other")), truthy(row.get("have"))
                else:
                    i, th, have = int(row[0]), str(row[1]), truthy(row[2] if len(row) > 2 else 0)
                if 0 <= i < len(posts):
                    cmap[i] = [th if th in themes else "other", have]
            except (ValueError, IndexError, TypeError, KeyError):
                continue
        # de topvragen zijn grondiger bekeken: die winnen bij twijfel
        for t in ai.get("top", []):
            try:
                i = int(t["id"])
            except (KeyError, ValueError, TypeError):
                continue
            if 0 <= i < len(posts):
                th = t.get("theme") if t.get("theme") in themes else cmap.get(i, ["other"])[0]
                cmap[i] = [th, truthy(t.get("have"))]
        consumer = [(i, th, h) for i, (th, h) in cmap.items()]
        tcount: dict[str, int] = {}
        for _, th, _ in consumer:
            tcount[th] = tcount.get(th, 0) + 1
        top = []
        for t in ai.get("top", []):
            try:
                p = posts[int(t["id"])]
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            th = t.get("theme") if t.get("theme") in themes else "other"
            top.append({**{k: p[k] for k in ("sub", "title", "url", "score", "comments", "created")},
                        "theme": th, "have": bool(truthy(t.get("have"))),
                        "what": tri(t.get("what")), "action": tri(t.get("action"))})
        m = ai.get("mentions") or {}
        data.update({"questions": len(consumer), "answered": sum(h for _, _, h in consumer),
                     "themes": tcount, "top": top[: rs["top_questions"]], "method": f"AI ({ai.get('model')})",
                     "sentiment": {k: int(m.get(k) or 0) for k in ("pos", "neu", "neg")},
                     "summary": tri(m.get("summary")), "quotes": [tri(q) for q in (m.get("quotes") or [])[:2]]})
    else:  # reserve: populairste posts, zonder AI-inzichten
        data.update({"questions": len(posts), "answered": 0, "themes": {},
                     "top": [{**{k: p[k] for k in ("sub", "title", "url", "score", "comments", "created")},
                              "theme": "other", "have": False, "what": tri(""), "action": tri("")}
                             for p in posts[: rs["top_questions"]]],
                     "method": "populariteit (reserve)", "ai_failed": True, "sentiment": {"pos": 0, "neu": 0, "neg": 0},
                     "summary": tri(""), "quotes": []})
    (RDATA / f"{now:%Y-%m-%d}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    render_reddit_site()


R_CSS = """
.rhead{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap}
.wide .wrap{max-width:1180px}.wide .hero:after{display:none}
.range{display:flex;gap:6px;position:relative;z-index:2}.range button{font:inherit;font-size:14px;font-weight:700;padding:10px 16px;border-radius:999px;
border:1.5px solid var(--line);background:#fff;color:var(--ink);cursor:pointer}
html[data-range="7"] .range [data-r="7"],html[data-range="30"] .range [data-r="30"]{background:var(--navy);border-color:var(--navy);color:#fff}
html[data-range="7"] .r30,html[data-range="30"] .r7{display:none!important}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:26px 0}
@media(max-width:820px){.kpis{grid-template-columns:repeat(2,1fr)}}
.kpi{background:#fff;border:1px solid var(--line);border-radius:18px;padding:18px 20px}
.kpi small{display:block;font-size:13px;color:var(--soft);font-weight:600}
.kpi b{display:block;font-size:40px;line-height:1.1;margin:8px 0 6px;color:var(--ink);font-weight:800}
.kpi b.good{color:#1f7a3a}.kpi .ks{font-size:13px;color:var(--soft)}
.kpi.hot{border:2px solid var(--yellow);background:#fffaf0}.kpi.hot small{color:#9a6a00}
.kpi.hot b{font-size:24px;line-height:1.2}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:18px;align-items:start}
@media(max-width:900px){.grid{grid-template-columns:1fr}}
.panel{background:#fff;border:1px solid var(--line);border-radius:18px;padding:22px 24px;margin-bottom:18px}
.panel h3{font-size:21px;margin:0 0 16px;color:var(--navy)}
.q{border-top:1px solid var(--line);padding:16px 0}.q:first-of-type{border-top:0}
.qmeta{font-size:13px;color:var(--soft);display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.qmeta b{color:var(--ink)}
.q h4{margin:8px 0 6px;font-size:17px;line-height:1.35}.q h4 a{color:var(--ink);text-decoration:none}.q h4 a:hover{color:var(--navy);text-decoration:underline}
.ans{font-size:14px;margin:4px 0 8px}.ans .y{color:#1f7a3a;font-weight:700}.ans .n{color:#b45309;font-weight:700}.ans i{font-style:normal;color:var(--muted);margin-left:8px}
.sugg{font-size:13px;color:var(--soft);display:flex;align-items:center;gap:8px}
.sugg em{font-style:normal;background:var(--navy);color:#fff;font-weight:700;border-radius:999px;padding:4px 12px}
.bar{margin:0 0 14px}.bar div{display:flex;justify-content:space-between;font-size:14px;font-weight:600;margin-bottom:5px}
.bar div span{color:var(--soft);font-weight:600}.bar i{display:block;height:8px;border-radius:99px;background:var(--grey);overflow:hidden}
.bar i u{display:block;height:100%;background:var(--navy);border-radius:99px}
.sent{display:flex;gap:4px;height:10px;margin:4px 0 10px}.sent u{border-radius:99px}
.legend{font-size:13px;color:var(--muted);margin-bottom:12px}.legend b.p{color:#1f7a3a}.legend b.ng{color:#b45309}
.quote{background:var(--grey);border-radius:12px;padding:12px 14px;margin-bottom:10px;font-size:14px}
.fine{font-size:12px;color:var(--soft)}
"""

R_JS = """
(function(){var h=document.documentElement;var r="7";try{r=localStorage.getItem("radar-range")||"7"}catch(e){}
h.setAttribute("data-range",r);
document.addEventListener("click",function(e){var b=e.target.closest("[data-r]");if(b){h.setAttribute("data-range",b.getAttribute("data-r"));
 try{localStorage.setItem("radar-range",b.getAttribute("data-r"))}catch(x){}}
 var s=e.target.closest("[data-sub-btn]");if(s){var v=s.getAttribute("data-sub-btn"),box=s.closest(".panel");
  [].forEach.call(box.querySelectorAll("[data-sub-btn]"),function(x){x.classList.toggle("on",x===s)});
  var n=0;[].forEach.call(box.querySelectorAll(".q"),function(q){var ok=!v||q.dataset.sub===v;q.hidden=!ok;if(ok)n++});
  var em=box.querySelector(".qempty");if(em)em.hidden=n>0;}});})();
"""


def _agg(weeks: list[dict]) -> dict:
    """Tel meerdere weken samen (voor de 30-dagenweergave)."""
    themes: dict[str, int] = {}
    for w in weeks:
        for k, v in w.get("themes", {}).items():
            themes[k] = themes.get(k, 0) + v
    top = sorted([t for w in weeks for t in w.get("top", [])],
                 key=lambda t: (t.get("score") or 0) + 2 * (t.get("comments") or 0), reverse=True)
    sent = {k: sum(w.get("sentiment", {}).get(k, 0) for w in weeks) for k in ("pos", "neu", "neg")}
    return {"questions": sum(w.get("questions", 0) for w in weeks), "answered": sum(w.get("answered", 0) for w in weeks),
            "themes": themes, "top": top[:8], "sentiment": sent,
            "subs": sorted({s for w in weeks for s in w.get("subs", [])}),
            "summary": weeks[0].get("summary", tri("")), "quotes": weeks[0].get("quotes", [])}


def _reddit_block(view: dict, rs: dict, mentions: int, riser: tuple | None, cls: str) -> str:
    e = html.escape
    th = rs["themes"]
    tlabel = lambda k: T(th.get(k, th["other"]))
    pct = round(100 * view["answered"] / view["questions"]) if view["questions"] else 0
    if riser:
        rk, rp = riser
        hot = (f'<div class="kpi hot"><small>{T(UI["r_rise"])}</small><b>{tlabel(rk)}</b>'
               f'<span class="ks">+{rp}% {T(UI["r_vs"])}</span></div>')
    else:
        best = max(view["themes"].items(), key=lambda kv: kv[1], default=None)
        hot = (f'<div class="kpi hot"><small>{T(UI["r_most"])}</small><b>{tlabel(best[0]) if best else "–"}</b>'
               f'<span class="ks">{best[1] if best else 0} {T(UI["r_posts"])}</span></div>')
    nsub = len(view["subs"])
    kpis = (f'<div class="kpis {cls}">'
            f'<div class="kpi"><small>{T(UI["r_q"])}</small><b>{view["questions"]}</b>'
            f'<span class="ks">{T({l: UI["r_q_sub"][l].format(n=nsub) for l in LANGS})}</span></div>'
            f'<div class="kpi"><small>{T(UI["r_ans"])}</small><b class="good">{pct}%</b><span class="ks">{T(UI["r_ans_sub"])}</span></div>'
            f'<div class="kpi"><small>{T(UI["r_ment"])}</small><b>{mentions}×</b><span class="ks">{T(UI["r_ment_sub"])}</span></div>'
            f'{hot}</div>')
    # topvragen
    chips = f'<button class="chip on" data-sub-btn="">{T(UI["all"])}</button>' + "".join(
        f'<button class="chip" data-sub-btn="{e(s)}">r/{e(s)}</button>' for s in view["subs"])
    qs = []
    for t in view["top"]:
        meta = [f'<b>r/{e(t["sub"])}</b>']
        if t.get("score") is not None:
            meta.append(f'<span>{t["score"]} {T(UI["r_upv"])}</span>')
        if t.get("comments") is not None:
            meta.append(f'<span>{t["comments"]} {T(UI["r_com"])}</span>')
        meta.append(f'<span class="tag">{tlabel(t["theme"])}</span>')
        what = tri(t.get("what"))
        ans = ""
        if what["nl"] or t.get("have"):
            ans = (f'<div class="ans"><span class="{"y" if t.get("have") else "n"}">'
                   f'{T(UI["r_have"] if t.get("have") else UI["r_nohave"])}</span><i>{T(what)}</i></div>')
        act = tri(t.get("action"))
        sugg = f'<div class="sugg">{T(UI["r_sugg"])} <em>{T(act)}</em></div>' if act["nl"] else ""
        qs.append(f'<div class="q" data-sub="{e(t["sub"])}"><div class="qmeta">{"".join(meta)}</div>'
                  f'<h4><a href="{e(t["url"])}" target="_blank" rel="noopener">{e(t["title"])}</a></h4>{ans}{sugg}</div>')
    top_html = (f'<div class="panel"><h3>{T(UI["r_top"])}</h3><div class="row" style="margin-bottom:10px">{chips}</div>'
                f'{"".join(qs)}<p class="qempty fine" hidden>{T(UI["r_none"])}</p></div>')
    # thema's
    items = sorted(view["themes"].items(), key=lambda kv: kv[1], reverse=True)[:8]
    mx = max([v for _, v in items], default=1)
    bars = "".join(f'<div class="bar"><div>{tlabel(k)}<span>{v}</span></div><i><u style="width:{round(100 * v / mx)}%"></u></i></div>'
                   for k, v in items) or f'<p class="fine">{T(UI["r_nodata"])}</p>'
    # over ons
    s = view["sentiment"]
    tot = sum(s.values())
    if tot:
        sent = (f'<div class="sent"><u style="flex:{s["pos"]};background:#1f7a3a"></u>'
                f'<u style="flex:{s["neu"]};background:#a3a3a3"></u><u style="flex:{s["neg"]};background:var(--yellow)"></u></div>'
                f'<div class="legend"><b class="p">{s["pos"]} {T(UI["r_pos"])}</b> · {s["neu"]} {T(UI["r_neu"])} · '
                f'<b class="ng">{s["neg"]} {T(UI["r_neg"])}</b></div>')
    else:
        sent = ""
    summ = tri(view.get("summary"))
    quotes = "".join(f'<div class="quote">“{T(q)}”</div>' for q in view.get("quotes", []))
    us = (f'<div class="panel"><h3>{T(UI["r_us"])}</h3>{sent}'
          f'{"<p>" + T(summ) + "</p>" if summ["nl"] else ""}{quotes}'
          f'{"<p class=fine>" + T(UI["r_paraphr"]) + "</p>" if quotes else ""}'
          f'{"" if (tot or summ["nl"]) else "<p class=fine>–</p>"}</div>')
    side = f'<aside><div class="panel"><h3>{T(UI["r_themes"])}</h3>{bars}</div>{us}</aside>'
    return f'{kpis}<div class="grid {cls}"><div>{top_html}</div>{side}</div>'


def render_reddit_site() -> None:
    if not RDATA.exists():
        RDATA.mkdir(parents=True, exist_ok=True)
    rs = load_reddit_settings()
    settings = load_settings()
    weeks = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RDATA.glob("*.json"), reverse=True)]
    e = html.escape
    if weeks:
        cur = weeks[0]
        riser = None
        if len(weeks) > 1:
            prev = weeks[1].get("themes", {})
            best = None
            for k, v in cur.get("themes", {}).items():
                p = prev.get(k, 0)
                if v >= 5 and p >= 3:
                    ch = round(100 * (v - p) / p)
                    if ch > 0 and (best is None or ch > best[1]):
                        best = (k, ch)
            riser = best
        last30 = [w for w in weeks if not w.get("ai_failed") and w["date"] >= (dt.date.fromisoformat(cur["date"]) - dt.timedelta(days=27)).isoformat()]
        warn = (f'<div class="panel" style="margin-top:26px;border:2px solid var(--yellow);background:#fffaf0">'
                f'{T(UI["r_failed"])}</div>') if cur.get("ai_failed") else ""
        body = warn + (_reddit_block({**cur, "subs": cur.get("subs", [])}, rs, cur.get("mentions_7", 0), riser, "r7")
                + _reddit_block(_agg(last30 or [cur]), rs, cur.get("mentions_30", 0), None, "r30"))
        d = dt.date.fromisoformat(cur["date"])
        g = dt.datetime.fromisoformat(cur["generated_at"])
        foot = (f'{T(UI["made"])} {T({l: f"{fmt_date(g.date(), l)} {g:%H:%M}" for l in LANGS})} · '
                f'{cur.get("n_posts", 0)} posts · {e(cur.get("method", ""))}')
        kicker = f'{T(UI["week"])} {date_T(d)}'
    else:
        body = f'<div class="panel" style="margin-top:26px">{T(UI["r_nodata"])}</div>'
        foot, kicker = "", "Reddit"
    page = f"""<!DOCTYPE html>
<html lang="nl" data-lang="nl" data-range="7"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>Reddit-radar · {e(settings['site_title'])}</title><style>{CSS}{R_CSS}</style><script>{JS}{R_JS}</script></head>
<body class="wide">{topbar("", "reddit")}
<header class="hero"><div class="wrap"><div class="rhead"><div><div class="kicker">{kicker}</div>
<h1>{T(UI['r_title'])}</h1><p>{T(UI['r_sub'])}</p></div>
<div class="range"><button data-r="7">{T(UI['r_7'])}</button><button data-r="30">{T(UI['r_30'])}</button></div></div></div></header>
<main class="wrap">{body}<footer>{foot}</footer></main></body></html>"""
    (DOCS / "reddit.html").write_text(page, encoding="utf-8")
    log("Reddit-radar pagina gebouwd.")


# ---------------------------------------------------------------- AI-zichtbaarheid
# Stelt elke week dezelfde consumentenvragen aan Gemini en meet of Testaankoop genoemd
# of als bron gelinkt wordt. Toont het resultaat op ai.html.

AIDATA = DOCS / "ai" / "data"

UI.update({
    "tab_ai":    {"nl": "AI-zichtbaarheid", "fr": "Visibilité IA", "en": "AI visibility"},
    "a_title":   {"nl": "Raadt AI ons aan?", "fr": "L'IA nous recommande-t-elle ?", "en": "Does AI recommend us?"},
    "a_sub":     {"nl": "Elke week stellen we dezelfde consumentenvragen aan Gemini en meten we of Testaankoop genoemd wordt.",
                  "fr": "Chaque semaine, nous posons les mêmes questions de consommateurs à Gemini et mesurons si Test Achats est cité.",
                  "en": "Every week we ask Gemini the same consumer questions and measure whether Test Aankoop is mentioned."},
    "a_ment":    {"nl": "Testaankoop genoemd", "fr": "Test Achats cité", "en": "Test Aankoop mentioned"},
    "a_ment_s":  {"nl": "van {n} vragen", "fr": "sur {n} questions", "en": "of {n} questions"},
    "a_cite":    {"nl": "Als bron gelinkt", "fr": "Cité comme source", "en": "Linked as a source"},
    "a_cite_s":  {"nl": "in de bronnen van het antwoord", "fr": "dans les sources de la réponse", "en": "in the answer's sources"},
    "a_cite_na": {"nl": "niet gemeten (zonder Google Search)", "fr": "non mesuré (sans Google Search)", "en": "not measured (no Google Search)"},
    "a_comp":    {"nl": "Vaakst genoemd", "fr": "Le plus cité", "en": "Mentioned most"},
    "a_comp_s":  {"nl": "keer, buiten ons", "fr": "fois, hors nous", "en": "times, excluding us"},
    "a_trend":   {"nl": "Verschil met vorige week", "fr": "Différence vs semaine dernière", "en": "Change vs last week"},
    "a_trend_s": {"nl": "procentpunten", "fr": "points de pourcentage", "en": "percentage points"},
    "a_first":   {"nl": "eerste meting", "fr": "première mesure", "en": "first measurement"},
    "a_bytheme": {"nl": "Genoemd per thema", "fr": "Cité par thème", "en": "Mentioned per theme"},
    "a_sov":     {"nl": "Wie noemt de AI?", "fr": "Qui l'IA cite-t-elle ?", "en": "Who does the AI mention?"},
    "a_sov_s":   {"nl": "aantal vragen waarin elk merk of elke bron voorkomt",
                  "fr": "nombre de questions où chaque marque ou source apparaît",
                  "en": "number of questions where each brand or source appears"},
    "a_hist":    {"nl": "Verloop over de weken", "fr": "Évolution dans le temps", "en": "Over the weeks"},
    "a_qs":      {"nl": "Alle vragen", "fr": "Toutes les questions", "en": "All questions"},
    "a_yes":     {"nl": "Genoemd", "fr": "Cité", "en": "Mentioned"},
    "a_no":      {"nl": "Niet genoemd", "fr": "Pas cité", "en": "Not mentioned"},
    "a_src":     {"nl": "bron", "fr": "source", "en": "source"},
    "a_others":  {"nl": "Wel genoemd:", "fr": "Cités :", "en": "Mentioned instead:"},
    "a_answer":  {"nl": "Bekijk het antwoord van de AI", "fr": "Voir la réponse de l'IA", "en": "Show the AI's answer"},
    "a_grounded": {"nl": "Gemeten met Google Search (zoals Gemini op het web antwoordt).",
                   "fr": "Mesuré avec Google Search (comme Gemini répond sur le web).",
                   "en": "Measured with Google Search (as Gemini answers on the web)."},
    "a_ungrounded": {"nl": "Gemeten zonder Google Search: dit toont wat de AI uit zichzelf weet en aanraadt.",
                     "fr": "Mesuré sans Google Search : cela montre ce que l'IA sait et recommande d'elle-même.",
                     "en": "Measured without Google Search: this shows what the AI knows and recommends by itself."},
    "a_nodata":  {"nl": "Nog geen metingen. De meter vult zich na de eerste run.",
                  "fr": "Pas encore de mesures. Le compteur se remplit après la première exécution.",
                  "en": "No measurements yet. The meter fills up after the first run."},
    "a_note":    {"nl": "Eén meting per week, dus het kan wat schommelen. Kijk vooral naar de trend.",
                  "fr": "Une mesure par semaine, donc cela peut varier. Regardez surtout la tendance.",
                  "en": "One measurement per week, so it can fluctuate. Focus on the trend."},
})

THEME_FALLBACK = {"other": {"nl": "Algemeen", "fr": "Général", "en": "General"}}


def load_ai_config() -> tuple[dict, list[tuple[str, str]], tuple, list[tuple[str, re.Pattern]]]:
    st = json.loads((CONFIG / "ai_settings.json").read_text(encoding="utf-8"))
    qs = []
    for raw in (CONFIG / "ai_questions.txt").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "|" in line:
            th, q = (x.strip() for x in line.split("|", 1))
            qs.append((th, q))
    us, others = None, []
    for raw in (CONFIG / "ai_brands.txt").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "|" not in line:
            continue
        name, pats = (x.strip() for x in line.split("|", 1))
        rx = re.compile("|".join(p.strip() for p in pats.split(",") if p.strip()), re.I)
        if name.upper().startswith("ONS:"):
            us = (name[4:].strip(), rx)
        else:
            others.append((name, rx))
    return st, qs, us, others


class NoSearch(Exception):
    pass


def ask_gemini(q: str, model: str, grounded: bool) -> tuple[str, list[str]]:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    body = {"contents": [{"role": "user", "parts": [{"text": q}]}],
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 1200}}
    if grounded:
        body["tools"] = [{"google_search": {}}]
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", "x-goog-api-key": key})
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.loads(r.read())
            cand = (data.get("candidates") or [{}])[0]
            text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
            srcs = []
            for ch in (cand.get("groundingMetadata") or {}).get("groundingChunks", []) or []:
                w = ch.get("web") or {}
                srcs.append((w.get("title") or w.get("uri") or "").strip())
            return text, [s for s in srcs if s]
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="ignore")[:400]
            if grounded and (e.code in (400, 403) or re.search(r"search|ground|billing|not available|not supported", detail, re.I)):
                raise NoSearch(detail)
            if e.code in (429, 500, 503) and attempt < 2:
                time.sleep(25 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code}: {detail[:160]}")
    raise RuntimeError("geen antwoord")


def run_ai_visibility(now: dt.datetime) -> None:
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        log("AI-zichtbaarheid: geen GEMINI_API_KEY, overgeslagen.")
        return
    st, qs, us, others = load_ai_config()
    if not qs or not us:
        return
    AIDATA.mkdir(parents=True, exist_ok=True)
    grounded = bool(st.get("try_google_search", True))
    models = list(st["models"])
    log(f"AI-zichtbaarheid: {len(qs)} vragen stellen…")
    results = []
    for th, q in qs:
        text, srcs, used = None, [], None
        for model in list(models):
            try:
                text, srcs = ask_gemini(q, model, grounded)
                used = model
                break
            except NoSearch as e:
                log(f"  Google Search niet beschikbaar ({str(e)[:90]}…). Ik meet verder zonder.")
                grounded = False
                try:
                    text, srcs = ask_gemini(q, model, False)
                    used = model
                    break
                except Exception as e2:  # noqa: BLE001
                    log(f"  ! {model}: {e2}")
            except Exception as e:  # noqa: BLE001
                log(f"  ! {model}: {e}")
                if len(models) > 1:
                    models.remove(model)  # dit model werkt vandaag niet, volgende proberen
        if text is None:
            continue
        blob = text + " " + " ".join(srcs)
        found = [name for name, rx in others if rx.search(blob)]
        results.append({"theme": th, "q": q, "model": used,
                        "mentioned": bool(us[1].search(text)) or any(us[1].search(s) for s in srcs),
                        "cited": any(us[1].search(s) for s in srcs),
                        "brands": found, "sources": srcs[:8], "answer": text[:1500]})
        log(f"  {'✓' if results[-1]['mentioned'] else '·'} {q[:70]}")
        time.sleep(st.get("pause_seconds", 5))
    if not results:
        log("AI-zichtbaarheid: geen antwoorden gekregen.")
        return
    data = {"date": now.date().isoformat(), "generated_at": now.isoformat(timespec="minutes"),
            "grounded": grounded, "us": us[0], "results": results,
            "model": ", ".join(sorted({r["model"] for r in results if r.get("model")}))}
    (AIDATA / f"{now:%Y-%m-%d}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    render_ai_site()


A_CSS = """
.qa{border-top:1px solid var(--line);padding:14px 0}.qa:first-of-type{border-top:0}
.qa h4{margin:4px 0 6px;font-size:16px;line-height:1.35}
.pill{display:inline-block;font-size:12px;font-weight:800;border-radius:999px;padding:3px 10px}
.pill.y{background:#dcfce7;color:#166534}.pill.n{background:#fff1d6;color:#9a5b00}.pill.s{background:var(--sky2);color:var(--navy)}
.others{font-size:13px;color:var(--muted);margin:4px 0}
details{margin-top:6px}summary{cursor:pointer;font-size:13px;color:var(--navy);font-weight:600}
details pre{white-space:pre-wrap;font:13px/1.5 inherit;font-family:inherit;background:var(--grey);border-radius:10px;padding:12px;margin:8px 0 0;max-height:320px;overflow:auto}
.bar.us u{background:var(--yellow)}
.spark{width:100%;height:120px}
.method{font-size:13px;color:var(--soft);margin:-10px 0 18px}
"""


def render_ai_site() -> None:
    AIDATA.mkdir(parents=True, exist_ok=True)
    settings = load_settings()
    themes = {**load_reddit_settings()["themes"], **THEME_FALLBACK}
    tl = lambda k: T(themes.get(k, THEME_FALLBACK["other"]))
    weeks = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(AIDATA.glob("*.json"), reverse=True)]
    e = html.escape
    if not weeks:
        body, foot, kicker = f'<div class="panel" style="margin-top:26px">{T(UI["a_nodata"])}</div>', "", "AI"
    else:
        cur = weeks[0]
        R = cur["results"]
        n = len(R)
        pct = lambda w: round(100 * sum(r["mentioned"] for r in w["results"]) / max(1, len(w["results"])))
        p_now = pct(cur)
        cite = (f'<b>{round(100 * sum(r["cited"] for r in R) / n)}%</b><span class="ks">{T(UI["a_cite_s"])}</span>'
                if cur.get("grounded") else f'<b>–</b><span class="ks">{T(UI["a_cite_na"])}</span>')
        counts: dict[str, int] = {}
        for r in R:
            for b in r["brands"]:
                counts[b] = counts.get(b, 0) + 1
        top_other = max(counts.items(), key=lambda kv: kv[1], default=None)
        if len(weeks) > 1:
            d = p_now - pct(weeks[1])
            trend = f'<b class="{"good" if d >= 0 else ""}">{"+" if d >= 0 else ""}{d}</b><span class="ks">{T(UI["a_trend_s"])}</span>'
        else:
            trend = f'<b>–</b><span class="ks">{T(UI["a_first"])}</span>'
        kpis = (f'<div class="kpis">'
                f'<div class="kpi"><small>{T(UI["a_ment"])}</small><b class="good">{p_now}%</b>'
                f'<span class="ks">{T({l: UI["a_ment_s"][l].format(n=n) for l in LANGS})}</span></div>'
                f'<div class="kpi"><small>{T(UI["a_cite"])}</small>{cite}</div>'
                f'<div class="kpi hot"><small>{T(UI["a_comp"])}</small><b>{e(top_other[0]) if top_other else "–"}</b>'
                f'<span class="ks">{top_other[1] if top_other else 0} {T(UI["a_comp_s"])}</span></div>'
                f'<div class="kpi"><small>{T(UI["a_trend"])}</small>{trend}</div></div>')
        method = f'<p class="method">{T(UI["a_grounded"] if cur.get("grounded") else UI["a_ungrounded"])} {T(UI["a_note"])}</p>'
        # per thema
        th_tot: dict[str, list[int]] = {}
        for r in R:
            th_tot.setdefault(r["theme"], [0, 0])
            th_tot[r["theme"]][0] += r["mentioned"]
            th_tot[r["theme"]][1] += 1
        tb = "".join(
            f'<div class="bar"><div>{tl(k)}<span>{m}/{t}</span></div><i><u style="width:{round(100 * m / t)}%"></u></i></div>'
            for k, (m, t) in sorted(th_tot.items(), key=lambda kv: -kv[1][0] / kv[1][1]))
        # share of voice (wij + anderen)
        sov = [(us_name := cur.get("us", "Testaankoop"), sum(r["mentioned"] for r in R), True)] + \
              [(k, v, False) for k, v in sorted(counts.items(), key=lambda kv: -kv[1])[:10]]
        mx = max([v for _, v, _ in sov] + [1])
        sb = "".join(f'<div class="bar{" us" if isus else ""}"><div>{e(k)}<span>{v}</span></div>'
                     f'<i><u style="width:{round(100 * v / mx)}%"></u></i></div>' for k, v, isus in sov)
        # verloop
        hist = ""
        if len(weeks) > 1:
            pts = list(reversed([(w["date"], pct(w)) for w in weeks[:12]]))
            W, H = 300, 110
            step = W / max(1, len(pts) - 1)
            xy = [(round(i * step, 1), round(H - 10 - (H - 20) * v / 100, 1)) for i, (_, v) in enumerate(pts)]
            poly = " ".join(f"{x},{y}" for x, y in xy)
            dots = "".join(f'<circle cx="{x}" cy="{y}" r="3.5" fill="#005a9a"><title>{d}: {v}%</title></circle>'
                           for (x, y), (d, v) in zip(xy, pts))
            hist = (f'<div class="panel"><h3>{T(UI["a_hist"])}</h3><svg class="spark" viewBox="-6 0 {W + 12} {H}" preserveAspectRatio="none">'
                    f'<polyline points="{poly}" fill="none" stroke="#005a9a" stroke-width="2.5"/>{dots}</svg>'
                    f'<p class="fine">{pts[0][0]} → {pts[-1][0]}</p></div>')
        # vragen
        qrows = []
        for r in sorted(R, key=lambda r: (r["mentioned"], r["theme"])):
            pill = (f'<span class="pill y">✓ {T(UI["a_yes"])}</span>' if r["mentioned"]
                    else f'<span class="pill n">✗ {T(UI["a_no"])}</span>')
            if r.get("cited"):
                pill += f' <span class="pill s">🔗 {T(UI["a_src"])}</span>'
            oth = (f'<div class="others">{T(UI["a_others"])} {e(", ".join(r["brands"]))}</div>' if r["brands"] else "")
            qrows.append(f'<div class="qa"><div class="qmeta"><span class="tag">{tl(r["theme"])}</span> {pill}</div>'
                         f'<h4>{e(r["q"])}</h4>{oth}<details><summary>{T(UI["a_answer"])}</summary>'
                         f'<pre>{e(r["answer"])}</pre></details></div>')
        main = f'<div class="panel"><h3>{T(UI["a_qs"])}</h3>{"".join(qrows)}</div>'
        side = (f'<aside><div class="panel"><h3>{T(UI["a_bytheme"])}</h3>{tb}</div>'
                f'<div class="panel"><h3>{T(UI["a_sov"])}</h3><p class="fine" style="margin-top:-8px">{T(UI["a_sov_s"])}</p>{sb}</div>'
                f'{hist}</aside>')
        body = f'{kpis}{method}<div class="grid"><div>{main}</div>{side}</div>'
        g = dt.datetime.fromisoformat(cur["generated_at"])
        foot = (f'{T(UI["made"])} {T({l: f"{fmt_date(g.date(), l)} {g:%H:%M}" for l in LANGS})} · '
                f'{n} vragen · {e(cur.get("model", ""))}')
        kicker = f'{T(UI["week"])} {date_T(dt.date.fromisoformat(cur["date"]))}'
    page = f"""<!DOCTYPE html>
<html lang="nl" data-lang="nl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>AI-zichtbaarheid · {e(settings['site_title'])}</title><style>{CSS}{R_CSS}{A_CSS}</style><script>{JS}</script></head>
<body class="wide">{topbar("", "ai")}
<header class="hero"><div class="wrap"><div class="kicker">{kicker}</div>
<h1>{T(UI['a_title'])}</h1><p>{T(UI['a_sub'])}</p></div></header>
<main class="wrap">{body}<footer>{foot}</footer></main></body></html>"""
    (DOCS / "ai.html").write_text(page, encoding="utf-8")
    log("AI-zichtbaarheid pagina gebouwd.")


# ---------------------------------------------------------------- main

def main() -> int:
    settings = load_settings()
    now = dt.datetime.now(TZ)
    for p in (DOCS, ARCHIVE, DATA):
        p.mkdir(parents=True, exist_ok=True)
    if os.environ.get("RENDER_ONLY") == "1":
        render_site(settings)
        render_reddit_site()
        render_ai_site()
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
    try:  # Reddit-radar: een fout hier mag de digest nooit breken
        run_reddit(settings, now)
    except Exception as e:  # noqa: BLE001
        log(f"! Reddit-radar mislukt: {e}")
    try:  # AI-zichtbaarheid: ook hier mag een fout de rest nooit breken
        run_ai_visibility(now)
    except Exception as e:  # noqa: BLE001
        log(f"! AI-zichtbaarheid mislukt: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
