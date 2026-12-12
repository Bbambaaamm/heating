"""Run against the existing Observer SQLite database, never write to it."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import sys
from datetime import datetime
import importlib.util
spec=importlib.util.spec_from_file_location("mechanisms",Path(__file__).resolve().parents[1]/"custom_components/heating_observer/mechanisms.py")
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

def report(path,start,end):
    counts=Counter()
    records=[]
    with sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        coverage=db.execute("SELECT min(captured_at),max(captured_at) FROM state_samples").fetchone()
        for ident,t,obs,timeline in db.execute("SELECT incident_id,occurred_at,observation,timeline FROM incidents WHERE occurred_at>=? AND occurred_at<? AND incident_type='boiler_fault_code' ORDER BY occurred_at",(start,end)):
            result=module.classify({"t":t,"prelude":json.loads(timeline)})
            counts.update(result["labels"])
            records.append({"id":ident,"t":t,"code":json.loads(obs).get("service_code"),**result})
    return {"start":start,"end":end,"coverage":coverage,"incident_count":len(records),"labels_overlap":True,"counts":dict(counts),"records":records,"unit":"stored incident clusters, not all fault transitions"}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("database",type=Path)
    p.add_argument("--start",required=True)
    p.add_argument("--end",required=True)
    a=p.parse_args()
    times=[datetime.fromisoformat(s) for s in (a.start,a.end)]
    if any(t.tzinfo is None for t in times) or times[0]>=times[1]:
        p.error("ordered timezone-aware bounds required")
    print(json.dumps(report(a.database,*(t.timestamp() for t in times)),ensure_ascii=False,indent=2))
