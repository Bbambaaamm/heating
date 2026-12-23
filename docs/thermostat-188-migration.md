# Přechod na pokojový termostat a návrat k výchozímu stavu

23. 12. 2026 · [Zadání #188](https://github.com/Bbambaaamm/heating/issues/188) · [Inventura řízení](thermostat-188-2026-12-23.md) · [Rozbor 29 °C](thermostat-188-hallways.md)

**Rozhodnutí pro současnou sestavu je přechod odložit.** V obou chodbách je v živé paměti komfortu 29 °C. Centrální skript navíc stále zohledňuje hydraulickou podporu. Pouhé přidání nového termostatu vedle V4 by ponechalo několik cest k ovládání téhož kontaktu. Níže je plán budoucí samostatně schválené změny. Při zpracování nebyly vydány žádné příkazy HA.

## 1. Připravit přesný výchozí stav

| Co zachytit v okamžiku přechodu | Důvod a ověření |
|---|---|
| Konfiguraci HA včetně úložiště UI, YAML, šablon, skriptů, rozvrhů Scheduleru, instalovaných verzí a seznamu integrací | Git není úplná kopie HA. Hlavní větev b564eddb například počítá průměr PI a při chlazení zahrnuje chodby. Živý start používá skupinu osmi příznaků a V4.1 při chlazení chodby vynechává. |
| ID, obsah, otisky, zapnutí a nastavení obnovení po startu pro všechny objekty v inventuře | Případná změna během přípravy vyžaduje nové porovnání. Zvlášť ověřit sedm starších pravidel spravovaných V4 při startu. |
| Stav hlavního povolení, uživatelského režimu, servisu, časovačů, oken, manuálů, Eco, Boost, komfortu a cílů všech osmi zón | Uložit i časy posledních změn a rozlišit přechodnou polohu ventilu od uživatelské volby. Nemanipulovat s příznaky obnovy nebo zámku. |
| Čerstvou kompletní zálohu, její dostupnost mimo zařízení a použitelnost příslušného klíče pro obnovení | Ve výpisu 23. 12. je poslední dostupná automatická záloha z 22. 12. v 05:17 SEČ, HA 2026.12.2, zahrnuje nastavení a databázi. Předchází posledním změnám. Není ověřeným bodem návratu. Klíče a zálohy nepatří do Gitu. |

**Záloha je samostatná překážka přechodu.** Správce záloh a `event.backup_automaticke_zalohovani` shodně hlásí neúspěšné nahrání (`upload_failed`). Dne 23. 12. 2026 začal pokus v 05:39:15 a skončil chybou v 05:39:55 SEČ. Poslední automatická záloha z 22. 12. byla dokončena v 06:11:01 SEČ. Příčina chyby nahrávání ani existence použitelné novější kopie mimo spravovaný seznam nejsou ověřeny. Před změnou ověřit úložiště, úspěšné dokončení nové zálohy i dostupnost jejího obsahu.

Před případným přechodem ověřit obnovu kopie mimo provoz bez vazby na fyzické Zigbee, MQTT a relé. Zajistit místní dohled a možnost vrátit stav bez vzdáleného připojení. Ověřit, že není aktivní závada, servis, zahájená obnova ani čekající zásah. Při problému přechod zastavit. Vlastník již potvrdil kontrolu hydrauliky a zapojení technikem. Vestavěné ochrany, fyzické bezpečnostní obvody a servisní parametry Bosch se nemění.

## 2. Uzavřít návrh před přechodem

- Výsledný celek musí obsahovat jediného běžného vlastníka obou směrů povelu. Připravený termostat čte osm příznaků, hlavní povolení, režim, servis a hlášenou polohu kontaktu. Stavy Off a servis musí při každém startu i po návratu komunikace zabránit nežádoucímu sepnutí.
- Porovnat všechny přímé a nepřímé cesty podle inventury. Současné soubory V4, staré automatizace, servisní skripty, periodické kontroly a testovací skript se nesmějí s novým řízením přetahovat. Ani historický kód nebo stav sběrnice nesmí měnit časování, hlavní povolení, servis či cíle. Přítomnost kolidujícího příkazu nebo neověřeného dynamického cíle je důvod k zastavení.
- Zachovat funkci uživatelského vypnutí a servisu. Oddělit ji od změn komfortu a od automatického nastavování 29 °C. Rozvrhy, časová okna, Eco, Boost, manuál, omezení zařízení a měření místností mají zůstat funkční. Nepřenášet staré pomocné hodnoty bez ověření jejich významu.
- Pro obě chodby ověřit skutečně požadovaný komfort i chování Boost. Historie ukazuje předchozích 21 a 21,5 °C. To samo nepotvrzuje požadované nastavení. Ověřit i případ ztráty spojení během dočasného cíle, návratu s tímto cílem a pozdního potvrzení. Opakované uložení dočasného cíle do komfortu je důvod nepokračovat.
- Zkontrolovat rozdíly přesného znění živých šablon vůči GitHubu, sestavit jednu konzistentní verzi, ověřit ji v izolovaném HA a zachovat přehled změn včetně návratu. Nevydávat testy samotného termostatu za ověření celé instalace.

### Kontrolní seznam pro jednotlivé části

| Část | Stav požadovaný pro přechod | Co porovnat při návratu |
|---|---|---|
| `heating_thermostat_room_request_188` a ostatní vlastníci kontaktu | Jeden vlastník běžných povelů. Přezkoumat osm aktivních přímých automatizací, oba skripty v inventuře a chování při načtení. Žádné souběžné řízení. | Obnovit přesný seznam a zapnutí z okamžiku před přechodem, ověřit nepřítomnost nového vlastníka v původním provozu. |
| Osm požadavků, hlavní povolení, režim a servis | Ověřit původ všech vstupů a oddělení od diagnostiky. Žádná skrytá změna hlavního povolení nebo návratu po startu. | Původní zdroje, názvy, skupiny, vazby, časovače a stav servisu. |
| Osm zón a 23 pravidel Scheduleru | Ověřit přiřazení, teplotní meze, účinná okna, ruční výjimky a Boost. Vyřešit zápis dočasných cílů i opakování starého povelu. | Ověřit cíle vůči právě platnému oknu, stav před a po výpadku, případnou chybnou paměť oddělit od uživatelské volby. |
| Původní V4.1, obnova, servis a starší pravidla | Uzavřít rozdíly Git a HA, oprávnění k zápisům a vazby při restartu. Testy nad odděleným profilem neprokazují shodu původního systému. | Obnovit odpovídající sadu včetně příznaků zapnutí. Při rozporu služby, otisku nebo fyzické polohy nepokračovat. |

## 3. Přejímací zkoušky v simulaci

| Scénář | Co musí platit |
|---|---|
| První a poslední požadavek, více zón, výpadek jedné i všech hlavic | První žádost aktivuje kontakt. Odchod poslední jej uvolní. Nedostupná zóna nemá hlas. Ostatní zóny fungují dál. |
| Přechod přes začátek a konec okna, vypnutý kalendář, Eco, Boost, účinný manuál | Rozvrh mění cíle. Vlastní požadavek vzniká až na základě hlášení hlavice. Chodby nesmějí samy dostat 29 °C ani tuto hodnotu uložit po obnovení spojení. |
| Změny kódů, EMS, teplot, příznaků ventilu, hořáku nebo čerpadla bez změny zón | Nulový rozdíl v povelech, cílech, povolení a obnově oproti kontrolnímu průběhu. Prověřit i vedlejší účinky podpory na cíle. |
| Vypnutí, servis, návrat, restart HA, opětovné načtení, zpožděné hlášení relé | Vyhodnotí se aktuální vstupy. Dřívější požadavek nesmí přepsat vypnutí. Neznámá poloha kontaktu není potvrzením povelu. |
| Obnova zálohy v oddělené kopii | Stav konfigurace a zapnutí odpovídá snímku. Ověřit na novém startu a po načtení rozvrhů. Zkoušky bez přístupu k zařízení. |

Při zkoušce musí být zřejmé, zda jde o pozitivní test výsledného chování, nebo o reprodukci chyby. Zelený test reprodukující 29 °C dokládá, že chyba existuje. Výsledky takového testu nelze použít jako souhlas s přechodem.

## 4. Řízený přechod a přejímka

Při splnění předchozích bodů a po samostatném schválení konkrétní verze provést změnu jako jeden celek v servisním okně za místního dohledu. Přechod plánovat v klidovém stavu soustavy s ověřenou vypnutou polohou kontaktu a bez rozpracované obnovy. Při nejisté poloze, výpadku komunikace s relé nebo zásahu do fyzických ochran nepokračovat. Nespojovat obě regulace. Žádné vynucení zapálení, reset poruchy nebo ruční obcházení zámků.

Po načtení porovnat obsah i skutečné zapnutí s přesnou schválenou verzí. Zkontrolovat režim, servis, povolení, osm oken a cílů i stav relé. Nechat proběhnout přirozený začátek a konec požadavku, včetně změny okna alespoň jedné zóny. Porovnat časovou řadu stavů s očekáváním. Odlišit běžné vlastní cyklování kotle od povelu na kontaktu. Po ověřeném restartu musí platit stejné vlastnictví povelů. Výsledek zaznamenat bez tajných údajů, znovu načíst konfiguraci z HA a doložit shodu s verzovaným zdrojem.

## 5. Návrat a kontrola po návratu

1. Přechod přerušit při druhém zdroji povelů, sepnutí proti vypnutí, chybějícím vypnutí, rozdílu mezi povelem a hlášením, ztrátě ovládání, změně cíle bez odpovídající uživatelské volby, návratu 29 °C, opakovaném přepínání nebo nečekaném vlivu diagnostiky. Uchovat časy, původ povelu, stav zařízení a první neshodu.
2. V místě ověřit stav soustavy a kontaktu. Při nejasném fyzickém stavu předat řízení místnímu technikovi. Obnova konfigurace sama nevrátí skutečnou polohu kontaktu či ventilu.
3. Vrátit celý dotčený soubor vzájemně závislých pravidel, skriptů, pomocných entit a jejich stavů ze snímku bez souběhu obou variant. Pokud je návrat jednotlivých objektů neprůkazný, použít ověřenou zálohu nastavení z okamžiku před změnou. Před návratem databáze nebo dalších částí posoudit ztrátu novějších údajů. Nepřepisovat funkční části domácnosti kvůli jediné automatizaci.
4. Porovnat ID, otisky a zapnutí všech položek se snímkem, včetně automatického zapnutí po startu, starých pravidel a servisních cest. Znovu vyhodnotit aktuální rozvrhy, běžící časovače, komfort chodeb, cíle a dostupnost všech zón. Nevracet historický požadavek přímým povelem na relé. Návrat může vrátit i starou chybu v uloženém komfortu.
5. Ověřit fyzický stav na místě a přirozenou odezvu celého regulačního cyklu. Zapsat, která verze skutečně běží a co zůstává nevyřešeno. Pokud se stav neshoduje, nepokračovat v dalších pokusech o start a ponechat řešení místnímu technikovi.
