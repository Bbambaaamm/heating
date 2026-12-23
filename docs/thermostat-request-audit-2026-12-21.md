# #188 — nativní požadavek ON/OFF: audit a návrh

> Historický podklad. Pro rozhodnutí vlastníka z 23. 12. 2026, chování při ztrátě hlavice a stav implementace viz [profil termostatu a audit vazeb](thermostat-188-2026-12-23.md). Níže je zachován původní záznam.

Stav: implementovaný **offline kontrakt požadavku**, nikoliv nový aktivní regulátor.
Navazuje na PR #184 a #185 a na pravidla AGENTS.md. Žádné změny živého HA,
relé, hlavic, rozvrhů, EMS nebo ochran. Žádné schválení nasazení.

## Rozhraní kotle

Projekt identifikuje model Bosch Condens GC2300iW 24 P 23. Instalační příručka
Bosch Condens 2300i W, číslo 6720889914 (2021/12), tabulka externích
připojení, uvádí možnost připojení regulátoru teploty Zap/Vyp:
[originální příručka Bosch, kopie u distributora](https://www.shopaquatica.com/sub/shopaquatica.com/images/shop-active-images/vykurovacia-technika/bosch/BOSCH-navod-na-instalaciu-a-udrzbu-kotol-plynovy-kondenzacny-Condens-GC2300iW-24-P-23.pdf).
To potvrzuje typ rozhraní v dokumentaci, **nikoli skutečné zapojení, stav
kontaktu ani hydraulické podmínky konkrétní instalace**. Vstup externího
bezpečnostního kontaktu má odlišnou funkci; není předmětem změny.

## Q1 — cílový návrh

Rozvrhy/ECO/manuál/Boost určují běžný cíl místnosti. Hlavice poskytují
normální požadavek na teplo. Jeden normální vlastník agreguje požadavek a
(po samostatném bezpečnostním schválení návrhu) předává kotli pouze binární
termostatický signál přes existující schválené rozhraní. Žádné povely
hořáku, čerpadlu, modulaci, přepínacímu ventilu či interním EMS parametrům.
Kotel nedodává uživatelskou TUV; WW příznaky jsou pouze interní telemetrie.

| Zdravé běžné požadavky | Logický výsledek |
|---|---|
| Alespoň jedna potvrzená žádající místnost | ON |
| Všech osm prokazatelně nežádá | OFF |
| Žádná známá žádající místnost, nejméně jedna neověřená | UNKNOWN (žádný binární výrok) |

UNKNOWN je stav kvality dat **uvnitř HA**, nikoli třetí fyzický povel kotli.
Chování fyzického kontaktu při výpadku musí posoudit servis/OEM; offline
kontrakt z UNKNOWN neodvozuje ani vynucení ON, ani OFF. Podpůrná zóna s dočasným
cílem 29 °C nesmí uměle vytvořit uživatelský požadavek. Normální požadavek
podpůrné zóny lze započíst pouze z nezávislé validní informace o běžném cíli.
Jedna žádající zóna je legitimní logický požadavek, nikoliv ověřený průtok.

## Q2 — stav auditu

Zdroj main: 56e7e3264ed43be9cb62b9ec17fcf4ee78788bfe.
Read-only vyhledání přesné reference na relé v HA dne 21.12.2026 cca 22:16 CET:
23 automatizací (13 zapnutých / 10 vypnutých) a dva skripty; reference
neznamená zápis do relé. Následující inventář je podle názvů, stavu a dřívějšího
auditu #185; nebyla potvrzena úplná sémantická parita všech živých konfigurací.

| Live automation entity (bez prefixu automation.) | Stav | Úloha / kategorie |
|---|---|---|
| kotel_v4_bezpecny_start_podle_politiky | ON | normální start, jediný aktivní běžný ON vlastník dle konfigurace |
| kotel_vypnout_pri_nesplneni_politiky_blokaci | ON | normální OFF |
| kotel_zapnout_pri_splneni_politiky | OFF | starý ON fallback |
| topeni_fail_safe_nedostatecny_prutok_kotlem | OFF | legacy flow guard |
| topeni_ochrana_pri_nedostatecnem_prutoku_kotlem | OFF | legacy flow guard |
| topeni_flow_relief_blokuje_rele_a_hlavni_rizeni | OFF | legacy V4/V2 předchůdce |
| topeni_flow_relief_fault_recovery_reconciler_v2 | OFF | legacy recovery |
| topeni_flow_relief_obnova_po_poruse | OFF | legacy recovery |
| topeni_flow_relief_timeout_guard | OFF | legacy timeout |
| topeni_flow_relief_pred_restartem_horaku | ON | aktivní V4 state-machine |
| topeni_v4_nezavisla_blokace_rele_pri_lockoutu | ON | nezávislá bezpečnostní blokace |
| topeni_v4_watchdog_dlouhe_obnovy | ON | obnova watchdog |
| topeni_tuv_interlock_rele_live | ON | WW interlock, kandidát odborného posouzení |
| topeni_logika_rezimu_cista | ON | režim včetně Off |
| topeni_fail_safe_servisni_rezim_blokuje_rele | ON | servisní ochrana |
| topeni_servisni_rezim | ON | servisní režim |
| topeni_servisni_rezim_okamzita_ochrana_rele | ON | nezávislá servisní ochrana |
| topeni_pasivni_pravidla_internich_restartu | ON | pasivní sledování |
| topeni_pasivni_zaznam_povelu_a_odezvy | ON | pasivní sledování |
| topeni_watchdog_dostupnosti_a_teplot_kotle_zivy | ON | dostupnost a teploty – ověřit tělo před migrací |
| topeni_pozorovani_do_poruchy_20260920 | OFF | historická diagnostika |
| topeni_zachyt_poruchy_pri_pozorovani_20260920 | OFF | historická diagnostika |
| topeni_test_hlavic_automaticke_ukonceni | OFF | historický test |

Skripty odkazující na relé: aqara_rele_test_30s_20261104 (historický test;
nespouštět) a heating_restore_schedule_after_service (obnova po servisu).
Nepřímé závislosti a další guardy jsou v docs/thermostat-migration-gates.md.

Potvrzeno ze zdrojového heating/control/kotel_control.yaml: legacy ON má
initial_state false; běžný OFF čeká po zániku potvrzeného požadavku omezenou
prodlevu a znovu kontroluje požadavek i hlášené relé. Ztráta informace
unknown/unavailable spouští přehodnocení, ale není totéž co explicitní OFF.
Z živého V4 startu: vyžaduje potvrzené zónové požadavky, průměr nejméně 15 %,
nejméně 120 s zpoždění (po obnově až 240 s stabilního NORMAL), kontroluje
V4, servis, WW, EMS, fault-clear a teplotu bloku před i po prodlevě.
Tyto podmínky nejsou potvrzením fyzického průtoku. Sjednocení normálního
vlastníka a oddělení požadavku neznamená povolení odstranit nezávislé ochrany.

### Záznam spolehlivosti z Recorderu

24h do 22:13 CET: 79 zaznamenaných výpadků společné dostupnosti, 58,6 min
(4,1 % okna, poslední interval tehdy ještě probíhal); V4 mimo NORMAL 582,7 min
(40,5 %), nejdelší RESTORING 230,8 min. Hořák hlásil ON od 21:29:57 do
22:08:47; relé během výpadku 21:59:07–22:00:41 nebylo čitelné. Další výpadky
22:08:38 a 22:12:20, komunikace obnovena v 22:14:17.
Při kontrole cca 22:16: všechny hlavice dostupné, relé/hořák/čerpadlo ON,
voda 59,7 °C, servisní kód 200, poptávka 41 %, V4 NORMAL.
Výpadek je pozorované selhání dostupnosti, nikoli potvrzená příčina poruchy
kotle. Obnovení komunikace nepotvrzuje dlouhodobou spolehlivost.

## Q3 — zdrojový kontrakt a regresní ověření

scripts/thermostat_request_contract.py je samostatný deterministický model
mimo HA include (configuration.yaml zahrnuje heating/, automations.yaml,
scripts.yaml, scenes.yaml, nikoli tento Python modul). Nedělá žádné I/O,
nevydává povel, nepotvrzuje fyzický průtok a nikdy nepovoluje deployment.
Model vyžaduje osm identifikovaných zón, explicitní normální požadavek,
čas reportu a ověření původu. Chybějící, staré, budoucí a pomocným cílem
ovlivněné hodnoty jsou neznámé. Stav ochrany a relé se předává jako oddělená
evidence a nemění logickou poptávku. Zkušební časové okno není provozní limit.

tests/test_thermostat_request_contract_188.py pokrývá všech 6561 kombinací
tříhodnotových vstupů, konec rozvrhu, výpadek a návrat, zastaralé reporty,
pomocnou zónu, neplatné vstupy, oddělení požadavku/ochrany/relé a zákaz deploymentu.
Scénář s 94s výpadkem je syntetická reprodukce vzoru z Recorderu, nikoli
úplný fyzický replay ani simulace firmwaru.

Lokálně: Python 3.12, 10/10 nových unit testů PASS.
Celá nativní HA suite a ochranné kontroly mají proběhnout na přesném HEAD v CI.
Chybí schválený provozní adaptér, ověřená normal-demand data všech zón,
kompletní sémantická kontrola zdroj/live, OEM/servisní evidence a nativní
integrační testy. Do té doby žádný merge do aktivního řízení ani nasazení.
Dodržet migrační a rollback brány z docs/thermostat-migration-gates.md.
