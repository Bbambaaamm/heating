# WW early relief: offline preparation, not an active repair

## Decision

Prepared against main `56e399f8e09dd241af6598b9c8e4f57afc2d5cb0`, tree
`c3f8dd53d8e56dbb0b0fb255ddd67f0211ed603b`. The existing Flow V4 source
matches the live readback (`4c14ac71c6aa4fd1`, accounting for API key aliases).
The root automations, policies, scripts and HA remain unchanged.

No evaluated rule qualifies for autonomous activation. A temporal association
is established; prevention, physical flow and the cause of the boiler faults
are not established. The prepared candidate is outside every runtime loader.
Its feature switch is additionally OFF by default. It must replace the same
owner, not be installed as a second automation.

WW means the reported internal Warmwasser indication. This boiler does not
supply domestic hot water. A WW indication does not establish a physical valve
position or legitimate hot-water use. **It is not a reason to force the heating
relay ON**: that requests heat, cannot guarantee pump flow, conflicts with the
interlock and could add heat to the incident.

## Source coverage

| Source | Coverage | What it establishes |
|---|---|---|
| Daily Recorder statistics | 2026-09-30 through 2026-11-29, 61 complete local days | 1,169 CH counter increments, 99 WW increments, 6,062.8 kWh reported gas-energy counter; 11 daily block maxima >=90 C, max 108.2 C |
| PDF embedded histories | 2026-11-20 05:20 through 2026-11-30 10:13:47 CET | 832 service-code records, 34 entries to 2964 and 8 to 2965; 122 complete WW OFF-to-ON episodes |
| Additional targeted Recorder reads | One minute before through five minutes after each of those 122 WW onsets | 3,700 temperature states; all windows returned without pagination |
| October/early-November archives | Dated cases and audit windows linked below | Similar post-burner-stop peaks: 87.8 C on Oct 10 and 92.9 C on Nov 4; not a complete two-month fault count |
| Current observer services | Checked during this preparation | No heating_observer export/query services exposed; the full original SQLite database was not replayed |

The PDF SHA and current configuration hash are in the cohort metadata. Each
episode's historical configuration hash is explicitly unknown. Overlapping
archives are not summed. Neither daily maxima nor 500 retained observer
episodes supply a full two-month event history. No estimate of efficiency,
weather-adjusted savings, or faults per 100 starts is made from mixed coverage.

## Reproducible comparisons

Run from the repository root:

```sh
python scripts/replay_ww_early_relief.py
python scripts/replay_ww_early_relief.py --threshold 65 --rate 10
```

The cohort contains actual temperature samples, reported burner/pump states,
WW onset/end and subsequent code labels. A first query-boundary row is marked
synthetic for timestamp purposes and cannot establish freshness or slope.
Only reports at/before each decision can be used. Labels never enter decision
functions. Unknown, future or nonfinite values fail candidate eligibility.

| Exploratory rule | Proposed episode commands | Commands with no code within 5 min | Matched 2965 episodes | >=60 s lead to 2965 |
|---|---:|---:|---:|---:|
| WW after current/recent reported heating, block >60 C, temperature report <=30 s old | 60 | 52 | 8/8 | 8/8 |
| After reported burner/pump stop, block >60 C, rise >=5 K/min | 71 | 63 | 8/8 | 3/8 |
| Both preceding contexts and subsequent rise | 58 | 50 | 8/8 | 3/8 |

The first row differs from the preliminary 62/54 comparison: the executable
model requires an actual fresh temperature report, a strict >60 C comparison,
and permits an explicitly reported OFF transition within the preceding 10 s
to tolerate asynchronous WW/relay/burner reports. Native execution timing may
still differ from recorded arrival timing; the replay is not a live contract.

The sensitivity grid (40-70 C and 2/5/10/15 K/min) is published in the results
JSON. The entire set was inspected during design. **There is no independent
holdout and no measured prevention result.** Increasing the onset threshold
to >65 C reduces proposed commands but misses one of eight overheats.

No-code episodes are not necessarily false alarms or unnecessary cooling:
existing protections affected their observed outcome. No counterfactual
temperature trajectory or room-comfort penalty is invented. At most, the warm
rule proposes 60 episode commands and up to 480 opening-target requests; later
mode, retry and restore traffic are not measured by this replay.

