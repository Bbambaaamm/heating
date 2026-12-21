# Diagnostika topení: odlehčení, izolace a segmentace


## Rozhodnutí vlastníka 21. 12. 2026: vypnout kompletní pasivní diagnostiku a smazat její data

Tato revize nahrazuje předchozí preferenci archivace. V konfiguraci je nyní
`observer_enabled: false` a výslovný jednorázově zamýšlený přepínač
`discard_diagnostic_data_on_start: true`. Při kontrolovaném startu HA
integrace nevytvoří žádný observer, pracovníka ani diagnostické senzory; odstraní
pouze známé soubory v `/config/heating_observer_data` (SQLite včetně sidecarů,
vzorky, epizody, modely a reporty). Neprochází podsložky ani symlinky; neznámé
soubory oznámí a ponechá, Recorder a konfiguraci nikdy nemaže. Není nutná
externí archivace. Po ověření výsledku lze přepínač discard vrátit na false.
Funkce se při zapnutém observeru nikdy nespouští.

V repozitáři vypnuty také čistě pasivní YAML automace:
- `1790498888958` (MANUAL pouze oznámení, chyba chybějícího atributu teploty);
- `heating_watchdog_clean_notification` (pouze oznámení, map místo entity ID);
- `heating_response_pair_v2`, `heating_response_passive_log_v1`,
  `heating_restart_shadow_v1` (diagnostické logy/pomocníky);
- `predictive_heating_learning_cycle`, `predictive_heating_shadow_evaluate`,
  `predictive_heating_coast_learning`, `predictive_heating_readiness_eval`
  (shadow-only, zápisy pouze metrik ph_* a logů). Shadow summary už byl vypnut.
  Vyhledání referencí v Git neukázalo řídicí spotřebitele těchto metrik;
  před živým nasazením ověřit aktuální UI konfiguraci.

Ochrany a skutečně řídicí automace se nemění: nezávislá V4 blokace relé,
integrita MANUAL cíle, senzory počtu/demand zón i watchdog konektivity
sdílený s reliability failsafe zůstávají. OIG Cloud 2.0.6-pre.10 řídí také baterii,
proto ho nevypínat ani nemazat jeho data na základě logovací chyby.

**Starší postup archivace a A/B režim uvedené níže jsou pouze alternativy**
pro případ pozdějšího obnovení diagnostiky. Aktuální preferovaný režim je
diagnostika vypnutá. Nenasazovat celé automations.yaml plošným přepsáním živého
souboru; správce porovná a aplikuje pouze uvedené pasivní změny, ověří CI
s HA 2026.12.2, validaci konfigurace, bezpečné okno pro restart a nativní stavy
požadavek / relé / hořák / čerpadlo / hlavice. Není oprávnění restartovat běžící
HA nebo měnit ochrany automaticky. Potvrdit volné místo na disku a nepřítomnost
diagnostických souborů po startu. Staré duplicitní záznamy v hlavním Recorderu
se ponechávají do samostatné cílené kontroly, nikoli plošného mazání.

### Další ověřené příčiny
ConBee III: firmware 0x26510900 z 15.4.2024, výrobce uvádí 0x26550900
z 14.4.2025; USB serial by-id, 115200 baud, deCONZ, Zigbee kanál 11.
Log: watchdog TimeoutError a UART NoneType/Coordinator is not connected.
Host log neposkytl důkaz fyzického USB odpojení. Firmware neaktualizovat bez
ověřené Zigbee zálohy a místního bezpečného okna. Oficiální seznam:
https://deconz.dresden-elektronik.de/deconz-firmware/

## Rozsah a zákaz zásahů
Tento návrh mění pouze pasivní integraci, čistě pasivní automatizace a Recorder. Nemění žádnou řídicí automatizaci, relé, hlavici, rozvrh, bezpečnostní pravidlo ani řízení kotle. PR není oprávnění nasadit změny na živý HA. Restart HA provádí pouze oprávněný správce v bezpečném okně s kontrolou na místě.

## Výchozí evidence (21. 12. 2026)
SQLite Heating Agent Platform 17 486 888 960 B, 2 199 454 událostí, 1 736 061 vzorků; Recorder přibližně 3,21 GiB. Pozorováno 19 zahozených vzorků a přibližně 280 s mezera mezi zachycením a zápisem. Zaznamenány souběžné nedostupnosti koordinátoru/Zigbee zařízení; příčina neprokázána. CPU, RAM a I/O latence hostitele zatím nezměřeny.

## Závislosti — audit zdrojového kódu
- Observer čte entity (const.py) a zapisuje pouze vlastní soubory a diagnostické senzory.
- Vyhledávání v repozitáři odhalilo odkazy na sensor.heating_observer_learning v automations.yaml jako entity_id akce logbook.log u pasivního párování, záznamu odezvy a restart-shadow. Nejde o vstup podmínek regulace v těchto nalezených odkazech.
- Další odkazy na sensor.heating_agent_* jsou v dokumentaci/testech; živé UI automatizace, konfigurace mimo Git a dashboardy musí správce před testem porovnat s Git. Statický audit sám tuto shodu nedokazuje.
- Vypnutí pouze observeru neodstraní ostatní pasivní YAML logovací automace; neměnit je v prvním A/B testu.

