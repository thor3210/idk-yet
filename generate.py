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

MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest"]
CATS = ["België", "Dichtbij", "Wereld", "Europa", "Samenleving", "Cultuur & Media", "Geld", "Tech", "Sport"]

# Pas deze lijst gerust aan. Een feed die niet werkt, wordt gewoon overgeslagen.
FEEDS = [
    ("VRT NWS", "https://www.vrt.be/vrtnws/nl.rss.articles.xml"),
    ("Google Nieuws België", "https://news.google.com/rss?hl=nl&gl=BE&ceid=BE:nl"),
    ("Regio", "https://news.google.com/rss/search?q=Kortrijk+OR+%22West-Vlaanderen%22+OR+Gent+when:1d&hl=nl&gl=BE&ceid=BE:nl"),
    ("Economie", "https://news.google.com/rss/search?q=economie+OR+prijzen+OR+koopkracht+when:1d&hl=nl&gl=BE&ceid=BE:nl"),
    ("Sporza", "https://sporza.be/nl.rss.xml"),
    ("Cultuur & media", "https://news.google.com/rss/search?q=film+OR+muziek+OR+serie+OR+influencer+OR+game+OR+PlayStation+when:1d&hl=nl&gl=BE&ceid=BE:nl"),
    ("Samenleving", "https://news.google.com/rss/search?q=jongeren+OR+studenten+OR+school+when:1d&hl=nl&gl=BE&ceid=BE:nl"),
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
    haal_nwsnwsnws(arts)
    return arts


NWS_HOME = "https://www.vrt.be/nwsnwsnws/nl"


def haal_nwsnwsnws(arts, max_posts=15):
    """Haal de recente posts van nws.nws.nws (VRT NWS voor jongeren) op: geen RSS, dus via de site."""
    try:
        req = urllib.request.Request(NWS_HOME, headers={"User-Agent": "Mozilla/5.0 nieuws-stories"})
        with urllib.request.urlopen(req, timeout=30) as r:
            html = r.read().decode("utf-8", errors="ignore")
    except Exception as e:  # noqa: BLE001
        log(f"  ! nws.nws.nws overgeslagen: {e}")
        return
    gisteren = (nu - timedelta(days=2)).strftime("%Y/%m/%d")
    links = []
    for m in re.finditer(r'(/nwsnwsnws/nl/post/(\d{4}/\d{2}/\d{2})/[^"\'?#\s<>]+?/?)(?=["\'?#\s<>])', html):
        url, dag = "https://www.vrt.be" + m.group(1), m.group(2)
        if dag >= gisteren and url not in links:
            links.append(url)
    n = 0
    for url in links[:max_posts]:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 nieuws-stories"})
            with urllib.request.urlopen(req, timeout=25) as r:
                page = r.read(600_000).decode("utf-8", errors="ignore")
        except Exception:  # noqa: BLE001
            continue
        def meta(prop):
            mm = re.search(r'<meta[^>]+(?:property|name)="%s"[^>]+content="([^"]*)"' % prop, page)
            return re.sub(r"\s+", " ", mm.group(1)).strip() if mm else ""
        titel = meta("og:title") or url.rstrip("/").split("/")[-1]
        tekst = meta("og:description")
        arts.append({"id": len(arts), "bron": "nws.nws.nws", "titel": titel, "tekst": tekst[:300], "link": url})
        n += 1
    log(f"  nws.nws.nws: {n} posts")


def artikel_tekst(url):
    """Haal de leesbare tekst van een artikel op (enkel als input voor Gemini, niet om te publiceren)."""
    if not url or "news.google.com" in url:
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 nieuws-stories"})
        with urllib.request.urlopen(req, timeout=25) as r:
            html = r.read(800_000).decode("utf-8", errors="ignore")
    except Exception:  # noqa: BLE001
        return ""
    html = re.sub(r"(?is)<(script|style|nav|footer|header|aside)[^>]*>.*?</\1>", " ", html)
    paras = [re.sub(r"<[^>]+>", " ", p) for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", html)]
    paras = [re.sub(r"\s+", " ", p).strip() for p in paras]
    paras = [p for p in paras if len(p) > 60 and "cookie" not in p.lower()]
    return " ".join(paras)[:3500]


def maak_meer(stories, arts):
    """Per verhaal een langere uitleg in eigen woorden, in groepjes van 5 (kortere antwoorden = minder fouten)."""
    for start in range(0, len(stories), 5):
        groep = list(enumerate(stories))[start:start + 5]
        blokken = []
        for i, s in groep:
            bron = ""
            for nr in s.get("_ids", []):
                bron = artikel_tekst(arts[nr]["link"])
                if bron:
                    break
            if not bron:
                bron = " ".join(arts[nr]["tekst"] for nr in s.get("_ids", []))
            blokken.append(f"### VERHAAL {i}: {s['titel']}\nKorte versie: {' '.join(s['tekst'])}\nBRONTEKST: {bron}")
        prompt = f"""Schrijf voor elk verhaal hieronder een langere uitleg voor een student van 20,
in het Nederlands (Vlaams), eenvoudige en levendige taal, VOLLEDIG in je eigen woorden.
Neem nooit zinnen letterlijk over uit de brontekst. Gebruik enkel feiten die in de brontekst
of korte versie staan; verzin niets. Weinig info? Schrijf dan minder.

Per verhaal 3 alinea's van elk 40 à 70 woorden:
1) wat er precies gebeurd is, 2) de achtergrond / context, 3) wat er nu volgt of wat het betekent.

Geef JSON met het verhaalnummer als sleutel, bijvoorbeeld:
{{"meer": {{"{groep[0][0]}": ["alinea 1", "alinea 2", "alinea 3"]}}}}

{chr(10).join(blokken)}"""
        data = vraag_gemini(prompt, stop=False)
        meer = data.get("meer", data) if isinstance(data, dict) else data
        if isinstance(meer, list):  # soms een lijst in plaats van een woordenboek
            meer = {str(i): m for (i, _), m in zip(groep, meer)}
        if not isinstance(meer, dict):
            log(f"  ! langere uitleg: onverwacht antwoord ({type(data).__name__})")
            continue
        for i, s in groep:
            m = meer.get(str(i)) or meer.get(f"VERHAAL {i}")
            if isinstance(m, dict):
                m = list(m.values())
            if isinstance(m, str):
                m = [x for x in m.split("\n") if x.strip()]
            if isinstance(m, list) and m:
                s["meer"] = [str(x) for x in m][:4]
    log(f"Langere uitleg voor {sum(1 for s in stories if s.get('meer'))} van {len(stories)} verhalen")

def vraag_gemini(prompt, stop=True):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        sys.exit("GEMINI_API_KEY ontbreekt.")
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.4, "responseMimeType": "application/json"}}
    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for poging in range(4):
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
                if e.code in (429, 500, 503) and poging < 3:
                    time.sleep(30 * (poging + 1))
                    continue
                break
            except Exception as e:  # noqa: BLE001
                log(f"  ! {model}: {str(e)[:150]}")
                break
    if not stop:
        return None
    sys.exit("Geen enkel model gaf een bruikbaar antwoord. Het nieuws van gisteren blijft staan.")


