# Thermostat boundary comparison (offline only)

The requested architecture separates room heat demand (HA) from burner, pump and diverter control (Bosch). The existing WW interlock 1791310763182 interrupts the relay on any active WW flag; the V4 start owner also checks WW flags. The conceptual comparison records the difference between zone demand and the existing interruption, not an alternative executable relay policy.

Evidence: 2026-12-12 12:40 WW edge caused HA relay OFF; pump and valve reported OFF at 12:40:30; subsequent start at 12:49:50 with pump reported OFF preceded 2964 at 12:50:10. Other faults occurred without WW and with pump reported ON. Causation is unknown.

No live or deployable configuration changes. Existing fault, thermal, telemetry, recovery and hydraulic protections remain unchanged. Review with Bosch of the real hydraulic route, physical contact and pump/valve timing is required before considering any change to the WW interlock. No forced restart. The tests verify conceptual evidence labels only; they do not prove physical safety or simulate firmware.
