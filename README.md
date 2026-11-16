# Innovation Weekly: automatische digest

Elke maandag rond 6:00 (Brussel) gebeurt automatisch het volgende:
1. GitHub haalt de artikels van de voorbije week op uit de bronnen in `config/feeds.txt`.
2. Google Gemini (gratis) kiest de belangrijkste en vat ze kort samen.
3. De website wordt bijgewerkt, en oude weken blijven in het archief staan.

Kosten: **€0**. Er is geen Claude-account voor nodig.

---

## Eenmalig instellen (± 15 minuten)

### 1. Gratis Gemini-sleutel halen
1. Ga naar **https://aistudio.google.com/apikey** en log in met je Google-account.
2. Klik op **Create API key** en kopieer de sleutel (begint met `AIza…`).
   Er is geen bankkaart nodig. Maak **geen** betaald account aan, dan blijft het gratis.

### 2. GitHub-repository maken
1. Maak een gratis account op **https://github.com** (als je er nog geen hebt).
2. Klik rechtsboven op **+ → New repository**.
   - Naam: `weekly-digest`
   - Kies **Public**. Dat is nodig voor gratis GitHub Pages; er staat alleen publiek nieuws in.
   - Klik op **Create repository**.

### 3. Bestanden uploaden
1. Klik in je nieuwe repo op **uploading an existing file**.
2. Sleep de mappen `config`, `scripts` en `docs` en het bestand `README.md` erin, en klik dan op **Commit changes**.
3. **Het workflow-bestand apart toevoegen.** De map `.github` is "verborgen" op Mac en Windows, dus die maak je zo aan:
   - Klik op **Add file → Create new file**.
   - Typ als bestandsnaam precies: `.github/workflows/digest.yml`
   - Plak de inhoud van het bestand `digest.yml` (zit in deze zip, in `.github/workflows/`), en klik op **Commit changes**.

### 4. De sleutel veilig opslaan
1. Ga in de repo naar **Settings → Secrets and variables → Actions**.
2. Klik op **New repository secret**.
   - Name: `GEMINI_API_KEY`
   - Secret: plak je sleutel.
3. Klik op **Add secret**. Niemand kan de sleutel daarna nog zien, ook al is de repo publiek.

### 5. Website aanzetten
1. Ga naar **Settings → Pages**.
2. Kies bij **Source** de optie **Deploy from a branch**, met branch **main** en map **/docs**. Klik op **Save**.
3. Na 1 à 2 minuten staat je site op: `https://JOUW-GEBRUIKERSNAAM.github.io/weekly-digest/`

### 6. Testen
1. Ga naar het tabblad **Actions** en klik op **Weekly digest**.
2. Klik op **Run workflow** en dan nog eens op **Run workflow**.
3. Na ± 1 minuut wordt het bolletje groen. Herlaad je site: daar staat je eerste digest.

Klaar. Vanaf nu gebeurt het elke maandag vanzelf.

---

## Aanpassen (allemaal rechtstreeks op github.com, met het potloodje ✏️)

| Wat | Waar |
|---|---|
| Bronnen toevoegen of verwijderen | `config/feeds.txt` |
| Wat de AI belangrijk vindt (jouw prompt) | `config/prompt.md` |
| Titel, taal, aantal artikels, categorieën | `config/settings.json` |

Tip: met `news: jouw zoekwoorden` in `feeds.txt` volg je eender welk onderwerp via Google News.

## Goed om te weten
- **Tijdstip:** GitHub start soms een paar minuten later. Reken op 6:00 tot 6:30.
- **Lukt de AI een keer niet?** Dan verschijnt er toch een digest, op basis van zoekwoorden. Dat staat dan onderaan de pagina.
- **Gaat het naar iemand anders over** (bv. na je stage)? Ga naar **Settings → General → Transfer ownership**. De nieuwe eigenaar zet dan zijn of haar eigen `GEMINI_API_KEY` als secret.
- **Gratis limieten:** dit doet 1 AI-aanvraag per week. Dat is ruim binnen de gratis limiet van Google.