## A/B test (48–72 h, bez změny regulace)
1. Zaznamenat stav a historie před změnou: všechny rozvrhy/teploty, požadavek na teplo, relé, hořák, čerpadlo, teplotu vody, kód, dostupnost všech hlavic a tří routerů. Uložit četnost Zigbee timeoutů a čas každého výpadku, případně CPU/RAM/I/O/loop lag.
2. V oddělené schválené revizi konfigurace nastavit **pouze** heating_observer.observer_enabled: false. Pro čistý A/B test zatím neaplikovat jinou změnu konfigurace ani Recorder. Validovat HA konfiguraci, ověřit živé závislosti a provést restart výhradně v kontrolovaném okně s technikem. Diagnostické entity nebudou dostupné, externí read-only sledování nativních entit zůstává.
3. Po restartu ověřit, že relé reaguje na existující požadavek, hlavice a routery dostupné, rozvrhy nezměněné a kotel normálně topí. Pokud ne, ukončit experiment a správce obnoví původní konfiguraci. Žádné manuální spínání ani obcházení ochran.
4. Srovnat stejně dlouhé období s obdobnou aktivitou vytápění: počet epizod Zigbee výpadku (současně nedostupná zařízení počítat jako jednu epizodu), minuty nedostupnosti, stavy požadavek/relé/hořák, systémové timeouty. Pokud výpadky trvají, prověřit USB/napájení/firmware. Nula výpadků je podpůrný důkaz, nikoli důkaz kauzality.
5. Obnovení observeru, oddělené ověření odlehčené konfigurace; při opětovné nestabilitě zastavit diagnostiku, ne řízení.

## Úsporný režim
Periodický vzorek 30 s, mezera 75 s pouze pro kvalitu diagnostiky (ne termostat). Analogový šum průtoku/teploty bloku/poptávky se odebírá periodicky; přechody dostupnosti/jednotek, relé, hořáku, kódu a dalších diskrétních stavů zůstávají okamžité. Publikace běžných senzorů max jednou za 15 s, události a změny diagnostického safety stavu okamžitě. Statistiky každých 300 s nebo po incidentu/rotaci. Replay mimo HA event loop, stále sériově.
Recorder vynechá tři nejhlučnější diagnostické senzory; jejich živé hodnoty a všechny nativní entity topení zůstanou dostupné. Existující Recorder historii PR nemaže.

## Limit aktivní diagnostické SQLite: 1 000 000 000 B
Jde o limit aktivního DB souboru a jeho transakčních sidecarů, nikoli externího archivu, Recorderu ani celého HA. Konzervativní režim DELETE rollback journal, max_page_count odpovídá 450 MB (rezerva pro druhou kopii stránek a hlavičky). Rotace už při 350 MB, nikoli při posledním volném místě. Za předpokladu jediného vlastníka DB a běžného SQLite rollback journalu; není to filesystem quota. Nové segmenty mají nové statistiky/baseline pouze z aktuálního segmentu, archivy se nemíchají do živé analýzy. Vazby mezi eventy mohou překročit hranici segmentu; externí agregátor musí pracovat se všemi segmenty.

Nastavit archive_directory až po připojení a ověření samostatného úložiště (absolutní cesta, jiné st_dev, volné místo). Mezi transakcemi se celý segment zkopíruje na externí disk, ověří SHA-256 a SQLite quick_check, fsync a atomicky zveřejní pod unikátním názvem; zdroj se odstraní až po ověření. Chyba, chybějící mount, sidecar nebo nedostatečná kapacita pozastaví SQLite sběr; journal a vlastní regulace pokračují. Žádná automatická destruktivní retence.

**Stávající 17,49 GB se při startu pouze odmítne otevřít pro další zápisy.** Správce musí nejdřív zajistit offline konzistentní zálohu se sidecary, kontrolu integrity a kopii na externí disk; nepoužívat VACUUM ani běžný cp otevřeného WAL souboru. Existující soubor se bez tohoto postupu nepřejmenovává a nemaže. Pak vznikne nový omezený segment. Vyhrazená složka archivu musí být spravována nezávisle (kapacita, zálohy, retenční politika). Skutečný diskový strop ověřit na stagingu včetně simulace výpadku mountu a velké transakce.

## Nasazovací podmínky
- Dokončit CI v odpovídající verzi HA a integrovaný test observeru + SQLite.
- Bez živého nasazení a bez automatického merge. Ověřit bezpečné období, závislosti live, externí mount a stav regulace.
- Dokončení externího agenta je samostatný krok; tento PR jej nepřesouvá na server.
