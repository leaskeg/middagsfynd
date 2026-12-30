# Middagsfynd

**Veckans middagar, byggda på veckans fynd.**

Middagsfynd läser veckans erbjudanden från dina matbutiker, väljer sju middagar som
blir billiga just den veckan, räknar ut vad allt kostar i varje butik och bygger
en mobilapp (en enda HTML-fil) med:

- veckans sju middagar i en lista: tryck på en för receptet steg för steg, eller byt rätt direkt i listan
- **Anpassa veckan**: välj veckans fynd, billigt, enkelt eller lite lyxigare, och vad du är extra sugen på (`lux` och råvaran i `data/recipes.json` styr)
- **Favorit** och **Inte igen** på varje recept: favoriter kommer oftare på menyn (var och en ungefär två veckor av fem), bortvalda rätter föreslås aldrig mer och byts ut direkt. Sparas på telefonen (`middagsfynd-tycke`) och ändras under Inställningar
- inköpslista i två steg: *Vad har du hemma?* → *I butiken* (checklista)
- **Skicka listan** med telefonens delningsmeny, och **påminnelse** på måndagar när nya veckan är publicerad (Android-appen 1.0.3+, `WeekReminder.java` läser `vecka.json`)
- prisjämförelse mellan butikerna, med erbjudanden och medlemspriser som går att slå av

## Kom igång

```bash
pip install -r requirements.txt
python -m middagsfynd              # hämtar priser och bygger site/index.html
python -m middagsfynd --offline    # testkörning utan nätet (data/snapshot.json)
```

Öppna `site/index.html` i webbläsaren, eller lägg mappen `site/` på valfri webbhost.

Fler val:

| Flagga | Vad den gör |
|---|---|
| `--monday 2027-01-04` | Bygger en viss vecka (standard: innevarande, eller nästa om det är helg) |
| `--plan kpasta,tacos,...` | Egen meny, hoppar över planeraren (nycklar finns i `data/recipes.json`) |
| `--out mapp` | Var appen hamnar |
| `--config fil.json` | Annan inställningsfil |

## Köra automatiskt varje vecka

**GitHub (gratis):** lägg projektet i ett GitHub-repo, slå på *Settings → Pages → Source: GitHub Actions*.
`.github/workflows/weekly.yml` kör då varje måndag morgon, bygger appen och publicerar den. Första försöket är 04:05 UTC (05:05 vintertid), när Willys börjar ta emot besök. Fler försök följer var halvtimme. GitHubs schema kommer sällan i tid, så körningarna startas från cron-job.org (workflow_dispatch med `auto=true`, en nyckel som bara får starta körningar i det här repot, gäller till 2027-12-21); schemat finns kvar som reserv. jobbet `kolla` läser `vecka.json` på sajten och gör bara det som saknas (först veckans meny, sedan ICA Supermarket och Nära).
Du kan också köra den för hand under *Actions → Bygg veckans Middagsfynd → Run workflow*.

**Egen server:** lägg till i crontab (måndag 05:15):

```
15 5 * * 1  cd /sökväg/till/middagsfynd && python3 -m middagsfynd --out /var/www/middagsfynd
```

Willys och ICA släpper nya erbjudanden på måndagar. Kör hellre måndag morgon än söndag.

## Så hämtas priserna

| Butik | Ordinarie pris | Erbjudanden | Medlemspris |
|---|---|---|---|
| Willys | Live från willys.se | Live | Willys Plus, live |
| Hemköp | Live, ur sortimentet till Sök | Live | Klubb Hemköp, live |
| City Gross | Live, ur sortimentet till Sök | Live | City Gross Prio, live |
| Lidl | Bara för varor på erbjudande | Live från lidl.se | Lidl Plus, live |
| ICA | `data/baspriser.json` (Maxi i Södertälje) | Live från ica.se/erbjudanden, alla butiker | ICA Stammis, live |

