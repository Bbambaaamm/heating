# Týdenní rozvrh topení

Samostatná karta `custom:heating-weekly-schedule` a offline prototyp `index.html`.
Vzhled vychází z uživatelem vybraného tmavého tyrkysového týdenního rozvrhu.

## Stav

- Q1: vizuální návrh je implementovaný stejnou komponentou jako prototyp.
- Q2: offline editor, více intervalů, změna hranic po 15 minutách, přesné časy,
  aktivní den, časová čára, teploty a odpočet. Změny se ukládají jen v prohlížeči.
- Q3: kandidát pro všech osm popupů, standardně `read_only: true`.
  **Není nasazený do HA.** Přístup v této relaci je pouze pro čtení.

## Zdroje a význam

HA Scheduler 3.3.9: `hass.callWS({type: 'scheduler'})` vrací úplné konfigurace
včetně akcí, podmínek, datových omezení a vypnutých plánů. Karta filtruje podle
cílového zónového helperu, nikoli podle tagu, názvu nebo seznamu viditelného v kartě.
Registrací zakázané entity toto API vynechává. Je nutné samostatně uzavřít inventuru
nedostupných/obnovených entit; prázdný výsledek není doklad jejich neexistence.

Při auditu 11. 12. 2026 bylo přečteno 50 entit se skrytými zahrnutými do hledání:
22 mělo časové atributy a 28 bylo nedostupných obnovených záznamů. Dostupné nástroje
neposkytly plné `scheduler` WebSocket konfigurace. `demo-data.js` obsahuje
pouze smyšlená ukázková data. Místní neveřejný předávací balík obsahuje i prototyp
z přečtených atributů a screenshoty. Ani ten nenahrazuje úplný live export.

Denní souhrn, týden a odpočet používají stejný model; překryvy komfortu z více
pravidel se slučují jako OR. Osy ponechávají jednotlivá pravidla oddělená, aby šlo
upravit jejich skutečný původ. Časy používají časovou zónu HA, nikoli telefonu.
Odpočet pracuje se skutečnými časovými okamžiky přes půlnoc a DST.
`workday`/`weekend` respektují chování Scheduleru 3.3.9; v této instalaci nebyl
nalezen `binary_sensor.workday_sensor`, takže platí jeho fallback Po–Pá / So–Ne.

Komfortní teplota se čte z `*_last_comfort`, útlum z `eco_temp_default`.
Jsou to teploty legendy; skutečný cíl a ruční režim jsou oddělené údaje.
Karta nepočítá ani nenastavuje cíl hlavice. Prioritu ručního režimu, globálních
režimů, zónového povolení a ochran nadále určuje původní regulace.

## Ochrana editace

Editovatelné jsou jen úplné opakované denní plány s pokrytím 00:00–24:00,
jedním cílovým booleanem a jednou akcí ON/OFF na úsek. Podmínky, více akcí,
neznámé parametry, astronomické časy, sekundy a neúplné úseky se nezjednodušují:
editace je odmítnutá a zůstává původní editor Scheduleru.
Jednorázové plány se rovněž neupravují tímto editorem.

Před uložením se pravidlo znovu načte a porovná s původním snímkem. Zápis
`POST scheduler/edit` nese jen `schedule_id`, `timeslots` a `weekdays`.
Po zápisu se úseky, dny a zachovaná metadata načtou a porovnají. Není žádné slepé
opakování po chybě. API neposkytuje atomický compare-and-swap: velmi úzký souběh
mezi předběžnou kontrolou a zápisem zůstává omezením a vyžaduje kontrolu výsledku.
Změna sdíleného pravidla platí pro všechny jeho dny a editor to výslovně uvádí.
Noční interval zadejte jako část do 24:00 a druhé pravidlo od 00:00 dalšího dne.

## Instalace po uzavření blokací

1. Přes autorizované čtecí rozhraní exportovat úplné Scheduler konfigurace a
   inventuru registru včetně zakázaných entit; porovnat všechny cíle a podmínky.
2. Čerstvě načíst `heating-panel`, uchovat jeho přesný původní JSON a hash.
   Připravená změna zasahuje jen osm popupů `#rozvrh_<zona>`; původní Scheduler
   zůstává jako dostupný editor. Nepřepisovat celý panel starým snímkem.
3. Vytvořit z `schedule-core.js` + `weekly-schedule-card.js` bundle:
   `node heating/ui/weekly-schedule/build.cjs`.
   Hostovat `heating-weekly-schedule.js` přes schválené resource API / `/config/www/`
   a registrovat module URL s verzí, například
   `/local/heating-weekly-schedule.js?v=20261211-1`. Bez importů a externích knihoven.
4. Přes dashboard API aplikovat ověřený rozdíl. Nikdy neupravovat `.storage` přímo.
   Nejprve ponechat `read_only: true`. Pro úplnou funkci editoru je potřeba výslovně
   povolený zápis a po ověření úplných pravidel nastavit `read_only: false`.
5. Ověřit kartu v HA na telefonu i desktopu, všech osm místností, chyby spojení,
   editaci a více intervalů v izolovaném testovacím plánu. Živé časové plány
   nepřepisovat jen kvůli testu. Neprovádět testovací povely relé nebo TRV.
6. Znovu načíst dashboard, resource a případné uživatelem upravené konfigurace.
   Porovnat se zdroji v Gitu a začlenit schválenou verzi do `main`.
   Git commit, push, CI a instalace jsou samostatné důkazy.

Návrat: obnovit pouze předchozí JSON osmice popupů přes dashboard API po kontrole
aktuálního hashe; ponechat další souběžné změny panelu. Nový resource lze přestat
odkazovat. Rozvrhy ani regulační konfigurace se při instalaci či návratu nemigrují.

## Testy

`node --test heating/ui/weekly-schedule/core.test.cjs`

Ochranné kontroly projektu: `python scripts/run_protective_checks.py`
(na Windows může být potřeba `PYTHONUTF8=1`).
Prohlížečové testy a screenshoty jsou v místním předávacím balíku; simulují HA
transport a neprokazují skutečné nasazení nebo fyzické chování topení.
