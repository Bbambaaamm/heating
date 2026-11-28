# Dvouměsíční rozbor a oprava kvality učení

Období: 28. 9.–28. 11. 2026, Europe/Prague. Nejde o analýzu jednoho dne.

## Podklady a jejich skutečné pokrytí

- Recorder long-term statistics: 13 entit × 62 denních řádků, z toho 61 dokončených dnů a část 28. 11. Agregace zahrnuje celý interval; neobsahuje přesné časování všech poruch.
- Archivní audity z 28. 10. a 4. 11., říjnové incidenty a nasazovací protokoly v repozitáři. Archivní počty jsou přechody kódů v uvedeném okně, nikoli nutně nezávislé fyzické poruchy.
- Aktuální rolling replay: 500 epizod, 26 fault clusters, 98 controls, 376 censored. Holdout: 6 fault clusters a 24 controls. To není dvouměsíční dataset.
- Přímá historie kódů dostupná nyní: 18. 11. 05:12–28. 11. 11:01 CET, 866 stavových přechodů, 28 vstupů do 2964 a 5 do 2965. Retence se posouvá, proto se tyto počty nesčítají s dřívějšími výpisy od 17. 11.
- Observer hlásí 1 163 240 vzorků a 11,43 GB SQLite. Původní databáze není tímto auditem celá přehrána: konektor nemá export/query služby a jeho dostupný config-flow adaptér nedokončil zřízení SQL čtení. Žádná SQL integrace nebyla vytvořena.

## Výsledek

Za 61 dokončených dnů: 5 655,2 kWh z `sensor.boiler_gasmeterheat`, 1 169 přírůstků CH starts, 95 přírůstků WW starts, 10 dnů s hlášeným maximem bloku ≥90 °C; maximum 108,2 °C. Jde o hlášenou telemetrii. Není to samostatně ověřené měření ani odhad účinnosti; spotřeba není očištěna o počasí.

Oprava nesouladu start/OFF guard z 28. 10. odstranila krátké pulzy v následujícím archivním okně (63 před, 0 po), ale do auditu 4. 11. následovalo dalších 24×2964 a 4×2965. V tomto souboru 18 z 24 vstupů do 2964 navazovalo na zapálení při relé OFF a interním WW příznaku. Instalace TUV neprovozuje. V listopadu jsou doloženy i poruchy s relé ON a WW OFF. Jedna společná příčina všech poruch není prokázána.

Pravidlo PI50<3 mělo v archivních holdoutech 0/4 včasných varování a 48/49 falešných výstrah (28. 10.), poté 1/5 a 40/40 (4. 11.), nyní 1/6 a 24/24. Okna se překrývají; nesčítat. Včasnost znamená alespoň 60 sekund před fault cluster. To nepodporuje zvýšení povinného počtu zón na 3.

## Potvrzená chyba učení a provedená oprava

Původní learning automation:

1. Čekala 30 minut bez zneplatnění vzorku při změně cíle, manuálu, poruše, Flow recovery či výpadku senzoru.
2. Rychlost počítala jako `rise*2`, nikoli podle skutečného uplynulého času.
3. `shadow_error_c = model_lead/60*observed_rate-start_gap` nazývala chybou Shadow; `_mae` byla exponenciálně vážená absolutní hodnota tohoto modelového surrogate. Nešlo o změřenou chybu předpovědi.
4. Readiness mohla tento surrogate použít k povolení aktivního předtápění. Aktuálně jsou všechny zóny OFF, ale podmínka sama neprokazuje predikční validitu.

Nasazená oprava se týká pouze tří PH automatizací a 32 nových číselných helperů a textu hlášení jedné hydraulické automatizace:

- Učení vyřazuje přerušené/změněné okno včetně krátké poruchy s návratem do normálu. Sleduje hodnoty a časové značky změn. Neučí podporovanou zónu, nepřijme technický cíl 29 °C jako komfortní ohřev. Vyžaduje skutečné aktivní okno, Auto, bez manuálu a Boostu, Flow NORMAL, fault-clear a připojené EMS.
- Rychlost se normalizuje skutečnou délkou okna; původní filtry dodávky zůstávají. Chybějící/čerstvě neplatná data vedou k vyřazení, nikoli k modelovému zápisu.
- Nové `comfort_samples`, `comfort_last_error`, `comfort_abs_error_mean` oddělují skutečný deficit při vstupu do komfortu od historického surrogate. Deficit = aktuální teplota − komfortní cíl; průměr je průběžný průměr absolutních deficitů, ukládaný s rozlišením 0,01 °C. Není to MAE aktivního předtápění: Shadow předtápění neprovádí.
- Readiness zůstává false do samostatné validace skutečného předstihu. Confidence je pomocné skóre, nikoli pravděpodobnost úspěchu. Historické sazby, bias ani počty vzorků se nemažou.
- Pro learning/evaluate je uchováno 30 traces.

Žádná z těchto tří automatizací nevolá kotlové relé, TRV ani EMS zápis. Nedošlo ke změně teplotních bezpečnostních mezí, desetiminutového limitu zámku, Flow V4 či vlastníků relé.

## Synchronizace zdrojů

Do canonical `automations.yaml` byly importovány již běžící definice sedmi dříve chybějících automatizací a obou hydraulických automatizací. Import hydrauliky je zachycením existující produkce, nikoli novou provozní změnou. Jednorázový říjnový denní souhrn zůstává vypnutý. Neměnné historické fixtures zůstávají samostatně.

Zdroj `policy_effective.yaml` nyní respektuje již schválené a v HA existující minimum 1 zóny. Start a nezávislý OFF guard se ověřují společnými runtime testy. Ostatní prahy se nemění. Tato oprava zdroje nepotvrzuje fyzický průtok.

## Ověření a omezení

- Lokálně 490 runtime/unit testů PASS na skutečném HA Core 2026.9.2 / Python 3.14.2 se simulovanými zařízeními. Devět nových testů zahrnuje čistý cyklus, změnu 29 °C, transient fault, manuál/recovery/výpadek, podporu, oddělené komfortní metriky a zákaz povýšení surrogate na active readiness.
- Projektové protective checks a diff whitespace check PASS.
- 4/4 změněné konfigurace načteny zpět z HA a strukturálně shodné se zdrojem. 32/32 helper konfigurací přečteno zpět.
- Readback hash: learning `c85daa495782d6eb`, evaluate `3c4267273afe4c14`, readiness `1cf3cdaff2a91d9c`, hydraulic text `b31db6653943b985`.
- To dokládá nasazení konfigurace a simulované chování. Nedokládá ještě nový dokončený produkční 30min vzorek ani odstranění poruch 2964/2965.

## Co zůstává skutečnou závadou k ověření

Bosch uvádí 2964 jako příliš malý průtok výměníkem, 2965 jako příliš vysokou výstupní teplotu. Odpovídající diagnostika je skutečný průtok, tlak, čerpadlo, poloha ventilů a kontrola čidel. PI demand ani počet hlavic skutečný průtok nepotvrzuje. Viz [návod výrobce, tabulka 82](https://junkers-cz-cs-c.boschhc-documents.com/download/file/file/6720889912.pdf), str. 53.

Je třeba fyzicky rozlišit: nečekaný interní WW požadavek/mapování EMS; skutečný stav kontaktu relé; běh a doběh čerpadla; průtočnost a třícestný ventil; správnost teplotních čidel. Pro 2965 z 28. 11. je zvlášť podstatná tepelná špička po zhasnutí hořáku a po vypnutí hlášeného čerpadla. Pro listopadovou 2964 s relé ON a WW OFF nelze příčinu zúžit jen na WW. Vzdálená změna interních parametrů kotle bez tohoto rozlišení není podložena daty a nebyla provedena.

Závěrečné review: vypnutý systém či vypnutý rozvrh se do komfortních metrik nepočítá; regresní test 200×1 °C + 200×2 °C dává průměr 1,50 °C; hydraulické zprávy potvrzují pouze hlášené hodnoty TRV a výslovně uvádějí neověřený fyzický průtok. Do řízení hydrauliky nezasahují.

GitHub při pokusu o squash merge vyžadoval vyřešení review vláken a schválení poslední revize jiným účtem než posledním odesílatelem. Dokud toto schválení není zajištěno, nelze tvrdit shodu HA s main; readback se vztahuje k připravenému PR.
