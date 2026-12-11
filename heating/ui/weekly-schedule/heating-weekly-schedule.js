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

/* Loaded after schedule-core.js; bundled for Home Assistant by build.cjs. */
(() => {
  'use strict';
  const M=globalThis.HeatingSchedule;
  const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  class HeatingWeeklySchedule extends HTMLElement {
    constructor(){super();this.attachShadow({mode:'open'});this.rules=[];this.message='';this.loading=false;}
    setConfig(config){if(!/^[a-z0-9_]+$/.test(config.zone||''))throw Error('Chybí platná zóna.');this.config={read_only:true,...config};this.helper='input_boolean.'+config.zone+'_schedule_active';this.render();}
    set hass(hass){this._hass=hass;const z=this.config?.zone;const ids=['input_boolean.schedule_enable_'+z,'input_boolean.'+z+'_manual_override','input_number.'+z+'_last_comfort','input_number.eco_temp_default','input_select.topny_rezim','climate.'+z,'binary_sensor.workday_sensor'];const signature=JSON.stringify(ids.map(id=>[hass.states[id]?.state,hass.states[id]?.attributes?.temperature]))+this.now().minute;if(!this.loaded&&!this.loading)this.refresh();else if(signature!==this.signature&&!this.editor&&!this.dragging)this.render();this.signature=signature;}
    connectedCallback(){this.timer=setInterval(()=>{if(!this.editor&&!this.dragging)this.refresh();},30000);}
    disconnectedCallback(){clearInterval(this.timer);}
    getCardSize(){return 11;}
    getGridOptions(){return {columns:12,rows:'auto',min_columns:6};}
    now(){return M.zoned(this.demoNow?new Date(this.demoNow):new Date(),this._hass?.config?.time_zone||'Europe/Prague');}
    related(raw){return (raw.timeslots||[]).some(s=>(s.actions||[]).some(a=>a.entity_id===this.helper));}
    async refresh(){if(!this._hass||this.loading)return;this.loading=true;try{const all=await this._hass.callWS({type:'scheduler'});if(!Array.isArray(all))throw Error('Neplatná úplná odpověď Scheduleru.');this.rules=all.filter(r=>this.related(r));this.loaded=true;this.message='';}catch(e){this.loaded=false;this.rules=[];this.message='Pravidla nelze načíst: '+e.message;}finally{this.loading=false;if(!this.editor&&!this.dragging)this.render();}}
    get writable(){return this.loaded&&!this.config.read_only&&!this.saving&&['on','off'].includes(this.state('input_boolean.schedule_enable_'+this.config.zone));}
    state(id){return this._hass?.states?.[id]?.state;}
    get enabled(){return this.state('input_boolean.schedule_enable_'+this.config.zone)==='on';}
    get rows(){return M.week(this.rules,this.helper,this.now(),this._hass?.states?.['binary_sensor.workday_sensor']);}
    open(id){const rule=this.rules.find(x=>x.schedule_id===id);if(!rule)return;const info=M.inspect(rule,this.helper);if(info.errors.length){this.message=info.errors.join(' ');this.render();return;}this.editor={id,baseline:M.clone(rule),intervals:info.intervals.map(x=>({start:x.start,end:x.end})),weekdays:[...(rule.weekdays||[])]};this.message='';this.render();this.shadowRoot.querySelector('dialog').showModal();this.shadowRoot.querySelector('input')?.focus();}
    draftFromForm(){const dialog=this.shadowRoot.querySelector('dialog');const intervals=[...dialog.querySelectorAll('.edit-interval')].map(row=>({start:M.minute(row.querySelector('[name=start]').value),end:M.minute(row.querySelector('[name=end]').value,true)}));const weekdays=[...dialog.querySelectorAll('[name=day]:checked')].map(x=>x.value);return {intervals,weekdays};}
    closeEditor(){this.editor=null;this.render();}
    async save(){if(!this.writable||!this.editor)return;const editor=this.editor;try{
      const {intervals,weekdays}=this.draftFromForm();Object.assign(editor,{intervals,weekdays});const next=M.edited(editor.baseline,this.helper,intervals,weekdays);
      this.saving=true;this.shadowRoot.querySelector('[data-save]').disabled=true;
      const fresh=await this._hass.callWS({type:'scheduler/item',schedule_id:editor.id});
      if(M.canonical(M.persistentRule(fresh))!==M.canonical(M.persistentRule(editor.baseline)))throw Error('Pravidlo se mezitím změnilo. Zavřete editor a načtěte je znovu.');
      if(!fresh.entity_id?.startsWith('switch.'))throw Error('Chybí ověřená entita pravidla.');
      await this._hass.callService('scheduler','edit',M.editPayload(fresh,next));
      const readback=await this._hass.callWS({type:'scheduler/item',schedule_id:editor.id});
      if(!readback||M.canonical(M.normalizeSlots(readback.timeslots))!==M.canonical(M.normalizeSlots(next.timeslots))||M.canonical(readback.weekdays)!==M.canonical(next.weekdays))throw Error('Uložení nebylo potvrzeno zpětným načtením. Neopakujte automaticky.');
      for(const key of ['enabled','start_date','end_date','repeat_type','name','tags'])if(M.canonical(readback[key])!==M.canonical(editor.baseline[key]))throw Error('Souběžná změna metadat; zkontrolujte původní Scheduler.');
      this.editor=null;await this.refresh();this.message=this.config.demo?'Uloženo v prototypu.':'Uloženo a znovu načteno ze Scheduleru.';
    }catch(e){this.message=e.message;}finally{this.saving=false;this.render();if(this.editor)this.shadowRoot.querySelector('dialog').showModal();}}
    async toggleRule(id){if(!this.writable)return;const r=this.rules.find(x=>x.schedule_id===id);if(!r||!r.entity_id)return;try{await this._hass.callService('switch',r.enabled===false?'turn_on':'turn_off',{entity_id:r.entity_id});await this.refresh();}catch(e){this.message=e.message;this.render();}}
    async toggleZone(){if(!this.writable)return;try{await this._hass.callService('input_boolean',this.enabled?'turn_off':'turn_on',{entity_id:'input_boolean.schedule_enable_'+this.config.zone});this.render();}catch(e){this.message=e.message;this.render();}}
    async addRule(){if(!this.writable)return;try{await this._hass.callService('scheduler','add',{weekdays:[M.DAYS[this.now().day]],repeat_type:'repeat',timeslots:[{start:'00:00:00',stop:'06:00:00',actions:[{service:'input_boolean.turn_off',entity_id:this.helper}]},{start:'06:00:00',stop:'08:00:00',actions:[{service:'input_boolean.turn_on',entity_id:this.helper}]},{start:'08:00:00',stop:'00:00:00',actions:[{service:'input_boolean.turn_off',entity_id:this.helper}]}]});await this.refresh();this.message='Nové pravidlo 06:00–08:00 bylo vytvořeno. Lze je upravit.';this.render();}catch(e){this.message=e.message;this.render();}}
    startDrag(event,ruleId,index,edge){const dragTarget=event.target;if(!this.writable||event.button!==0)return;const r=this.rules.find(x=>x.schedule_id===ruleId);if(M.inspect(r,this.helper).errors.length)return;event.preventDefault();event.stopPropagation();const track=dragTarget.closest('.track');const rect=track.getBoundingClientRect();const info=M.inspect(r,this.helper);this.dragging={r:M.clone(r),intervals:info.intervals.map(x=>({start:x.start,end:x.end})),index,edge,rect,moved:false};dragTarget.setPointerCapture(event.pointerId);
      const move=e=>{if(!this.dragging)return;const d=this.dragging;const n=Math.round(Math.max(0,Math.min(1440,(e.clientX-rect.left)/rect.width*1440))/15)*15;const v=d.intervals[index];v[edge]=Math.max(edge==='start'?0:v.start+15,Math.min(edge==='end'?1440:v.end-15,n));d.moved=true;dragTarget.setAttribute('aria-valuenow',v[edge]);const b=dragTarget.closest('.interval');b.style.left=(v.start/14.4)+'%';b.style.width=((v.end-v.start)/14.4)+'%';};
      const finish=e=>{dragTarget.removeEventListener('pointermove',move);dragTarget.removeEventListener('pointerup',finish);dragTarget.removeEventListener('pointercancel',cancel);const d=this.dragging;this.dragging=null;if(e.type==='pointercancel'){this.render();return;}this.editor={id:ruleId,baseline:d.r,intervals:d.intervals,weekdays:[...d.r.weekdays]};this.render();this.shadowRoot.querySelector('dialog').showModal();};
      const cancel=e=>finish(e);dragTarget.addEventListener('pointermove',move);dragTarget.addEventListener('pointerup',finish);dragTarget.addEventListener('pointercancel',cancel);
    }
    render(){if(!this.config)return;const now=this.now(),rows=this.rows,today=rows[now.day],temp=this.state('input_number.'+this.config.zone+'_last_comfort')||'—',eco=this.state('input_number.eco_temp_default')||'—';const intervals=M.merge(today.intervals),next=M.nextTransition(this.rules,this.helper,this.demoNow?new Date(this.demoNow):new Date(),this._hass?.config?.time_zone||'Europe/Prague',this.enabled,this._hass?.states?.['binary_sensor.workday_sensor']),manual=this.state('input_boolean.'+this.config.zone+'_manual_override')==='on';
      const summary=!this.loaded?'Pravidla nejsou načtena':intervals.map(i=>M.clock(i.start)+'–'+M.clock(i.end)).join(' · ')||'Bez komfortního okna';
      this.shadowRoot.innerHTML=`<style>${STYLE}</style><article>
      <header><span class="symbol">▦</span><div><h1>${esc(this.config.name||this.config.zone)}</h1><p>${esc(this.config.floor||'Týdenní rozvrh')}</p></div><time>${M.clock(now.minute)}</time></header>
      ${this.config.demo?'<div class="notice">INTERAKTIVNÍ PROTOTYP · změny zůstávají v tomto prohlížeči<br>Ukázková data; nejde o skutečná pravidla vašeho topení.</div>':''}
      ${this.config.read_only?'<div class="notice">Pouze pro čtení · editace není povolena</div>':''}
      <section><div class="section-title"><span>▣</span><div><h2>Dnes <small>${M.LABELS[now.day]} ${now.iso.slice(8)}. ${now.iso.slice(5,7)}.</small></h2><p>Časová okna komfortu</p></div></div><div class="today-summary ${this.enabled?'':'muted'}">${esc(summary)}</div><p>${!this.enabled?'Rozvrh zóny je vypnutý. Okna jsou zachována; řízení používá své stávající priority.':today.unknown.length?'Některá pravidla nelze bezpečně vyhodnotit.':next?`${next.comfort?'Komfort':'Útlum'} za ${Math.floor(next.minutes/60)} h ${next.minutes%60} min`:'Žádná další změna v zobrazeném rozvrhu.'}</p><div class="mode">${manual?'● Ruční režim aktivní · rozvrh neurčuje aktuální cíl':'○ Režim '+esc(this.state('input_select.topny_rezim')||'—')} · skutečný cíl ${esc(this._hass?.states?.['climate.'+this.config.zone]?.attributes?.temperature??'—')} °C</div></section>
      <section class="switch-row"><strong>Používat rozvrh této zóny</strong><button class="toggle" data-zone role="switch" aria-checked="${this.enabled}" aria-label="Používat rozvrh této zóny" ${!this.writable?'disabled':''}>${this.enabled?'Zapnuto':'Vypnuto'}</button></section>
      <section><div class="section-title"><span>▱</span><div><h2>Týdenní rozvrh</h2><p>${this.enabled?'Komfortní okna ve všech pravidlech':'Uložená okna · rozvrh vypnutý'}</p></div></div><div class="axis"><span>00</span><span>06</span><span>12</span><span>18</span><span>24</span></div>
      <div class="week ${this.enabled?'':'muted'}">${rows.map(row=>`<div class="day ${row.day===now.day?'current':''}" data-day="${row.day}"><b>${M.LABELS[row.day]}</b><div class="track" style="height:${38}px">${[0,25,50,75,100].map(x=>`<i class="gridline" style="left:${x}%"></i>`).join('')}${M.segments(row.intervals).map((i,n)=>{const r=this.rules.find(r=>r.schedule_id===i.ruleId),index=M.inspect(r,this.helper).intervals.findIndex(v=>v.index===i.index);return `<div class="interval" style="left:${i.start/14.4}%;width:${(i.end-i.start)/14.4}%;top:6px"><button class="bar" data-combined="${i.sources.length}" data-open="${esc(i.ruleId)}" aria-label="${M.LABELS[row.day]} ${M.clock(i.start)} až ${M.clock(i.end)}">${M.clock(i.start)}–${M.clock(i.end)}</button>${['start','end'].map(edge=>`<button tabindex="-1" aria-hidden="true" class="handle ${edge}" data-rule="${esc(i.ruleId)}" data-index="${index}" data-edge="${edge}" aria-label="${edge==='start'?'Začátek':'Konec'} ${M.LABELS[row.day]} ${M.clock(i[edge])}" aria-valuenow="${i[edge]}" title="Táhněte po 15 minutách; klepnutím zadejte přesný čas">⋮</button>`).join('')}</div>`;}).join('')}${row.day===now.day?`<i class="now" style="left:${now.minute/14.4}%"><span></span></i>`:''}</div></div>`).join('')}</div><div class="legend"><span>● Komfort ${esc(temp)} °C</span><span>● Útlum ${esc(eco)} °C</span></div><p class="hint">Klepněte na úsek nebo táhněte jeho hranici. Změnu potvrďte v editoru. Časy sdíleného pravidla platí pro všechny jeho dny.</p></section>
      <section><div class="section-title"><span>◷</span><div><h2>Pravidla rozvrhu</h2><p>${this.rules.length} pravidel včetně vypnutých</p></div></div>${this.rules.map(r=>{const info=M.inspect(r,this.helper);return `<div class="rule"><button data-open="${esc(r.schedule_id)}" ${info.errors.length?'disabled':''}><strong>${esc(info.intervals.map(i=>M.clock(i.start)+'–'+M.clock(i.end)).join(' · ')||r.name||r.schedule_id)}</strong><small>${esc((r.weekdays||[]).map(d=>({daily:'Každý den',workday:'Pracovní dny',weekend:'Víkend'}[d]||M.LABELS[M.DAYS.indexOf(d)]||d)).join(', '))}${r.enabled===false?' · pozastaveno':''}${r.start_date?' · od '+esc(r.start_date):''}${r.end_date?' · do '+esc(r.end_date):''}</small></button><button class="toggle" data-toggle="${esc(r.schedule_id)}" role="switch" aria-checked="${r.enabled!==false}" aria-label="Pravidlo ${esc(r.schedule_id)}" ${!this.writable?'disabled':''}>${r.enabled===false?'Vyp.':'Zap.'}</button></div>${info.errors.length?'<p class="warning">'+esc(info.errors.join(' '))+'</p>':''}`;}).join('')}${!this.rules.length?'<p>Žádné načtené pravidlo pro tuto místnost.</p>':''}<button class="add" data-add ${!this.writable?'disabled':''}>＋ Přidat pravidlo 06:00–08:00 pro dnešní den</button></section>
      <div class="message" role="status">${esc(this.message)}</div><button class="refresh" data-refresh>↻ Načíst pravidla znovu</button>
      ${this.editor?this.editorHTML():''}</article>`;
      this.shadowRoot.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>{if(this.editor)return;if(Number(b.dataset.combined)>1){this.message='Tento souvislý úsek spojuje více intervalů. Původní pravidlo vyberte v přehledu pravidel níže.';this.render();return;}this.open(b.dataset.open);});
      this.shadowRoot.querySelectorAll('.bar').forEach(b=>b.onpointerdown=e=>{if(Number(b.dataset.combined)>1)return;const rect=b.getBoundingClientRect();const start=e.clientX-rect.left,end=rect.right-e.clientX;if(Math.min(start,end)>16)return;const h=b.parentElement.querySelector('.handle');this.startDrag(e,b.dataset.open,Number(h.dataset.index),start<=end?'start':'end');});
      this.shadowRoot.querySelectorAll('[data-toggle]').forEach(b=>b.onclick=()=>this.toggleRule(b.dataset.toggle));
      this.shadowRoot.querySelector('[data-zone]').onclick=()=>this.toggleZone();this.shadowRoot.querySelector('[data-refresh]').onclick=()=>this.refresh();this.shadowRoot.querySelector('[data-add]').onclick=()=>this.addRule();
      this.shadowRoot.querySelectorAll('.handle').forEach(b=>{b.onpointerdown=e=>this.startDrag(e,b.dataset.rule,Number(b.dataset.index),b.dataset.edge);b.onclick=()=>{if(!this.dragging&&!this.editor)this.open(b.dataset.rule);};});
      if(this.editor){this.shadowRoot.querySelector('[data-cancel]').onclick=()=>this.closeEditor();this.shadowRoot.querySelector('dialog').oncancel=e=>{e.preventDefault();if(!this.saving)this.closeEditor();};this.shadowRoot.querySelector('[data-save]').onclick=()=>this.save();this.shadowRoot.querySelector('[data-add-interval]').onclick=()=>{try{Object.assign(this.editor,this.draftFromForm());this.editor.intervals.push({start:1080,end:1200});this.render();this.shadowRoot.querySelector('dialog').showModal();}catch(e){this.shadowRoot.querySelector('[data-edit-error]').textContent=e.message;}};this.shadowRoot.querySelectorAll('[data-remove]').forEach(b=>b.onclick=()=>{try{Object.assign(this.editor,this.draftFromForm());this.editor.intervals.splice(Number(b.dataset.remove),1);this.render();this.shadowRoot.querySelector('dialog').showModal();}catch(e){this.shadowRoot.querySelector('[data-edit-error]').textContent=e.message;}});}
    }
    editorHTML(){const e=this.editor;return `<dialog aria-labelledby="editor-title"><h2 id="editor-title">Upravit pravidlo</h2><p>Všechny vybrané dny sdílejí tyto intervaly. Pro noc použijte dvě pravidla na sousední dny.</p><fieldset><legend>Dny pravidla</legend>${M.DAYS.concat(['daily','workday','weekend']).map((d,i)=>`<label class="day-choice"><input type="checkbox" name="day" value="${d}" ${e.weekdays.includes(d)?'checked':''}>${esc(M.LABELS[i]||{daily:'Denně',workday:'Pracovní',weekend:'Víkend'}[d])}</label>`).join('')}</fieldset>${e.intervals.map((i,n)=>`<div class="edit-interval"><label>Od<input name="start" aria-label="Od ${n+1}" inputmode="numeric" value="${M.clock(i.start)}" maxlength="5"></label><label>Do<input name="end" aria-label="Do ${n+1}" inputmode="numeric" value="${M.clock(i.end)}" maxlength="5"></label><button data-remove="${n}" aria-label="Odebrat interval ${n+1}" ${!this.writable?'disabled':''}>×</button></div>`).join('')}<button data-add-interval ${!this.writable?'disabled':''}>＋ Další interval</button><p class="warning" data-edit-error>${esc(this.message)}</p><footer><button data-cancel ${this.saving?'disabled':''}>Zrušit</button><button data-save class="primary" ${!this.writable?'disabled':''}>${this.saving?'Ukládání…':'Uložit intervaly'}</button></footer></dialog>`;}
  }
  const STYLE=`:host{display:block;color:#e8fafa;font-family:Inter,Segoe UI,sans-serif;font-size:15px;color-scheme:dark}*{box-sizing:border-box}article{padding:14px;background:radial-gradient(ellipse at top,#073139,#00171c 70%);border-radius:24px;min-width:0}header,section{border:1px solid #28525b;background:linear-gradient(130deg,#10333c99,#03222899);border-radius:19px;padding:20px;margin-bottom:12px}header{display:flex;align-items:center;gap:18px;background:linear-gradient(110deg,#064751,#031f26)}header .symbol{font-size:38px;color:#36eff1;background:#00626b;border-radius:20px;padding:8px 14px}h1{font-size:27px;margin:0;font-weight:750}h2{font-size:21px;margin:0 0 3px}p{color:#b4d2d8;margin:5px 0;line-height:1.45}time{margin-left:auto;color:#63e5e6;font-variant-numeric:tabular-nums}small{font-size:12px;color:#a6c8cf}button{font:inherit;border:1px solid #2e737e;background:#07353e;color:#b9f4f4;border-radius:12px;min-height:44px;padding:8px 12px;cursor:pointer}button:focus-visible,input:focus-visible{outline:3px solid #ffe588;outline-offset:3px}button:disabled{opacity:.5;cursor:default}.section-title{display:flex;gap:15px;align-items:center;margin-bottom:16px}.section-title>span{font-size:32px;color:#6be6e7}.today-summary{font-size:clamp(20px,4vw,32px);font-weight:750;color:#efffff;background:linear-gradient(100deg,#00535d44,#02333a);border:1px solid #20c9cc;border-radius:16px;padding:14px 18px;font-variant-numeric:tabular-nums}.mode{font-size:12px;margin-top:12px;color:#b2b9ee}.switch-row{display:flex;gap:12px;align-items:center;justify-content:space-between}.toggle{border-radius:24px;flex-shrink:0;font-size:12px;min-width:64px}.toggle[aria-checked=true]{border-color:#13d9e3;background:#08717b;color:#efffff}.axis{display:flex;justify-content:space-between;margin:0 0 4px 42px;font-size:12px;color:#b7d6de}.day{display:grid;grid-template-columns:34px minmax(0,1fr);gap:8px;align-items:center;padding:3px 0;border-radius:10px}.day>b{font-size:13px;font-weight:650;text-align:center;color:#c5dfe5}.current{background:#08737b30;outline:1px solid #2bb7ba66}.current>b{color:#33f5ef}.track{position:relative;background:linear-gradient(180deg,transparent 11px,#234d5a77 11px,#234d5a77 28px,transparent 28px);min-width:0}.gridline{position:absolute;height:100%;border-left:1px dashed #8fafb044;pointer-events:none}.interval{position:absolute;height:23px;border-radius:20px;background:linear-gradient(#2effef,#00afc4);box-shadow:0 0 16px #00d9df22;min-width:2px}.bar{touch-action:none;position:absolute;inset:0;min-height:23px;height:23px;min-width:0;width:100%;padding:0 5px;background:none;border:none;color:#00363d;font-size:10px;overflow:hidden;white-space:nowrap;font-weight:700}.handle{pointer-events:none;position:absolute;top:-8px;width:28px;height:39px;min-height:39px;background:transparent;border:none;padding:0;color:#004e59;touch-action:none;font-size:20px;z-index:2}.handle.start{left:-12px}.handle.end{right:-12px}.now{position:absolute;top:0;bottom:0;width:2px;background:#ffe588;pointer-events:none;z-index:3}.now span{display:block;background:#ffe588;width:6px;height:6px;border-radius:50%;margin-left:-2px}.legend{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:12px;margin:16px 0 0 42px}.legend span:first-child{color:#21e6e5}.legend span:last-child{color:#9cbcc9}.hint{font-size:11px;margin-top:14px}.rule{display:flex;gap:8px;align-items:center;background:#16505b33;border:1px solid #2b515a;border-radius:12px;margin:7px 0;padding:4px 8px}.rule>button:first-child{text-align:left;flex:1;background:none;border:none;padding:6px 0;min-width:0}.rule strong{font-size:14px;display:block}.rule small{display:block;margin-top:4px}.add{width:100%;margin-top:16px;color:#1ee9ed;border-color:#1ac6d5;background:#00515a33}.notice{font-size:11px;line-height:1.6;border-left:3px solid #d5bd79;padding:5px 12px;margin:14px 0;color:#e0d4ac}.message{color:#ffe09a;line-height:1.45;padding:4px 10px}.warning{font-size:12px;color:#f4cd8a}.refresh{display:block;margin:10px auto;font-size:12px}.muted{opacity:.42}dialog{border:1px solid #2cc4cc;border-radius:20px;background:#082a32;color:#e7f8fa;width:min(510px,calc(100vw - 24px));max-height:90dvh;padding:22px;overflow:auto}dialog::backdrop{background:#001319ca;backdrop-filter:blur(4px)}dialog p{font-size:13px}fieldset{border:1px solid #42616a;border-radius:12px;margin:15px 0;padding:10px}.day-choice{display:inline-flex;gap:5px;align-items:center;min-height:42px;padding-right:10px;font-size:13px}.day-choice input{width:18px;height:18px;accent-color:#00b9c9}.edit-interval{display:flex;gap:10px;align-items:end;margin:12px 0}.edit-interval label{min-width:0;flex:1;font-size:12px}.edit-interval input{display:block;width:100%;font:inherit;font-size:20px;background:#001d25;color:white;border:1px solid #54818c;border-radius:10px;padding:10px;margin-top:6px}.edit-interval button{margin-bottom:1px}footer{display:flex;justify-content:space-between;gap:10px;margin-top:18px}.primary{background:#12c5d0;color:#00242b;border-color:#12c5d0;font-weight:700}@media(max-width:400px){article{padding:8px}header,section{padding:14px;border-radius:16px}header{gap:12px}header .symbol{font-size:28px;padding:8px 10px}h1{font-size:23px}h2{font-size:18px}.legend{margin-left:0}time{font-size:12px}.today-summary{padding:12px}.rule strong{font-size:12px}.handle{width:24px}.bar{font-size:9px}}`;
  if(!customElements.get('heating-weekly-schedule'))customElements.define('heating-weekly-schedule',HeatingWeeklySchedule);
  window.customCards=window.customCards||[];window.customCards.push({type:'heating-weekly-schedule',name:'Topení · týdenní rozvrh',description:'Úplná pravidla Scheduleru, týdenní okna a bezpečná editace.'});
})();
