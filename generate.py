"""Maakt elke ochtend docs/data.json met het nieuws van de dag.

Werkwijze (gratis): nieuws ophalen via RSS-feeds -> Gemini kiest en vat samen.
Nodig: GEMINI_API_KEY (GitHub: Settings > Secrets and variables > Actions).
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import feedparser

MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash", "gemini-2.5-flash-lite"]
CATS = ["België", "Dichtbij", "Wereld", "Europa", "Geld", "Tech", "Sport"]

# Pas deze lijst gerust aan. Een feed die niet werkt, wordt gewoon overgeslagen.
FEEDS = [
    ("VRT NWS", "https://www.vrt.be/vrtnws/nl.rss.articles.xml"),
    ("Google Nieuws België", "https://news.google.com/rss?hl=nl&gl=BE&ceid=BE:nl"),
    ("Regio", "https://news.google.com/rss/search?q=Kortrijk+OR+%22West-Vlaanderen%22+OR+Gent+when:1d&hl=nl&gl=BE&ceid=BE:nl"),
    ("Economie", "https://news.google.com/rss/search?q=economie+OR+prijzen+OR+koopkracht+when:1d&hl=nl&gl=BE&ceid=BE:nl"),
    ("Sporza", "https://sporza.be/nl.rss.xml"),
    ("Tweakers", "https://feeds.feedburner.com/tweakers/mixed"),
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("Euronews", "https://www.euronews.com/rss?level=theme&name=news"),
]

DAGEN = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"]
MAANDEN = ["januari", "februari", "maart", "april", "mei", "juni", "juli",
           "augustus", "september", "oktober", "november", "december"]
nu = datetime.now(ZoneInfo("Europe/Brussels"))
datum = f"{DAGEN[nu.weekday()]} {nu.day} {MAANDEN[nu.month - 1]} {nu.year}"


def log(m):
    print(m, flush=True)


def haal_artikels():
    grens = datetime.now(timezone.utc) - timedelta(hours=30)
    arts = []
    for naam, url in FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 nieuws-stories"})
            with urllib.request.urlopen(req, timeout=30) as r:
                feed = feedparser.parse(r.read())
        except Exception as e:  # noqa: BLE001
            log(f"  ! feed {naam} overgeslagen: {e}")
            continue
        n = 0
        for it in feed.entries[:40]:
            t = it.get("published_parsed") or it.get("updated_parsed")
            if t and datetime(*t[:6], tzinfo=timezone.utc) < grens:
                continue
            samenvatting = re.sub(r"<[^>]+>", " ", it.get("summary", ""))[:300]
            arts.append({"id": len(arts), "bron": naam, "titel": it.get("title", "").strip(),
                         "tekst": re.sub(r"\s+", " ", samenvatting).strip(), "link": it.get("link", "")})
            n += 1
        log(f"  {naam}: {n} artikels")
    return arts


def vraag_gemini(prompt):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        sys.exit("GEMINI_API_KEY ontbreekt.")
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"}}
    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for poging in range(2):
            try:
                req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                             headers={"Content-Type": "application/json", "x-goog-api-key": key})
                with urllib.request.urlopen(req, timeout=180) as r:
                    data = json.loads(r.read())
                parts = data["candidates"][0]["content"]["parts"]
                tekst = "".join(p.get("text", "") for p in parts)
                log(f"AI gelukt met {model}")
                return json.loads(tekst)
            except urllib.error.HTTPError as e:
                log(f"  ! {model} HTTP {e.code}: {e.read().decode(errors='ignore')[:150]}")
                if e.code in (429, 500, 503) and poging == 0:
                    time.sleep(30)
                    continue
                break
            except Exception as e:  # noqa: BLE001
                log(f"  ! {model}: {str(e)[:150]}")
                break
    sys.exit("Geen enkel model gaf een bruikbaar antwoord. Het nieuws van gisteren blijft staan.")


def main():
    arts = haal_artikels()
    if len(arts) < 10:
        sys.exit("Te weinig artikels gevonden.")
    lijst = "\n".join(f"[{a['id']}] ({a['bron']}) {a['titel']} — {a['tekst']}" for a in arts)
    prompt = f"""Vandaag is het {datum}. Je maakt een dagelijkse nieuwsdigest voor Thor,
een student van 20 uit Kortrijk (België) die dit 's ochtends op zijn gsm leest.

Hieronder staan de artikels van het afgelopen etmaal, elk met een nummer.
Kies er de 8 à 10 belangrijkste, ongeveer:
2 à 3 België, 1 Dichtbij (Kortrijk/West-Vlaanderen/Gent, alleen als er iets is),
2 Wereld, 1 Europa, 1 Geld, 1 Tech, 1 Sport (vooral Belgisch voetbal).
Voeg artikels over hetzelfde onderwerp samen. Blijf neutraal bij politiek.
Schrijf in het Nederlands (Vlaams), eenvoudige taal, in je eigen woorden.

Geef JSON: {{"stories": [{{
  "cat": een van {CATS},
  "titel": korte kop (max 8 woorden),
  "tekst": [alinea 1 (max 35 woorden), alinea 2 (max 35 woorden)],
  "waarom": 1 zin waarom dit een jonge Belg aangaat,
  "ids": [1 of 2 nummers van de gebruikte artikels]
}}]}}

ARTIKELS:
{lijst}"""
    data = vraag_gemini(prompt)
    stories = [s for s in data.get("stories", []) if s.get("titel") and s.get("tekst")]
    if len(stories) < 4:
        sys.exit("Te weinig verhalen ontvangen, data.json niet aangepast.")
    for s in stories:
        if s.get("cat") not in CATS:
            s["cat"] = "Wereld"
        if isinstance(s.get("tekst"), str):
            s["tekst"] = [s["tekst"]]
        ids = [i for i in s.pop("ids", []) if isinstance(i, int) and 0 <= i < len(arts)]
        s["bronnen"] = [{"n": arts[i]["bron"], "u": arts[i]["link"]} for i in ids[:2] if arts[i]["link"]]

    out = {"datum": datum, "bijgewerkt": nu.strftime("%d/%m · %Hu%M"), "stories": stories}
    with open("docs/data.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    log(f"OK: {len(stories)} verhalen voor {datum}")


if __name__ == "__main__":
    main()
