"""Historical comparison only. The standalone draft uses no legacy rows."""
import asyncio
from copy import deepcopy
from functools import partial

import test_heating_runtime as runtime


def install_trvs(h):
    h.hass.services.async_register("climate", "set_temperature", partial(trv_report, h))


async def trv_report(h, call):
    # Only the simulated device generates demand, never the schedule itself.
    await h.service(call)
    target = call.data["entity_id"]
    entity = target[0] if isinstance(target, list) else target
    attrs = h.hass.states.get(entity).attributes
    request = "on" if attrs["temperature"] > attrs["current_temperature"] else "off"
    h.set(f"binary_sensor.{entity.split('.')[1]}_potrebne_teplo", request)


def schedules(h, *, full=False):
    rows = []
    rooms = []
    for source in runtime.read("automations.yaml"):
        spec = source.get("use_blueprint", {})
        if spec.get("path") != "heating/smart_zone_schedule.yaml":
            continue
        row = h.expanded_blueprint("smart_zone_schedule", spec["input"])
        row.update(id=source["id"], alias=source["alias"])
        rows.append(row)
        rooms.append(spec["input"]["climate_entity"])
    h.assertCountEqual(rooms, [f"climate.{zone}" for zone in runtime.ZONES])
    if full:
        rows.extend(runtime.read(runtime.SCHEDULE_SYNC)["automation"])
        rows.extend(runtime.read(runtime.BOOST)["automation"])
    else:
        rows.append(runtime.automation(runtime.SCHEDULE_SYNC, "heating_sync_schedule_helpers"))
    return rows


async def load_legacy_comparison(h, *, extra_rows=(), dispatch=True, startup=False):
    rows = deepcopy(runtime.read("profiles/thermostat/room_request.yaml")["automation"])
    h.assertEqual(len(rows), 1)
    if dispatch:
        rows.extend(deepcopy(runtime.read(runtime.DISPATCH)["automation"]))
    rows.extend(deepcopy(list(extra_rows)))
    h.assertEqual(len(set(str(row["id"]) for row in rows)), len(rows))
    for row in rows[1:]:
        for token in ("switch.kotel_rele_spinac", "switch.turn_on", "switch.turn_off", "switch.toggle"):
            h.assertNotIn(token, str(row["action"]), row["id"])
    for row in rows:
        # Scale the central debounce and boot sleeps, keeping the decision logic.
        if row["id"] in {"heating_dispatch_mode_schedule_override", "heating_startup_schedule_sync"}:
            for step in row["action"]:
                if "delay" in step:
                    step["delay"] = {"milliseconds": 80}
    async with asyncio.timeout(20):
        await h.load_automations(rows, startup=startup)
        if startup:
            await h.hass.async_start()
        await h.hass.async_block_till_done()
    for entity in h.hass.states.async_all("automation"):
        h.assertEqual(entity.state, "on", entity.entity_id)
