# Proč se oběma chodbám vrací 29 °C

23. 12. 2026 · Časy v místě instalace (SEČ) · [Inventura řízení](thermostat-188-2026-12-23.md) · [Plán přechodu a návratu](thermostat-188-migration.md)

**V obou chodbách je 29 °C uložených jako komfort.** Zápis provedly automatizace rozvrhu, když se jim po nedostupnosti vrátila hlavice s dočasným cílem. Přepnutí hlavice na Eco opravilo její okamžitý cíl, ale uložený komfort zůstal na 29 °C. Ten se může znovu uplatnit i bez dalšího spuštění hydraulické podpory.

## Důkazy z HA

Dne 23. 12. ve 13:03:50 hlásilo všech osm hlavic cílových 15 °C. Vytápění bylo povoleno, režim Eco, centrální řízení zapnuto, V4 NORMAL, podpůrná zóna `none`, servis, Boost a ruční výjimky vypnuté. V přízemní chodbě byla naměřena teplota 15,6 °C, v patře 16,9 °C. U obou byl rozvrh právě v komfortním okně. Naměřená teplota, cíl hlavice a paměť komfortu jsou tři různé údaje.

V historii všech osmi `input_number.<zóna>_last_comfort` od 16. 12. 12:57:44 do 23. 12. 12:57:44 bylo pět přechodů z jiné hodnoty na 29 °C v chodbě v patře a tři v přízemí. U ostatních šesti zón žádný. Počáteční snímek se nepočítá. Jde o změny uložené hodnoty, nikoli počet příkazů či všech dočasných cílů. Všech osm přesných časů změny má v deníku HA odpovídající záznam spuštění rozvrhu stavem příslušné hlavice. Původ poslední dvojice změn dokládá následující časová osa.

| Událost 22. 12. podle historie a deníku | Chodba 1. patra | Chodba a WC v přízemí |
|---|---|---|
| Předchozí paměť komfortu | 21,5 °C | 21 °C |
| Automatika vybrala podpůrnou zónu | 16:24:02 | 16:31:00 |
| Hlavice hlásí cíl 29 °C | 16:24:38 | 16:31:12 |
| Hlavice nedostupná | 16:27:10 | 16:31:57 |
| Výběr podpory zrušen | 16:27:21 | 16:32:12 |
| Centrální skript přeskočil Eco 15 °C kvůli nedostupnosti | 16:27:30 | 16:32:21 |
| Návrat hlavice s cílem 29 °C | 16:30:01 | 16:33:09 |
| Rozvrh zapsal 29 °C jako komfort | **16:30:05** | **16:33:12** |
| Hlavice opět hlásí 15 °C | 16:30:15 | 16:36:57 |

Zápis do paměti komfortu v obou případech výslovně přiřazuje deník HA ke změně stavu příslušné hlavice. V patře jde o `automation.rozvrh_1_patro_chodba_bp` (1764055097440), v přízemí o `automation.rozvrh_prizemi_chodba_zachod_bp` (1764142337779). Po dobu sledované sekvence byl režim Eco, V4 NORMAL, servis i obě ruční výjimky vypnuté.

V patře deník v 16:25:23 přímo potvrdil 29 °C s důvodem `hydraulic_support_single_requester`. V přízemí výběr podpory a volání skriptu předcházejí hlášení hlavice. Odpovídající výslovné potvrzení původního příkazu s důvodem v deníku chybí, takže tento původ je pravděpodobný. V přízemí navíc proběhla další volba podpory od 16:34:02 do 16:37:58, již po zápisu komfortu. Příčina samotné ztráty spojení není prokázána. Z této dvojice událostí nelze odvodit příčinu všech starších změn.

## Jak se dočasný cíl uloží

[Šablona rozvrhu](../blueprints/automation/heating/smart_zone_schedule.yaml) čeká na změnu atributu teploty trvající dvě sekundy. Rozpoznává změny vyvolané nadřazenou akcí, shodu s očekávaným cílem a hlášení vybrané podpůrné zóny. Živé pravidlo podpory rozpoznává cíl alespoň 28 °C, verze v Gitu očekává 29 °C s tolerancí 0,1 °C. Obě závisejí na tom, že zóna je dosud vybraná.

Po zrušení podpory může potvrzení nebo návrat s předchozím cílem přijít bez identifikátoru uživatele a bez nadřazené akce. Rozvrh pak změnu může vyhodnotit jako otočení hlavicí. V režimu Eco při zapnutém rozvrhu a vypnutém Boostu se hodnota 29 °C liší od očekávaných 15 °C, překračuje Eco nejméně o 0,2 °C a liší se od uloženého komfortu o více než 0,1 °C. Větev pro ruční změnu ji uloží. Tyto podmínky vysvětlují chování v testu. Deník dokládá zpracovatele a čas zápisu, nikoli obsah každého přeneseného Zigbee rámce.

