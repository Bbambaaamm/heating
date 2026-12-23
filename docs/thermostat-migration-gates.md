# Unified thermostat migration — design only

> Historický podklad. Pro rozhodnutí vlastníka z 23. 12. 2026, chování při ztrátě hlavice a stav implementace viz [profil termostatu a audit vazeb](thermostat-188-2026-12-23.md). Níže je zachován původní záznam.

Status: NO-GO for production. No changes to HA, boiler or existing safety owners.
Authority: AGENTS.md; PRs #184 and #185; issue #151.
The boiler does not supply domestic hot water. WW flags are reported internal states, not proof of domestic water use.

## Ownership inventory (live read-only enumeration 2026-12-16)
Preserve all eight room schedule blueprints, central dispatch, modes, manual overrides, external temperature inputs, and predictive shadow.
Normal relay owners: 1791376426962 (ON), kotel_turn_off_by_policy (OFF).
Independent safety candidates for dependency review, not removal: heating_v4_relay_lockout_guard, 1791310763182 (WW interlock), 1790189620167 (V4 state machine), heating_mode_logic_clean, heating_service_mode_package_hard_guard, heating_service_mode_hard_guard, heating_service_mode_guard, hydraulic support start/guard, lockout limit, V4 periodic reconcile and restore script.
Legacy disabled: kotel_turn_on_by_policy, heating_boiler_low_flow_package_guard, heating_boiler_low_flow_hard_guard, V2 relief block/recovery/reconciler/timeout, historical observation and TRV tests. Do not delete until references and replacement coverage are verified.
Passive diagnostics and learning stay separate; investigate stale core watchdog required IDs.
This classification is provisional; read every configuration body and resolve dynamic targets before cutover.

## Stages and acceptance
1. Freeze exact source HEAD and read live configurations, helper values and enable states; capture rollback backup and semantic diff. No competing normal ON owners.
2. Qualified Bosch/hydraulic review: actual relay interface, minimum physical flow, pump/valve timing, TW1 configuration, and 2964/2965 faults including relay OFF. No EMS writes. Unknown evidence blocks deployment.
3. Offline model and shadow: compare demand independently of authorization; preserve existing safety precedence and timing. Replay recorded demand, WW edges, stale PI, telemetry loss, hot block, fault, recovery, manual OFF, service, reload, and restart. Include real root YAML native tests, not only model fixtures.
4. Only after independent review and exact-head CI on HA 2026.12.2, prepare an atomic ownership-only cutover plan. No relaxation of existing safety predicates; no removal of WW interlock or recovery actions under this stage. Validate configuration and prove no overlapping normal owners before activation. Separate explicit safety approval required.
5. Post-change acceptance (future approved deployment): observe natural cycles, compare intent, relay, burner, pump, WW flags, room targets and fault events. No forced start. Require no unexpected ON, no lost OFF, no corrupted setpoint, no safety regression. Record exact readback and Git parity.
6. Rollback: on discrepancy, stop migration and obtain safety review; restore exact pre-change configurations and enable states through approved release procedure, verify original ownership and configuration. Never clear a fault or force a relay to restore service. Preserve incident evidence. Any current fault or unsafe condition takes precedence over rollback.

## Current limitations
The offline unified model emits labels only. It is not a deployable controller. Physical hydraulic evidence, full live/source parity, runtime replay, independent safety approval and successful exact-head CI remain mandatory gates.
