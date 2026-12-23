# Termostat #188 – soubory pro přechod

Tato složka se v Home Assistantu nenačítá automaticky. Verze vychází z profilu na b7b0710. Provozní stav se ověřuje v HA.

* `heating/` obsahuje výslednou podobu dotčených balíčků. Zůstávají pomocníci, časovače a zobrazení pro původní panely. Nová okna zpracovávají pouze Scheduler. Rychlý Boost končí také při přímé volbě Eco nebo Auto.
* V kořenovém seznamu automatizací nahrazuje sedm položek z `thermostat-automations.yaml` soubor pravidel uvedený v `retired-ids.json`. Ostatní položky ze živé instalace se zachovávají v původním pořadí. Soukromá pravidla domácnosti nejsou součástí tohoto vydání.
* Prázdný `scripts.yaml` odpovídá zdroji obsahujícímu pouze původní obnovu V4 a jednorázovou zkoušku relé. Skript pro ruční volbu je v samostatném balíčku.
* Cíle i paměť komfortu zůstávají v HA. Pro neplatný vysoký komfort chodeb použije profil Eco. Neodvozuje z historické teploty novou uživatelskou volbu.

Při jiné vstupní konfiguraci je nutné znovu prověřit její vazby. Pro návrat slouží původní soubory ze stejného okamžiku v dané instalaci. Původní stav v kořeni repozitáře se od živé verze liší. Podrobnosti jsou v [plánu přechodu](../../docs/thermostat-188-migration.md).
