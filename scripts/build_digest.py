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

CSS = """
:root{--bg:#f6f5f2;--card:#fff;--ink:#1d1d1f;--muted:#6b6b70;--line:#e6e4df;--accent:#0b5cad;--hot:#c2410c;--chip:#eef3fa}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--card:#1d1d20;--ink:#ededef;--muted:#9c9ca3;--line:#2c2c31;--accent:#6aa9ff;--hot:#fb923c;--chip:#1f2a3a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:28px 20px 64px}
.t{display:none}html[data-lang="nl"] .t.nl,html[data-lang="fr"] .t.fr,html[data-lang="en"] .t.en{display:inline}
.langs{display:flex;justify-content:flex-end;gap:4px;margin-bottom:16px}
.langs button{font:600 13px system-ui,sans-serif;letter-spacing:.04em;padding:6px 11px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--muted);cursor:pointer}
.langs button:hover{color:var(--ink)}
html[data-lang="nl"] .langs button[data-l="nl"],html[data-lang="fr"] .langs button[data-l="fr"],html[data-lang="en"] .langs button[data-l="en"]{background:var(--accent);border-color:var(--accent);color:#fff}
header .kicker{font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
header h1{font-size:34px;line-height:1.15;margin:6px 0 4px}header p{margin:0;color:var(--muted)}
.tldr{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent);border-radius:10px;padding:16px 18px;margin:28px 0 8px}
.tldr b{display:block;font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--accent);margin-bottom:4px}
h2{font-size:15px;text-transform:uppercase;letter-spacing:.07em;color:var(--muted);margin:36px 0 12px;border-bottom:1px solid var(--line);padding-bottom:8px}
.item{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin-bottom:12px}
.item h3{margin:0 0 6px;font-size:18px;line-height:1.3}.item h3 a{color:var(--ink);text-decoration:none}.item h3 a:hover{color:var(--accent);text-decoration:underline}
.item p{margin:0 0 6px}.why{color:var(--ink)}.why b{font-weight:600;color:var(--accent)}
.meta{font-size:13px;color:var(--muted)}.must{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--hot);margin-bottom:4px}
.archive{margin-top:48px}.archive ul{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:8px}
.archive a{display:inline-block;padding:6px 10px;border-radius:8px;background:var(--chip);color:var(--accent);text-decoration:none;font-size:14px}
.archive a.cur{background:var(--accent);color:#fff}
footer{margin-top:40px;font-size:12px;color:var(--muted)}
"""

# Kiest de taal: ?lang=fr in de link > eerder gekozen > taal van de browser > NL.
JS = """
(function(){var L=["nl","fr","en"],h=document.documentElement;
function set(l,save){h.setAttribute("data-lang",l);h.lang=l;if(save){try{localStorage.setItem("digest-lang",l)}catch(e){}}}
var q=(new URLSearchParams(location.search).get("lang")||"").toLowerCase(),s=null;
try{s=localStorage.getItem("digest-lang")}catch(e){}
var b=(navigator.language||"nl").slice(0,2).toLowerCase();
set(L.indexOf(q)>-1?q:L.indexOf(s)>-1?s:L.indexOf(b)>-1?b:"nl",L.indexOf(q)>-1);
document.addEventListener("click",function(e){var t=e.target.closest("[data-l]");if(t)set(t.getAttribute("data-l"),true)});})();
"""


def render_page(digest: dict, all_dates: list[str], settings: dict, current: str, prefix: str) -> str:
    e = html.escape
    d = dt.date.fromisoformat(digest["date"])
    parts = []
    for cat in settings["categories"]:
        its = [i for i in digest["items"] if i["category"] == cat]
        if not its:
            continue
        its.sort(key=lambda i: i["priority"])
        parts.append(f"<h2>{T({l: CAT_I18N.get(cat, {}).get(l, cat) for l in LANGS})}</h2>")
        for i in its:
            pub = dt.datetime.fromisoformat(i["published"]).date()
            head, summ_t, why_t = tri(i["headline"]), tri(i["summary"]), tri(i["why"])
            must = f'<div class="must">{T(UI["must"])}</div>' if i["priority"] == 1 else ""
            why = (f'<p class="why"><b>{T(UI["why"])}</b> {T(why_t)}</p>' if why_t["nl"] else "")
            summ = f"<p>{T(summ_t)}</p>" if summ_t["nl"] else ""
            parts.append(
                f'<article class="item">{must}<h3><a href="{e(i["url"])}" target="_blank" rel="noopener">'
                f'{T(head)}</a></h3>{summ}{why}'
                f'<div class="meta">{e(i["source"])} · {date_T(pub)}</div></article>')
    links = "".join(
        f'<li><a class="{"cur" if x == current else ""}" href="{prefix}archive/{x}.html">'
        f'{date_T(dt.date.fromisoformat(x))}</a></li>' for x in all_dates)
    if digest.get("generated_at"):
        g = dt.datetime.fromisoformat(digest["generated_at"])
        made = T({l: f"{fmt_date(g.date(), l)} {g:%H:%M}" for l in LANGS})
    else:
        made = e(digest.get("generated", ""))
    return f"""<!DOCTYPE html>
<html lang="nl" data-lang="nl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(settings['site_title'])} · {nl_date(d)}</title><style>{CSS}</style><script>{JS}</script></head>
<body><div class="wrap">
<nav class="langs" aria-label="Taal / Langue / Language"><button data-l="nl">NL</button><button data-l="fr">FR</button><button data-l="en">EN</button></nav>
<header><div class="kicker">{T(UI['week'])} {date_T(d)}</div><h1>{e(settings['site_title'])}</h1><p>{T(UI['subtitle'])}</p></header>
<div class="tldr"><b>{T(UI['tldr'])}</b>{T(tri(digest['tldr']))}</div>
{''.join(parts)}
<section class="archive"><h2>{T(UI['archive'])}</h2><ul>{links}</ul></section>
<footer>{T(UI['made'])} {made} · {len(digest['items'])} {T(UI['chosen'])} {digest['candidates']} · {e(digest['method'])}</footer>
</div></body></html>"""


def render_site(settings: dict) -> None:
    dates = sorted((p.stem for p in DATA.glob("*.json")), reverse=True)
    if not dates:
        return
    for x in dates:
        dg = json.loads((DATA / f"{x}.json").read_text(encoding="utf-8"))
        (ARCHIVE / f"{x}.html").write_text(render_page(dg, dates, settings, x, "../"), encoding="utf-8")
    latest = json.loads((DATA / f"{dates[0]}.json").read_text(encoding="utf-8"))
    (DOCS / "index.html").write_text(render_page(latest, dates, settings, dates[0], ""), encoding="utf-8")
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
