export const dayCodes=["V","H","K","Sze","Cs","P","Szo"];
export const isoDate=date=>{const local=new Date(date);local.setMinutes(local.getMinutes()-local.getTimezoneOffset());return local.toISOString().slice(0,10)};
// The athlete's own rest day. Without a valid one, the days outside the training days count; without either, none does.
export const isPlannedRestDay=(profile,date)=>{const day=dayCodes[date.getDay()],trainingDays=profile?.trainingDays;return dayCodes.includes(profile?.restDay)?profile.restDay===day:Array.isArray(trainingDays)&&trainingDays.length>0&&!trainingDays.includes(day)};
export const days=["H","K","Sze","Cs","P","Szo","V"];
// Whole days from the dashboard's last data day (data.today) to today, both local "YYYY-MM-DD"; null if either is unknown.
export const dataAgeDays=(dataDay,today)=>{const from=new Date(`${dataDay}T12:00:00`),to=new Date(`${today}T12:00:00`);return typeof dataDay==="string"&&typeof today==="string"&&Number.isFinite(from.getTime())&&Number.isFinite(to.getTime())?Math.round((to-from)/86400000):null};
export const isDataOlderThan=(dataDay,days,today)=>{const age=dataAgeDays(dataDay,today);return age!==null&&age>days};
export const shiftIsoDate=(value,days)=>{const date=new Date(`${value}T12:00:00`);date.setDate(date.getDate()+Number(days));return isoDate(date)};
// The last `days` calendar days up to and including `end` ("YYYY-MM-DD"). Days compare as text, so a date-only
// session counts on its own day in every time zone.
export const lastDays=(end,days)=>({from:shiftIsoDate(end,1-Number(days)),to:end});
export const isInDays=(value,range)=>{const day=typeof value==="string"?value.slice(0,10):"";return /^\d{4}-\d{2}-\d{2}$/.test(day)&&day>=range.from&&day<=range.to};
