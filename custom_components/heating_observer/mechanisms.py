"""Read-only mechanism evidence, not causal attribution or control."""
from collections import Counter
import math

def num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None

def ordered(samples):
    return sorted((s for s in samples if isinstance(s, dict) and num(s.get("t")) is not None), key=lambda s: s["t"])

def ww(s):
    values = [s.get(k) for k in ("dhw", "dhw_valve", "dhw_recharging")]
    return True if True in values else False if all(v is False for v in values) else None

def edges(samples, field, before, after):
    return [b["t"] for a,b in zip(samples,samples[1:]) if 0 < b["t"]-a["t"] <= 45 and not a.get("gap") and not b.get("gap") and not a.get("quality") and not b.get("quality") and a.get(field) is before and b.get(field) is after]

class WWCycleAgent:
    def analyze(self, samples, t):
        recent=[s for s in samples if 0 <= t-s["t"] <= 60 and not s.get("quality") and not s.get("gap")]
        seen=any(ww(s) is True for s in recent)
        return {"label":"WW","observed":seen,"coverage":bool(recent),"physical_dhw_confirmed":False}

class IgnitionAgent:
    def analyze(self,samples,t):
        starts=edges(samples,"gas",False,True)
        recent=[v for v in starts if 0 <= t-v <= 60]
        start=recent[-1] if recent else None
        context=next((s for s in samples if s["t"]==start),{}) if start is not None else {}
        return {"label":"IGNITION","observed":start is not None,"start":start,"relay_reported":context.get("relay"),"physical_contact_confirmed":False}

class ThermalCoastAgent:
    def analyze(self,samples,t):
        stops=[v for v in edges(samples,"gas",True,False) if 0 <= t-v <= 180]
        rise=None
        if stops:
            stop=stops[-1]
            vals=[]
            for s in samples:
                if stop <= s["t"] <= t and s.get("gas") is False and not s.get("quality") and not s.get("gap"):
                    measured=num(s.get("block_reported_at"))
                    value=num(s.get("block"))
                    if measured is not None and value is not None and stop <= measured <= s["t"] and s["t"]-measured <= 45:
                        if not vals or measured>vals[-1][0]:
                            vals.append((measured,value))
                elif stop <= s["t"] <= t:
                    vals=[]
                    break
            if len(vals)>=2 and vals[0][0]-stop<=45:
                rise=max(v for _,v in vals)-vals[0][1]
        return {"label":"COAST","observed":rise is not None and rise>0,"rise_k":rise,"causality_confirmed":False}

class HydraulicAgent:
    def analyze(self,samples,t):
        counts=[]
        for s in samples:
            if not 0 <= t-s["t"] <= 60 or s.get("quality") or s.get("gap"):
                continue
            zones=s.get("zones")
            if isinstance(zones,dict) and zones and all(isinstance(z,dict) and z.get("state") in ("heat","off") and num(z.get("pi")) is not None for z in zones.values()):
                counts.append(sum(z["state"]=="heat" and z["pi"]>=10 for z in zones.values()))
        minimum=min(counts) if counts else None
        return {"label":"HYDRAULIC_PROXY","observed":minimum is not None and minimum<3,"min_requesting":minimum,"physical_flow_confirmed":False}

def classify(incident):
    t=num(incident.get("t"))
    samples=ordered(incident.get("prelude") or [])
    samples=[s for s in samples if t is not None and t-600 <= s["t"] <= t]
    evidence=[a.analyze(samples,t) for a in (WWCycleAgent(),IgnitionAgent(),ThermalCoastAgent(),HydraulicAgent())] if t is not None else []
    return {"labels":[e["label"] for e in evidence if e["observed"]] or ["UNKNOWN"],"evidence":evidence,"root_cause":"UNKNOWN","actuator_control":False}
