const teamCode=code=>code==='LA'?'LAR':code;
const options={timeZone:'America/New_York',month:'short',day:'numeric'};
const date=new Intl.DateTimeFormat('en-US',options);
const gameDate=new Intl.DateTimeFormat('en-US',{...options,weekday:'short'});
const time=new Intl.DateTimeFormat('en-US',{timeZone:options.timeZone,hour:'numeric',minute:'2-digit'});
const finite=Number.isFinite;

export function marketDate(value,weekday=false){
  const at=Date.parse(value);
  return finite(at)?(weekday?gameDate:date).format(at).replace(',',''):null;
}

export function marketLinesFor(doc,homeCode,awayCode,now=Date.now()){
  const updated=Date.parse(doc?.updatedAt);
  if(!homeCode||!awayCode||doc?.schema!=='coach-line-moves-v1'||!finite(updated)||updated>now||now-updated>18*3600000||!Array.isArray(doc.moves))return null;
  const rows=doc.moves.filter(row=>row&&teamCode(row.home)===teamCode(homeCode)&&teamCode(row.away)===teamCode(awayCode)&&Date.parse(row.kickoff)>now);
  return rows.length?rows:null;
}

const signed=n=>n>0?'+'+n:String(n);

export function marketLinesNote(rows,names={}){
  const parts=[];
  let latest=-Infinity;
  for(const market of ['spreads','totals']){
    const row=rows?.filter(r=>r.market===market&&r.book==='median'&&finite(r.closeLine))
      .sort((a,b)=>(Date.parse(b.closeAt)||0)-(Date.parse(a.closeAt)||0))[0];
    if(!row)continue;
    const at=Date.parse(row.closeAt);
    if(finite(at))latest=Math.max(latest,at);
    const openDate=marketDate(row.openAt);
    const away=names.away||row.awayName||row.away;
    const home=names.home||row.homeName||row.home;
    const spread=market==='spreads';
    const handicap=n=>signed(row.closeLine>0?-n:n);
    let part=spread
      ? (row.closeLine>0?`${away} ${handicap(row.closeLine)} at ${home}`:`${away} at ${home} ${handicap(row.closeLine)}`)
      : `total ${row.closeLine}`;
    if(finite(row.openLine)){
      part+=row.openLine===row.closeLine?', unchanged':`, moved from ${spread?handicap(row.openLine):row.openLine}`;
      if(openDate)part+=` since ${openDate}`;
    }
    if(finite(row.pinnacleLine)&&row.pinnacleLine!==row.closeLine)part+=`, Pinnacle ${spread?handicap(row.pinnacleLine):row.pinnacleLine}`;
    parts.push(part);
  }
  if(!parts.length)return null;
  const asOf=finite(latest)?`, as of ${date.format(latest)}, ${time.format(latest)} ET`:'';
  return `Saved market lines (median across books${asOf}): ${parts.join('; ')}. These are saved prices, not guaranteed current offers. This is a comparison, not a pick.`;
}
