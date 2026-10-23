/* Pure daily-clock helpers, shared with node regression tests.
 * Chrome alarms do not wake a sleeping device; catch-up is bounded to 4 hours.
 * https://developer.chrome.com/docs/extensions/reference/api/alarms
 */
(function(root){
  'use strict';
  const valid = value => typeof value === 'string' && /^([01]\d|2[0-3]):[0-5]\d$/.test(value);
  function slots(settings){
    let values=settings.search_times;
    if(typeof values==='string'){try{values=JSON.parse(values);}catch{values=[];}}
    if(!Array.isArray(values))values=[`${String(settings.evening_hour??20).padStart(2,'0')}:${String(settings.evening_minute??30).padStart(2,'0')}`];
    return [...new Set(values.filter(valid))].sort().slice(0,8);
  }
  function atTime(slot,day){const date=new Date(day),[h,m]=slot.split(':').map(Number);date.setHours(h,m,0,0);return date;}
  function next(slot,now=new Date()){
    let d=atTime(slot,now);
    if(d<=now){d.setDate(d.getDate()+1);d=atTime(slot,d);}
    return d.getTime();
  }
  function latestDue(times,now=new Date(),horizon=4*3600000,after=0){
    const options=[];
    for(const daysAgo of [1,0]){
      const day=new Date(now);day.setDate(day.getDate()-daysAgo);
      for(const slot of times){const when=atTime(slot,day),age=now-when;
        if(age>=0&&age<=horizon&&when.getTime()>=after)options.push({local_slot:slot,occurrence:when.toISOString(),when:when.getTime()});
      }
    }
    // Only the latest missed slot. Older skipped times never pile up afterwards.
    return options.sort((a,b)=>b.when-a.when)[0]||null;
  }
  const exported={valid,slots,next,latestDue};root.CVSchedule=exported;
  if(typeof module!=='undefined')module.exports=exported;
})(globalThis);
