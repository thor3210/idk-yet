# Nieuws-stories

Elke ochtend om 6u36 zoekt Gemini het nieuws van de dag op en zet het in `data.json`.
De pagina `docs/index.html` toont dat als Instagram-achtige stories op je gsm.

## Zo zet je het op (± 10 minuten)

1. **Gemini API key**: ga naar https://aistudio.google.com/apikey en maak een key.
2. **Repo**: maak op GitHub een nieuwe **public** repository (bv. `nieuws-stories`)
   en upload alle bestanden uit deze map (ook de map `.github`!).
3. **Key toevoegen**: in je repo: Settings → Secrets and variables → Actions →
   New repository secret. Naam: `GEMINI_API_KEY`, waarde: je key.
4. **Website aanzetten**: Settings → Pages → Source: "Deploy from a branch",
   branch `main`, map `/docs` → Save.
   Na een minuutje staat je site op `https://thor3210.github.io/dgknws77077/`.
5. **Testen**: tab Actions → "Dagelijkse nieuws-stories" → Run workflow.
   Groen vinkje = gelukt, refresh je site.
6. Zet de link op het beginscherm van je gsm (Delen → Zet op beginscherm).

## Aanpassen
- Andere rubrieken of aantal verhalen: pas de tekst `PROMPT` in `generate.py` aan.
- Ander uur: pas `cron` aan in `.github/workflows/dagelijks.yml` (tijd is in UTC).
- Andere nieuwsbronnen: pas de lijst `FEEDS` in `generate.py` aan.
- Andere modellen: pas `MODELS` in `generate.py` aan.

Lukt een dag niet (bv. Gemini geeft rommel terug), dan blijft het nieuws van gisteren gewoon staan.