**Hela sortimentet från ICA Maxi Moraberg** läses från e-handeln av `middagsfynd/ica_sortiment.py` och visas under Sök. E-handeln har en ”Är du människa?”-kontroll och släpper inte in GitHub, så det körs på en egen dator: `pip install websocket-client`, sedan `python -m middagsfynd.ica_sortiment` (eller dubbelklicka på `uppdatera-ica.cmd`; ungefär en halvtimme, Chrome öppnas; svara själv på frågan när den kommer). Filen `data/ica_sortiment.json` checkas in och tas med i byggena i högst 60 dagar. Erbjudandena därifrån försvinner efter söndagen samma vecka. ICA Support har enligt ägaren godkänt avläsningen.

**Fliken Sök** läser hela matsortimentet från Willys, Hemköp och City Gross (`middagsfynd/catalog.py`) och skriver
`site/sok.json`. För ICA läses veckans erbjudanden per butik till `site/ica/`: Maxi och Kvantum i den första körningen, Supermarket och Nära i den andra (`--small-ica`). Appen hämtar själv de närmaste ICA-butikerna och räknar in dem i menyn. Lidl har samma erbjudanden i hela landet. Pauserna i sajternas robots.txt följs, så det tar ungefär 20 minuter. Willys vill bara ha besök
04:00–08:45 UTC; körs bygget en annan tid återanvänds senaste priserna. `--no-search` hoppar över steget.
Butikernas lägen finns i `data/butiker.json`. Användarens plats stannar i telefonen.

Om en butik inte svarar används senast kända priser, och appen byggs ändå.

> Läs butikernas användarvillkor innan du kör detta offentligt. Skriptet är byggt för privat bruk,
> gör få anrop med paus emellan och identifierar sig som `Middagsfynd-bot/1.0` med länk till projektet.

## Bygga ut

Projektet är uppdelat så att nya delar kan läggas till utan att röra resten.

```
config.json                 butiker, område, hushåll, inställningar
data/items.json             varor (en "förpackning" per vara)
data/recipes.json           receptbanken, med hur mycket av varje vara som går åt
data/kost.json              vad varorna innehåller, byten för olika koster och vad man bör läsa på förpackningen
data/willys_products.json   vilka Willys-produkter som räknas som varje vara
data/erbjudanden.json       hur ICA:s och Lidls erbjudanden känns igen som varor, och hur mycket som behövs
middagsfynd/stores/            en adapter per butikskedja
middagsfynd/sources/           extra rabattkällor (tom, redo att fyllas)
middagsfynd/location.py        ort / koordinater / hitta butiker i närheten
middagsfynd/planner.py         väljer veckans rätter
web/template.html, logo.svg appen och varumärket
```

**Ny butik i samma kedja:** lägg till den i `stores` i `config.json`, t.ex. en annan ICA:
```json
{"id": "ica-kvantum-x", "adapter": "ica", "name": "Kvantum", "label": "X", "slug": "ica-kvantum-x-1234567"}
```
(sluggen är adressen på butikens erbjudandesida på ica.se). Lägg också in dess baspriser i
`data/baspriser.json`, annars används inga ICA-priser för den butiken.

**Ny kedja (t.ex. Coop):** skapa `middagsfynd/stores/coop.py`:
```python
from .base import StoreAdapter, register

@register("coop")
class CoopAdapter(StoreAdapter):
    chain = "coop"
    member_program = "Coop-medlem"
    member_badge = "Medlemspris"

    def prices(self, item_keys, base):
        ...  # returnera {vara: Price(...)}
```
importera den i `middagsfynd/stores/__init__.py` och lägg till butiken i `config.json`. Appen visar
automatiskt den nya butiken, dess medlemsreglage och priser.

**Fler rabatter (reklamblad, rabattkoder, prisjämförelsetjänster):** skriv en `OfferSource` i
`middagsfynd/sources/` (se instruktionen i `__init__.py`) och lägg till `{"type": "namn"}` under
`offer_sources` i `config.json`.

**Plats:**
- *Skriva in ort:* `location.city` i `config.json`. Med `"auto_find_stores": true` frågar varje
  adapter efter sina butiker i orten (Willys stöder det redan).