def main():
    try:
        with open("docs/data.json", encoding="utf-8") as f:
            if json.load(f).get("datum") == datum and os.environ.get("FORCE") != "1":
                log("Het nieuws van vandaag staat er al, niets te doen.")
                return
    except Exception:  # noqa: BLE001
        pass
    arts = haal_artikels()
    if len(arts) < 10:
        sys.exit("Te weinig artikels gevonden.")
    lijst = "\n".join(f"[{a['id']}] ({a['bron']}) {a['titel']} — {a['tekst']}" for a in arts)
    prompt = f"""Vandaag is het {datum}. Je maakt een dagelijkse nieuwsdigest voor Thor,
een student van 20 uit Kortrijk (België) die dit 's ochtends op zijn gsm leest.

Hieronder staan de artikels van het afgelopen etmaal, elk met een nummer.
Kies er 12 à 15 uit, ongeveer:
3 België, 1 Dichtbij (Kortrijk/West-Vlaanderen/Gent, alleen als er iets is),
2 Wereld, 1 Europa, 2 Samenleving (wat jongeren raakt: school, werk, sociale media, opvallende verhalen),
2 Cultuur & Media (films, series, muziek, games, influencers, overlijdens van bekende mensen),
1 Geld, 1 Tech, 1 à 2 Sport (vooral Belgisch voetbal).
Artikels van "nws.nws.nws" (het jongerennieuws van VRT NWS) zijn extra relevant: neem de
interessantste daarvan zeker mee. Voeg artikels over hetzelfde onderwerp samen. Blijf neutraal bij politiek.

Schrijf in de stijl van nws.nws.nws: in het Nederlands (Vlaams), eenvoudig, direct en levendig,
alsof je het aan een leeftijdsgenoot uitlegt, in je eigen woorden.
Koppen zijn kort en pakkend; mag een vraag of een opvallend detail zijn ("Wie was Clint Eastwood?"),
maar nooit misleidend of clickbait. De eerste alinea vertelt meteen het nieuws.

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
        s["_ids"] = ids[:2]
    maak_meer(stories, arts)
    for s in stories:
        s.pop("_ids", None)

    out = {"datum": datum, "bijgewerkt": nu.strftime("%d/%m · %Hu%M"), "stories": stories}
    with open("docs/data.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    log(f"OK: {len(stories)} verhalen voor {datum}")


if __name__ == "__main__":
    main()
