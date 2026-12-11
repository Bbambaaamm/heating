/* Shared display/editor model. Never controls climate, relay or safety helpers. */
(function (root) {
  'use strict';
  const DAYS = ['mon','tue','wed','thu','fri','sat','sun'];
  const LABELS = ['Po','Út','St','Čt','Pá','So','Ne'];
  const clone = x => JSON.parse(JSON.stringify(x));
  const canonical = x => JSON.stringify(x, function(k,v) { return v && !Array.isArray(v) && typeof v === 'object' ? Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])) : v; });
  // Scheduler fills empty optional fields when reading persisted timeslots.
  const normalizeSlots = slots => (slots||[]).map(s=>({...s,conditions:s.conditions||[],condition_type:s.condition_type??null,track_conditions:s.track_conditions??false,actions:(s.actions||[]).map(a=>({...a,service_data:a.service_data||{}}))}));
  function persistentRule(rule){if(!rule)return rule;const r=clone(rule);delete r.next_entries;delete r.timestamps;r.timeslots=normalizeSlots(r.timeslots);return r;}
  function editPayload(fresh,next){return {entity_id:fresh.entity_id,timeslots:clone(next.timeslots),weekdays:clone(next.weekdays),start_date:fresh.start_date??null,end_date:fresh.end_date??null};}
  function minute(s, end = false) {
    if (!/^(\d{2}):(\d{2})(?::00)?$/.test(s || '')) throw Error('Použijte čas HH:MM; sekundy musí být nula.');
    const [h,m] = s.split(':').map(Number);
    if (m > 59 || h > 24 || h === 24 && (m || !end)) throw Error('Neplatný čas.');
    return h * 60 + m;
  }
  const clock = n => `${String(Math.floor(n/60)).padStart(2,'0')}:${String(n%60).padStart(2,'0')}`;
  const formatters = new Map();
  function zoned(date = new Date(), tz = 'Europe/Prague') {
    if(!formatters.has(tz))formatters.set(tz,new Intl.DateTimeFormat('en-GB',{timeZone:tz,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}));
    const p = Object.fromEntries(formatters.get(tz).formatToParts(date).map(x=>[x.type,x.value]));
    const iso = `${p.year}-${p.month}-${p.day}`;
    return {iso, day:(new Date(iso+'T12:00:00Z').getUTCDay()+6)%7, minute:Number(p.hour)*60+Number(p.minute)};
  }
  function dayMatches(rule, day, iso, today, workday) {
    const days = rule.weekdays || [];
    if (rule.start_date && iso < rule.start_date || rule.end_date && iso > rule.end_date) return false;
    if (iso === today && ['on','off'].includes(workday?.state)) {
      if (days.includes('workday')) return workday.state === 'on';
      if (days.includes('weekend')) return workday.state === 'off';
    }
    const work = workday?.attributes?.workdays || DAYS.slice(0,5);
    return !days.length || days.includes('daily') || days.includes(DAYS[day]) || days.includes('workday') && work.includes(DAYS[day]) || days.includes('weekend') && !work.includes(DAYS[day]);
  }
  function inspect(rule, helper) {
    const errors = [], intervals = [];
    if (rule.repeat_type !== 'repeat') errors.push('Jednorázový nebo pozastavovaný plán: použijte původní Scheduler.');
    if ((rule.weekdays||[]).some(x=>!DAYS.concat(['daily','workday','weekend']).includes(x))) errors.push('Neznámý typ dne.');
    const slots = rule.timeslots || [];
    if (!slots.length) errors.push('Chybí úplné časové úseky.');
    let cursor = 0;
    for (const [index,slot] of slots.entries()) {
      try {
        const start = minute(slot.start), stop = slot.stop === '00:00:00' || slot.stop === '00:00' ? 1440 : minute(slot.stop,true);
        if (start !== cursor || stop <= start) errors.push('Neúplné, překrývající se nebo noční úseky: použijte původní Scheduler.');
        cursor = stop;
        if ((slot.conditions||[]).length || slot.track_conditions) errors.push('Podmíněné pravidlo: použijte původní Scheduler.');
        if (Object.keys(slot).some(k=>!['start','stop','actions','conditions','condition_type','track_conditions'].includes(k))) errors.push('Neznámé vlastnosti úseku.');
        const a = slot.actions || [];
        if (a.length !== 1 || a[0].entity_id !== helper || !['input_boolean.turn_on','input_boolean.turn_off'].includes(a[0].service) || Object.keys(a[0].service_data||{}).length || Object.keys(a[0]).some(k=>!['service','entity_id','service_data'].includes(k))) errors.push('Více akcí nebo jiný cíl: použijte původní Scheduler.');
        if (a.length===1 && a[0].service==='input_boolean.turn_on' && a[0].entity_id===helper) intervals.push({start,end:stop,index});
      } catch(e) { errors.push(e.message); }
    }
    if (cursor !== 1440) errors.push('Pravidlo nepokrývá celý den.');
    return {errors:[...new Set(errors)],intervals};
  }
  function validateIntervals(intervals) {
    const sorted = intervals.map(x=>({start:Number(x.start),end:Number(x.end)})).sort((a,b)=>a.start-b.start);
    if (!sorted.length) throw Error('Alespoň jeden interval musí zůstat. Pravidlo lze vypnout.');
    sorted.forEach((v,i)=>{ if(!Number.isInteger(v.start)||!Number.isInteger(v.end)||v.start<0||v.end>1440||v.end<=v.start||i && v.start<sorted[i-1].end) throw Error('Intervaly se nesmějí překrývat. Pro noc vytvořte úsek do 24:00 a druhý od 00:00 v následujícím dni.'); });
    return sorted;
  }
  function edited(rule, helper, intervals, weekdays) {
    if (inspect(rule,helper).errors.length) throw Error('Úplný podporovaný tvar pravidla není ověřen.');
    const windows = validateIntervals(intervals), slots = [];
    let cursor=0;
    const add=(start,end,on)=>{if(start<end)slots.push({start:clock(start)+':00',stop:(end===1440?'00:00':clock(end))+':00',actions:[{service:'input_boolean.turn_'+(on?'on':'off'),entity_id:helper}]});};
    for (const v of windows) { add(cursor,v.start,false);add(v.start,v.end,true);cursor=v.end; }
    add(cursor,1440,false);
    if(!weekdays.length || weekdays.some(x=>!DAYS.concat(['daily','workday','weekend']).includes(x))) throw Error('Vyberte dny pravidla.');
    return {...clone(rule),timeslots:slots,weekdays:clone(weekdays)};
  }
  function week(rules,helper,now,workday) {
    const base = new Date(now.iso+'T12:00:00Z');base.setUTCDate(base.getUTCDate()-now.day);
    return DAYS.map((d,day)=>{
      const date=new Date(base);date.setUTCDate(base.getUTCDate()+day);const iso=date.toISOString().slice(0,10);
      const intervals=[],unknown=[];
      rules.forEach(rule=>{ if(rule.enabled===false)return;const info=inspect(rule,helper); if(info.errors.length){unknown.push(rule.schedule_id);return;} if(!dayMatches(rule,day,iso,now.iso,workday))return;info.intervals.forEach(i=>intervals.push({...i,ruleId:rule.schedule_id})); });
      return {day,iso,intervals,unknown};
    });
  }
  function merge(intervals) {
    const out=[];for(const v of intervals.slice().sort((a,b)=>a.start-b.start)){const last=out.at(-1);if(last&&v.start<=last.end)last.end=Math.max(last.end,v.end);else out.push({start:v.start,end:v.end});}return out;
  }
  function segments(intervals){const out=[];for(const v of intervals.slice().sort((a,b)=>a.start-b.start)){const last=out.at(-1);if(last&&v.start<=last.end){last.end=Math.max(last.end,v.end);last.sources.push(v);}else out.push({...v,sources:[v]});}return out;}
  function nextTransition(rules,helper,date=new Date(),tz='Europe/Prague',enabled=true,workday) {
    const enabledRules=rules.filter(r=>r.enabled!==false);
    if(!enabled || enabledRules.some(r=>inspect(r,helper).errors.length))return null;
    const today=zoned(date,tz), parsed=enabledRules.map(r=>({r,windows:inspect(r,helper).intervals}));
    function active(timestamp){const n=zoned(new Date(timestamp),tz);return parsed.some(({r,windows})=>dayMatches(r,n.day,n.iso,today.iso,workday)&&windows.some(v=>n.minute>=v.start&&n.minute<v.end));}
    const candidates=new Set(),base=new Date(today.iso+'T12:00:00Z');
    for(let d=0;d<=8;d++){
      const current=new Date(base);current.setUTCDate(base.getUTCDate()+d);const iso=current.toISOString().slice(0,10);
      const minutes=new Set([0,...parsed.flatMap(({windows})=>windows.flatMap(i=>[i.start,i.end%1440]))]);
      for(const minute of minutes){const desired=Date.parse(iso+'T'+clock(minute)+':00Z');let epoch=desired;
        for(let i=0;i<3;i++){const n=zoned(new Date(epoch),tz);const actual=Date.parse(n.iso+'T'+clock(n.minute)+':00Z');epoch+=desired-actual;}
        for(const candidate of [epoch-3600000,epoch,epoch+3600000]){const n=zoned(new Date(candidate),tz);if(n.iso===iso&&n.minute===minute&&candidate>date.getTime())candidates.add(candidate);}
      }
    }
    // Comfort may change at a timezone clock jump, even when no endpoint exists
    // at that instant (a skipped spring start or an autumn re-entry).
    const offset=ts=>{const n=zoned(new Date(ts),tz);return Date.parse(n.iso+'T'+clock(n.minute)+':00Z')-Math.floor(ts/60000)*60000;};
    const begin=Math.floor(date.getTime()/60000)*60000,step=6*3600000;
    let previous=begin,previousOffset=offset(begin);
    for(let ts=begin+step;ts<=begin+8*86400000;ts+=step){const nextOffset=offset(ts);if(nextOffset!==previousOffset){let lo=previous,hi=ts;while(hi-lo>60000){const mid=Math.floor((lo+hi)/120000)*60000;if(offset(mid)===previousOffset)lo=mid;else hi=mid;}if(hi>date.getTime())candidates.add(hi);}previous=ts;previousOffset=nextOffset;}
    for(const ts of [...candidates].sort((a,b)=>a-b))if(active(ts)!==active(ts-60000))return {minutes:Math.ceil((ts-date.getTime())/60000),comfort:active(ts),timestamp:ts};
    return null;
  }
  root.HeatingSchedule = {DAYS,LABELS,clone,canonical,normalizeSlots,persistentRule,editPayload,minute,clock,zoned,dayMatches,inspect,validateIntervals,edited,week,merge,segments,nextTransition};
  if(typeof module!=='undefined') module.exports=root.HeatingSchedule;
})(globalThis);
