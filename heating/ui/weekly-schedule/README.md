# Týdenní rozvrh topení

Samostatná karta `custom:heating-weekly-schedule` a offline prototyp `index.html`.
Vzhled vychází z uživatelem vybraného tmavého tyrkysového týdenního rozvrhu.

## Stav a rozsah

Implementace rozvrhu pro osm existujících místnostních popupů. Explicitní konfigurace
karet povoluje editaci; výchozí nastavení komponenty samotné zůstává pouze pro čtení.
Starý duplicitní editor v místnostních oknech je odstraněný. Integrace Scheduler
a všechna uložená pravidla zůstávají zachované. Instalace mění pouze frontend resource a
obsah těchto popupů, žádné regulační či bezpečnostní automatizace ani pravidla.

Offline `index.html` používá smyšlená data. Soukromé live podklady se nepublikují.
Nativní ukládání, více intervalů, půlnoc a zachování vypnutého stavu a datumových
omezení byly ověřené na izolovaném testovacím plánu bez vazby na zařízení.
Kontrolní manifest resource je v `resource-manifest.json`.

## Zdroje a význam

HA Scheduler 3.3.9: `hass.callWS({type: 'scheduler'})` vrací úplné konfigurace
včetně akcí, podmínek, datových omezení a vypnutých plánů. Karta filtruje podle
cílového zónového helperu, nikoli podle tagu, názvu nebo seznamu viditelného v kartě.
Registrací zakázané entity toto API vynechává. Je nutné samostatně uzavřít inventuru
nedostupných/obnovených entit; prázdný výsledek není doklad jejich neexistence.

Stavové atributy nepředstavují úplnou konfiguraci Scheduleru a nemohou doložit
všechny podmínky, akce ani registry-disabled entity. `demo-data.js` obsahuje pouze
smyšlená ukázková data. Soukromý audit a jeho snímky zůstávají mimo tento veřejný
repozitář. Pro nasazení je nutné uzavřít úplnou inventuru přes autorizované čtení.

Denní souhrn, týden a odpočet používají stejný model; překryvy komfortu z více
pravidel se slučují jako OR. Každý den má jediný řádek. Navazující a překrývající se komfortní úseky se vizuálně
spojují; jejich původní pravidla se nemění. Sloučený úsek s více zdroji se upravuje
v seznamu původních pravidel. Časy používají časovou zónu HA, nikoli telefonu.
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
editace je odmítnutá. Takový plán vyžaduje samostatnou úpravu v nástroji Scheduleru;
nové rozhraní jeho akce ani podmínky nepřepisuje.
Jednorázové plány se rovněž neupravují tímto editorem.

Před uložením se pravidlo znovu načte a porovná s původním snímkem. Zápis
`scheduler.edit` nese `entity_id`, `timeslots`, `weekdays` a nezměněné
`start_date`/`end_date`. Datumová omezení se předávají výslovně, protože jejich
vynechání ve schématu Scheduleru znamená reset na null.
Po zápisu se úseky, dny a zachovaná metadata načtou a porovnají. Porovnání
normalizuje prázdné výchozí vlastnosti doplňované backendem a z konfliktů vylučuje
pouze vypočtené timestamps/next_entries. Není žádné slepé
opakování po chybě. API neposkytuje atomický compare-and-swap: velmi úzký souběh
mezi předběžnou kontrolou a zápisem zůstává omezením a vyžaduje kontrolu výsledku.
Změna sdíleného pravidla platí pro všechny jeho dny a editor to výslovně uvádí.
Noční interval zadejte jako část do 24:00 a druhé pravidlo od 00:00 dalšího dne.

## Reprodukovatelná instalace a kontrola

1. Přes autorizované čtecí rozhraní exportovat úplné Scheduler konfigurace a
   inventuru registru včetně zakázaných entit; porovnat všechny cíle a podmínky.
2. Čerstvě načíst `heating-panel`, uchovat jeho přesný původní JSON a hash.
   Změna zasahuje osm popupů `#rozvrh_<zona>` v obou panelech a existující
   samostatné editory Přehledu. Nepřepisovat celý panel starým snímkem.
3. Vytvořit z `schedule-core.js` + `weekly-schedule-card.js` bundle:
   `node heating/ui/weekly-schedule/build.cjs`.
   Hostovat `heating-weekly-schedule.js` přes schválené resource API / `/config/www/`
   a registrovat module URL s verzí, například
   `/local/heating-weekly-schedule.js?v=20261211-1`. Bez importů a externích knihoven.
4. Přes dashboard API aplikovat ověřený rozdíl. Nikdy neupravovat `.storage` přímo.
   Při prvním ověření ponechat `read_only: true`; po úplné inventuře a izolovaném
   akceptačním testu použít `read_only: false`, jak uvádí zdrojový dashboard.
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

`node --test heating/ui/weekly-schedule/core.test.cjs heating/ui/weekly-schedule/card.test.cjs`

Ochranné kontroly projektu: `python scripts/run_protective_checks.py`
(na Windows může být potřeba `PYTHONUTF8=1`).
Prohlížečové testy a screenshoty jsou v místním předávacím balíku; simulují HA
transport a neprokazují skutečné nasazení nebo fyzické chování topení.

Obnova dat dokončená během otevřeného editoru nebo tažení nepřekresluje aktivní
interakci. Dotykové gesto vlastní skutečný cíl `.bar` přes `touch-action: none`.
Odpočet zahrnuje i samotné skoky hodin při DST a vypnutá pravidla neblokují
vyhodnocení ostatních povolených plánů. Tyto případy mají regresní testy.