## Cesty k 29 °C v čitelné konfiguraci

| Zdroj v HA a stav 23. 12. | Dopad |
|---|---|
| Servisní automatizace `heating_service_mode_guard` zapnuta, samotný servis vypnut | Při vstupu do servisu a po startu se zapnutým servisem umí nastavit 29 °C všem osmi hlavicím. Jde o dvě skupiny po osmi akcích. |
| V4.1 `1790189620167` zapnuta | Šest hromadných akcí ve třech dvojicích při chlazení, jeho obnovení nebo opakované závadě během zkoušky. V živé verzi zahrnují šest místností mimo obě chodby. Výchozí Git b564eddb zahrnuje i chodby. |
| Staré pravidlo `heating_boiler_low_flow_package_guard` vypnuto | Obsahuje osm pevných příkazů pro všechny místnosti. Vypnuté pravidlo nevysvětluje aktuální zápis. |
| Spuštění podpory `heating_hydraulic_support_start` vypnuto, dohled `heating_hydraulic_support_guard` zapnut | První může vybrat chodbu a žádat 29 °C, druhé může žádat jejich udržení při existujícím výběru. V okamžiku kontroly nebyla vybrána žádná zóna. |
| [Centrální skript](../heating/control/refactor_mode_schedule_override.yaml) `heating_apply_zone_target` | Při výběru dané hlavice, povolení topení a V4 NORMAL vynucuje minimum 29 °C i pro základ Eco. U hlídaného opakování povelu nejsou výběr podpory a stav V4 mezi porovnávanými vstupy. V simulaci při ztrátě prvního potvrzení a zrušení podpory během čekání odešel znovu původní povel 29 °C. Teprve nový přepočet vrátil 15 °C. V živém incidentu toto opakování není doloženo. |
| Rozvrhy, běžné přepočty, změny režimu a start HA | Auto v aktivním okně přebírá uložený komfort. Účinná ruční výjimka ho může použít také v Eco. Vypnutí samotné podpory již uloženou hodnotu nesmaže. Zapnuté pravidlo `1790499115808` navíc při nesouladu znovu uplatňuje ruční cíl. |
| [Boost](../heating/control/mode_boost.yaml) a záložní běh rozvrhů při vypnutém centrálním řízení | Součet komfortu a přírůstku může dát 29 °C nebo více. Pokud v záložním režimu komfort chybí, bere Boost cíl z hlavice, při jeho absenci 21 °C. V testu vyšlo 28 + 1 = 29 °C i bez hodnoty v paměti komfortu. Záložní větve mohou nastavovat hlavice přímo. Horní mez hlavice v přízemí u Michala je 29 °C, takže i vyšší výpočet lze omezit na tuto hodnotu. Obě chodby hlásí maximum 35 °C. |
| Skript obnovy `heating_restore_schedule_after_service` | U ostatních zón může obnovit vypočtený komfort či Boost. U chodeb s cílem, který by se mohl zaokrouhlit na 29 °C nebo je vyšší, odmítá platnost cíle. To může bránit potvrzení obnovy všech zón. Pro tento incident není takové čekání prokázáno. Výchozí [skript v Gitu](../scripts.yaml) tuto kontrolu chodeb nemá. Test jeho výpočtu pro obě chodby dává v Auto 29 °C a v Boostu 30 °C. Výchozích 29 při chybějícím údaji o maximu je horní mez, která sama nižší cíl nezvyšuje. |

Dne 23. 12. ve 13:09:56 byly v HA vypnuté také všechny tyto starší automatizace, které podle [zdrojů v Gitu](../automations.yaml) umějí zapnout servis a nepřímo tak vyvolat jeho povely. Jde o `heating_boiler_low_flow_hard_guard`, `1790189552180`, `1790189679088`, `heating_flow_relief_fault_recovery_reconciler_v2`, `heating_flow_relief_timeout_guard` a `heating_trv_test_timeout_20260920`. Tuto možnost má i vypnuté pravidlo průtoku uvedené v tabulce. Stav zapnutí každé automatizace je třeba ověřit i při návratu staré konfigurace.

