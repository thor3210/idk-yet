# Thor's studiehulp

Zet je cursus in de map `studie/`, en GitHub maakt er automatisch een **samenvatting,
flashcards en oefenvragen** van, met je gratis Gemini-sleutel.

## Cursus toevoegen
1. Ga naar de map `studie` en klik op **Add file → Upload files**.
2. Sleep er een map in met de naam van het vak (bv. `Marketing`), of losse bestanden.
   Werkt met **PDF, PowerPoint (.pptx), Word (.docx)**, .txt en .md.
3. Klik op **Commit changes**. Na een paar minuten is het klaar.

Een bestand verwijderen uit `studie/` haalt het ook van de site.

## Bekijken
1. Klik op **Code → Download ZIP** en pak de zip uit.
2. Open `docs/index.html` in je browser.

## Goed om te weten
- Per bestand is het één vraag aan Gemini. Per keer worden er maximaal 8 bestanden verwerkt;
  de rest volgt bij de volgende upload, of via **Actions → Studiehulp → Run workflow**.
- Lukt een bestand niet (bv. een PDF met enkel foto's), dan zie je dat op de site.
  Een PowerPoint met vooral afbeeldingen exporteer je best als PDF.
- Aanpassen hoeveel vragen je krijgt: `config/settings.json`. De layout: `scripts/site_builder.py`.
- De sleutel staat veilig in **Settings → Secrets and variables → Actions** als `GEMINI_API_KEY`.
- De repo is privé. Alleen jij ziet je cursussen.