- *Exakt position:* `location.lat`/`lon` finns förberett, liksom `distance_km()` och `geocode()`
  i `location.py`. För att låta appen använda telefonens position behövs en liten server som tar
  emot positionen och kör bygget för just den platsen.

**Fler recept:** lägg till i `data/recipes.json`. `need` anger hur stor del av en förpackning
receptet använder (0.5 = halva paketet). Nya varor läggs in i `items.json`, `willys_products.json`,
`erbjudanden.json`, `baspriser.json` och `snapshot.json`, och får sitt innehåll i `kost.json`.
Mängder, tider och temperaturer ska vara kontrollerade mot flera publicerade recept, gärna från olika
sajter. Texten skriver vi alltid själva, med en egen liten twist i `tip`. Kopiera aldrig någon annans text.

**Portioner:** recepten skrivs för tre personer (`household.portions`). Användaren väljer 1–12 i appen, som räknar om
mängderna i ingredienser och steg, inköpslistan och priset (`skala()` i `web/template.html`). Skriv mängder som
`2 ½ dl grädde` och `1 gul lök`, så känns de igen. Nya ord som böjs efter antal läggs i `FLER`.

**Kost och allergier:** användaren väljer kost, vad man undviker och hur ofta det ska bli fisk,
vegetariskt och rött kött. Valen sparas i telefonen. Appen byter varor och ord enligt `data/kost.json`
(`har` = innehåll, `byt` = [ny vara, hur många förpackningar det motsvarar], `ord` = ordbyten i texten,
`kolla` = läs på förpackningen) och visar bara rätter som går att laga. `tests/test_kost.py` kör samma kod
i Node och kontrollerar att inget otillåtet blir kvar. Recepten är laktosfria från början.

## Tester

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Testerna använder exempeldata med samma form som butikernas svar, så de går utan nätet.

## Varumärke

- Namn: **Middagsfynd**
- Slogan: *Veckans middagar, byggda på veckans fynd.*
- Logga: `web/logo.svg` (tallrik med mat ovanifrån och en orange prislapp)
- Färger: grön `#1c9b57`, ljusgrön `#e6f5ec`, orange (erbjudanden) `#ff8a1f`, vit bakgrund
- Typsnitt: Figtree (Google Fonts)
- Stil: ljust och luftigt, mycket vitt, få linjer, rundade former

Innan namnet används kommersiellt: kontrollera varumärket hos PRV/EUIPO och att domän
(t.ex. middagsfynd.se) och app-butiksnamn är lediga.

## Android-appen (Google Play)

Mappen `android/` är en färdig Android-app som visar Middagsfynd.

- **Paketnamn:** `se.middagsfynd.app` (kan inte ändras efter första uppladdningen till Play)
- **Target/compile SDK:** 36 (krävs för nya appar på Google Play), minSdk 24
- **Version:** `versionCode` 3, `versionName` 1.0.0 (höj `versionCode` vid varje uppladdning,
  i `app/build.gradle.kts` eller med miljövariablerna `VERSION_CODE`/`VERSION_NAME`)

**Veckans meny i appen.** Sätt adressen där du hostar webbappen i `android/gradle.properties`:
`middagsfynd.siteUrl=https://…/`. Då hämtar appen varje veckas meny därifrån och visar den
inbyggda kopian när mobilen är offline. Utan adress visar appen bara den inbyggda veckan.
Uppdatera den inbyggda kopian med `python -m middagsfynd --android`.

**Bygga AAB i Android Studio**
1. *File → Open* → välj mappen `android/`. Låt Gradle synka klart (laddar ner det som behövs).
2. Lägg `keystore.properties` i `android/` och peka `storeFile` på nyckeln i OneDrive.
3. *Build → Generate Signed App Bundle or APK → Android App Bundle* → välj `release`.
   (Eller i terminalen: `./gradlew bundleRelease`.)
4. Filen hamnar i `android/app/build/outputs/bundle/release/app-release.aab`.

**Ikoner och butiksbilder** finns i `android/app/src/main/res/mipmap-*` (adaptiv ikon med
temaversion) och i `store/` (512×512-ikon och 1024×500-omslagsbild till Play Console).