For four of the eight 2965 episodes, an unused no-code comparison was found
within 3 C at onset and 300 s of previous burner duration, with the same
reported pump state. The other four have no such comparison. Pair IDs and
feature differences are stored in the cohort. These are exploratory matches,
not proven equivalent controls: physical flow, room-demand history and exact
historical configuration versions are incomplete. WW controls alone also do
not evaluate all heating stops without WW or every 2964 with no WW precursor.

## Prepared integration

`heating/analysis/ww_early_relief.py` builds an offline replacement of the
existing Flow V4 object. `docs/candidates/flow-v4-ww-early-relief.yaml` is the
generated reviewable result, not included by configuration.yaml.

The candidate adds a native OFF-to-ON trigger for WW valve/charging/tapwater
indications. Before a restart-mode run can start it requires NORMAL, an
explicit feature enable, no active episode/service mode, connected EMS,
fault-clear, a fresh valid block temperature >60 C, and current/recent ON
reports of both burner and relay. An unavailable-to-ON reconnect cannot trigger
this branch. A separate episode marker preserves its origin across reloads.

It enters the existing owner's emergency branch: master and relay OFF before
opening the same two TRV batches. The existing manual/Boost protections and
actual restore script remain responsible for targets. Other WW edges and
progress events do not cancel an opening run. Missing acknowledgements cannot
be labelled physical flow. Candidate notifications explicitly state this.

An early episode cannot restore simply because the short WW signal ends. It
requires all WW indications OFF, the original cooling/flow-response criteria
and at least 180 s since entry. This exploratory hold was chosen because the
latest observed peak was about 170 s after WW onset; it is not independently
validated and does not prove adequate pump flow. It does not extend the
existing ten-minute historical-lock limit or authorize ignoring active heat
and fault guards. Feature disable during an episode does not abort cooling.

The selected >60 C threshold reuses the current below-60 restoration boundary
to explore a warm episode; it is not a manufacturer flow or preheat setting.
The 10 s recent-transition and 30 s freshness allowances are explicit
engineering assumptions for roughly 10 s EMS reporting, not fitted success
guarantees. No parameter is sent to the Bosch boiler.

## Testing and deployment status

The dedicated tests exercise actual HA automation triggers/conditions/actions
with fake devices. They cover disabled/missing enable, cold/unavailable inputs,
bus/service exclusions, duplicate WW while opening, early WW end, cooling hold,
fault preemption, normal-start exclusion, unacknowledged TRV, restart retention,
the ten-minute limit, and real restoration of the current manual/schedule target.
Pure replay tests verify label independence and reject future, boundary and
invalid evidence. Full matrix results are recorded in the draft PR.

No main merge, helper creation, automation reload or live actuator command was
performed. The active graph remains unchanged. A future change must preserve
the same owner ID, explicitly establish helper state, use fresh config hashes,
complete project checks and current authorized review, and read back the changed
HA objects. Do not install this candidate merely because its unit tests pass.

## Physical diagnostic task

Two different sequences require measurement: unexpected ignition while the
reported heating relay is OFF, and a rising temperature after flame/pump
reports turn OFF. Simultaneously record actual heat-exchanger flow, physical
pump operation, valve position, independent flow/return temperature, pressure,
relay contact and the boiler's external request input. Compare these with EMS
reports and ionization/start counters. The technician must establish the
required flow and measurement limits for the exact appliance and circuit.

Do not assume a radiator path is connected when WW is indicated. If the actual
three-way valve isolates radiators, opening their TRVs cannot establish that
path. Do not prescribe a pump, valve or relay replacement before a distinguishing
measurement. A read-only export of the existing observer database would close
the historical gap; it is not a reason to delay the already prepared offline work.

## References

- [Original service evidence](https://chatgpt.com/library?file_id=libfile_81eb229381dc8191a6bf9994dca41be4&account_id=personal)
- [Analysis and execution prompt](https://chatgpt.com/library?file_id=libfile_bf165b9f20fc8191a00dcebc53e7fc26&account_id=personal)
- [October 28 audit](https://chatgpt.com/library?file_id=libfile_faaa3e1a7f408191bbd62af06569ad6e&account_id=personal)
- [November 4 audit](https://chatgpt.com/library?file_id=libfile_afec940f813c8191ac20e9ae16f51159&account_id=personal)
- [Bosch 6720889912, fault table 82](https://junkers-cz-cs-c.boschhc-documents.com/download/file/file/6720889912.pdf)

The user-authorized scope is offline preparation and validation. Successful
software tests cannot establish that the physical boiler was repaired.