Vyhledání `climate.set_temperature` v HA vrátilo 12 automatizací (osm instancí rozvrhů, Boost, servis, V4.1 a staré pravidlo průtoku), dva skripty a žádnou scénu. Zahrnuty byly také odkazy na skripty, proměnné cíle a pomocné hodnoty. U 23 pravidel Scheduleru byly cílem příznaky oken. Samotná okna neposílají číslo 29. Nebyl nalezen samostatný přímý zápis hodnoty 2900 v setinách stupně. Rozsah nezahrnuje neviditelné externí klienty, vnitřní firmware nebo fyzické otočení hlavicí.

## Srovnání v oddělené simulaci

| Místnost | Komfort ze snímku | Eco | Auto podle oken | Boost +1 °C |
|---|---:|---:|---:|---:|
| Sklep Michal | 16 | 15 | 15 | 17 |
| Přízemí Michal | 15,5 | 15 | 15 | 16,5 |
| Přízemí chodba a WC | **29** | 15 | **29** | **30** |
| Jídelna | 26 | 15 | 26 | 27 |
| Kuchyň | 22,5 | 15 | 22,5 | 23,5 |
| Koupelna | 23 | 15 | 23 | 24 |
| Chodba 1. patra | **29** | 15 | **29** | **30** |
| Máma 2. patro | 22 | 15 | 22 | 23 |

[Společný test](../tests/test_thermostat_profile_house_runtime.py) načítá 20 automatizací v dočasné instanci Home Assistant Core. Obsahuje jeden termostat, osm rozvrhů, tři pravidla synchronizace a startu, pět pravidel Boost a tři pravidla centrálního řízení. Zpracování cíle používá skutečnou sekvenci centrálního skriptu z Gitu. [Test kalendáře](../tests/test_thermostat_profile_calendar_runtime.py) přehrává začátek a konec okna v centrálním i záložním režimu. [Sestavení testů](../tests/thermostat_simulation.py) kontroluje počet a jedinečnost pravidel a další statické povely k relé.

Vstupy vycházejí ze snímku HA z 23. 12. ve 12:54:42. Tabulka uvádí teploty ve stupních Celsia. Auto a Boost proběhly pouze v simulaci. Pro srovnání při dříve uložených 21 °C a 21,5 °C vychází Auto na 21 °C a 21,5 °C a Boost na 22 °C a 22,5 °C. Dřívější hodnoty nejsou potvrzením požadovaných teplot.

- Při zachovaném výběru podpory se zkušební hlášení 29 °C neuloží. Při stejném návratu po zrušení výběru se uloží v obou chodbách. Pozdější aplikace Eco je z paměti neodstraní. V simulaci příznak čekání na synchronizaci odkládá centrální opravu, aby se nejdřív zpracovalo skutečné dvousekundové hlášení obou hlavic. Tento způsob řízení pořadí událostí nedokazuje restart HA během incidentu ani pravděpodobnost souběhu.
- Samotné změny zkoušených údajů kotle nevyvolaly povely v odděleném profilu. Při vybrané podpoře však centrální skript v Eco a při NORMAL dal chodbě 29 °C. Po přepočtu při RESTORING dal 15 °C. Model hlavice změnil požadavek a následně se změnila poloha simulovaného relé. Zkouška ukazuje rozdíl při přepočtu. Změna V4 sama o sobě nemusí přepočet spustit. Tato nepřímá vazba brání přijetí sestavy.
- Model hlavice hlásí požadavek při cíli nad umělou pokojovou teplotou 19 °C. Služby potvrzují povel v paměti, část čekání je zkrácena a pro změny režimu se vyvolává přepočet. Příznaky dostupnosti, časová okna a vstupy zařízení jsou pod kontrolou testu. Při zkoušce ukončení Boostu nastaví test krátký konec platnosti, časový spouštěč HA přepne do Auto a po aktualizaci vypočteného příznaku Boost se vyhodnotí rozvrh. Při načítání se kontrolují také chyby registrace spouštěčů. Nejde o měření PI, tepelného výkonu, fyzického sepnutí, přesného časování nebo komunikace Zigbee.
- Testy nespouštějí souběžně staré vlastníky relé, fyzická zařízení ani kompletní kopii živého HA. Výchozí zdroj v Gitu a instalace se liší. Skript se spouští pro každé volání zvlášť, takže test neověřuje řazení více současných požadavků v jeho frontě. Pro obnovu se hodnotí pouze šablona návrhových cílů z Gitu. Pro záložní Boost se vykonává vlastní posloupnost akcí při splněných předpokladech. Zelený výsledek u scénářů `test_exposes_*` znamená, že se závada podařila zopakovat. Před přechodem je nutné změnit očekávání na opravené chování a zopakovat zkoušky nad přesnou výslednou konfigurací.
