const fs=require('node:fs');
const path=require('node:path');
const root=__dirname;
fs.writeFileSync(path.join(root,'heating-weekly-schedule.js'),['schedule-core.js','weekly-schedule-card.js'].map(x=>fs.readFileSync(path.join(root,x),'utf8').replace(/\r\n/g,'\n')).join('\n'));
console.log('Built heating-weekly-schedule.js (no dependencies)');
