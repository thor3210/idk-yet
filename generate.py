"""Maakt elke ochtend data.json met het nieuws van de dag, via Gemini + Google Search.

Nodig: omgevingsvariabele GEMINI_API_KEY (in GitHub: Settings > Secrets > Actions).
Optioneel: GEMINI_MODEL (standaard hieronder).
"""
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

from google import genai
from google.genai import types

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
CATS = ["België", "Dichtbij", "Wereld", "Europa", "Geld", "Tech", "Sport"]
DAGEN = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"]
MAANDEN = ["januari", "februari", "maart", "april", "mei", "juni", "juli",
           "augustus", "september", "oktober", "november", "december"]

nu = datetime.now(ZoneInfo("Europe/Brussels"))
datum = f"{DAGEN[nu.weekday()]} {nu.day} {MAANDEN[nu.month - 1]} {nu.year}"

PROMPT = f"""Vandaag is het {datum}. Je maakt een dagelijkse nieuwsdigest voor Thor,
een student van 20 uit Kortrijk (België). Hij leest dit 's ochtends op de trein op zijn gsm.

Zoek met Google Search het belangrijkste nieuws van de afgelopen 24 uur.
Kies 8 tot 10 verhalen, ongeveer:
- 2 à 3 België (bronnen zoals VRT NWS, De Standaard, HLN, Het Nieuwsblad)
- 1 "Dichtbij": West-Vlaanderen, Kortrijk of Gent (laat weg als er niets is)
- 2 Wereld, 1 Europa, 1 Geld (economie, prijzen, je portemonnee)
- 1 Tech, 1 Sport (vooral Belgisch voetbal)
Enkel echt nieuws van de laatste 24 uur. Blijf neutraal bij politiek.

Schrijf in het Nederlands (Vlaams), eenvoudige taal, in je eigen woorden.
Antwoord ENKEL met één JSON-blok in deze vorm, niets anders:
```json
{{"stories": [
  {{"cat": "een van {CATS}",
    "titel": "korte kop, max 8 woorden",
    "tekst": ["alinea 1, max 35 woorden", "alinea 2, max 35 woorden"],
    "waarom": "1 zin: waarom dit een jonge Belg aangaat",
    "bron": "naam van de nieuwsbron"}}
]}}
```"""


def haal_json(tekst: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", tekst, re.S) or re.search(r"(\{.*\})", tekst, re.S)
    if not m:
        raise ValueError("Geen JSON gevonden in antwoord:\n" + tekst[:500])
    return json.loads(m.group(1))


def bronnen_per_verhaal(resp, stories):
    """Koppel de echte Google-zoekresultaten aan het juiste verhaal."""
    try:
        meta = resp.candidates[0].grounding_metadata
        chunks = meta.grounding_chunks or []
        supports = meta.grounding_supports or []
    except (AttributeError, IndexError):
        return
    for s in stories:
        tekst = " ".join([s.get("titel", "")] + s.get("tekst", []) + [s.get("waarom", "")])
        gevonden = []
        for sup in supports:
            stuk = (sup.segment.text or "").strip()
            if len(stuk) > 15 and stuk[:60] in tekst:
                for i in sup.grounding_chunk_indices or []:
                    if i < len(chunks) and chunks[i].web and i not in gevonden:
                        gevonden.append(i)
        s["bronnen"] = [{"n": chunks[i].web.title or s.get("bron", "Bron"), "u": chunks[i].web.uri}
                        for i in gevonden[:2]]


def main():
    client = genai.Client()  # leest GEMINI_API_KEY
    resp = client.models.generate_content(
        model=MODEL,
        contents=PROMPT,
        config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]),
    )
    data = haal_json(resp.text)
    stories = [s for s in data.get("stories", []) if s.get("titel") and s.get("tekst")]
    if len(stories) < 4:
        sys.exit("Te weinig verhalen ontvangen, data.json niet aangepast.")
    for s in stories:
        if s.get("cat") not in CATS:
            s["cat"] = "Wereld"
        if isinstance(s.get("tekst"), str):
            s["tekst"] = [s["tekst"]]
    bronnen_per_verhaal(resp, stories)
    for s in stories:  # geen echte link gevonden? dan een zoeklink
        if not s.get("bronnen"):
            q = urllib.parse.quote(s["titel"])
            s["bronnen"] = [{"n": s.get("bron") or "Zoek dit verhaal",
                             "u": f"https://news.google.com/search?q={q}&hl=nl&gl=BE"}]
        s.pop("bron", None)

    out = {"datum": datum, "bijgewerkt": nu.strftime("%d/%m · %Hu%M"), "stories": stories}
    with open("docs/data.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"OK: {len(stories)} verhalen voor {datum}")


if __name__ == "__main__":
    main()
