# Diagnostika topení: odlehčení, izolace a segmentace

## Rozsah a zákaz zásahů
Tento návrh mění pouze pasivní integraci a Recorder. Nemění žádnou automatizaci, relé, hlavici, rozvrh, bezpečnostní pravidlo ani řízení kotle. PR není oprávnění nasadit změny na živý HA. Restart HA provádí pouze oprávněný správce v bezpečném okně s kontrolou na místě.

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
