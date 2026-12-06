import {regimeWeights} from './regime-weights.mjs';
import {compareResearch} from './research-comparison.mjs';
import {priceAvailability} from './price-availability.mjs';
import {BOOKS,bookIds} from './book-preference.mjs';
export {requestedBook,requestedBookIds} from './book-preference.mjs';
import {productionForecasts} from './production-forecast.mjs';
import {workloadForecasts} from './workload-forecast.mjs';
import {gameContext,projectionWarnings,decisionBrief} from './game-context.mjs';
import {visualEvidence} from './visual-evidence.mjs';
/* Deterministic pregame analysis. The score candidate failed the historical
 * market comparison, so available market probabilities anchor pricing. No AI
 * prose can promote these research estimates into a validated betting edge. */
export const GAME_VERSION='game-analysis-v1';
const GAME_MARKETS=new Set(['h2h','spreads','totals']);
const PROP_KEYS={player_pass_yds:['passing_yards','attempts','Pass yards'],player_rush_yds:['rushing_yards','carries','Rush yards'],player_reception_yds:['receiving_yards','targets','Receiving yards'],player_receptions:['receptions','targets','Receptions']};
const normalize=s=>String(s||'').toLowerCase().replace(/[^a-z0-9 ]/g,'').replace(/\s+/g,' ').trim();
const finite=n=>typeof n==='number'&&Number.isFinite(n);
const fresh=(time,now,age)=>Number.isFinite(Date.parse(time))&&Date.parse(time)<=now&&now-Date.parse(time)<=age;
const CONTEXT_WORDS=new Set(('a an the this that it same game matchup spread spreads total totals over under moneyline ml line lines odds price prices market markets bet bets selection selections '+
 'what why how which when who do does did is are was can could would will should may might about for at on in of to from by with without and or not if then instead '+
 'i me my we our you your please analyze analysis compare comparison show look like think tell explain interpret research evidence scenario scenarios option options '+
 'better best strongest worth win wins winner lose loses loss tie draw push risk risks against opposing case estimate estimates predict prediction projection probability probabilities chance forecast '+
 'quarterback quarterbacks role roles workload workloads efficiency pace rest weather injury injuries availability news status snapshot coverage return profit higher lower more less '+
 'fresh current recent old stale updated update next now today tomorrow week tonight sunday snf monday mnf tuesday wednesday thursday thurs tnf friday saturday nfl '+
 'argues could go wrong recorded history performance chart points scored allowed margin score reason reasoning refresh check again '+
 'whats whos hows lets dont doesnt isnt arent cant couldnt wouldnt shouldnt thats its still good bad risky solid safer safe take play be being looks feel feels think likely unlikely favor favors favourite favorite underdog confidence consistent consistency floor ceiling variance volatile volatility seems supported support difference changed changes affect affected wind rain temperature money moneyline overunder ou').split(/\s+/));
function contextualGameQuestion(question){
 let q=question.toLowerCase().replace(/\b\d{4}-\d{2}-\d{2}\b/g,'');
 for(const book of Object.values(BOOKS))q=q.replaceAll(book.toLowerCase(),'');
 const words=normalize(q.replace(/[+-]?\d+(?:\.\d+)?/g,'')).split(/\s+/).filter(Boolean);
 return words.length>0&&words.every(w=>CONTEXT_WORDS.has(w));
}
export function quoteId(q){return JSON.stringify([q.bookId,q.selection]);}

const TEAM_SHORT_NAMES={bengals:['cincy'],colts:['indy'],raiders:['vegas'],eagles:['philly'],buccaneers:['tampa','bucs'],patriots:['pats'],'49ers':['niners'],jaguars:['jags'],packers:['pack'],dolphins:['fins','phins'],commanders:['commies'],chargers:['bolts']};
const SHARED_CITIES=new Set(['new york','los angeles']);
const SURNAME_STOP_WORDS=new Set('american anytime back ball bank bankable bear bell black blow blowout blue book books brown cash catch catches close closing cold cook corner corners early edge end field final football full gold goodwin gray green hall half halves hard head hill hit hits hold home hot hunt kick kickoff king late leg legs light lock locks long loss love mark match means move moved movement open opener opening page parlay parlays pass passing pick picks play plays point price prince prop props quarterback quick rec receiver receivers receiving reception receptions reed rice rich right rush rushing running safety sharp sharps short shop side sides slot small snap snaps split splits stake start starter starters starting stay stone straight strong swift target targets touchdown touchdowns trade turn unit units value void walker ward watch week west white wide will winter wood woods yard yards yds young'.split(' '));
const EASTERN_KICKOFF=new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',hourCycle:'h23'});
const GAME_WEEKDAYS=[[/\b(?:sunday|snf)\b/i,0],[/\b(?:monday|mnf)\b/i,1],[/\b(?:thursday|thurs|tnf)\b/i,4],[/\bsaturday\b/i,6]];
const DAY_MS=86400000;
const teamText=s=>' '+String(s||'').replace(/['’]/g,'').replace(/[^a-z0-9]+/gi,' ').trim()+' ';
function easternKickoff(value){
  const p=Object.fromEntries(EASTERN_KICKOFF.formatToParts(value).map(x=>[x.type,x.value]));
  return {day:Date.UTC(Number(p.year),Number(p.month)-1,Number(p.day)),hour:Number(p.hour)};
}
const UPPERCASE_CODES=new Set(['WAS','MIN','TEN','CAR','SEA','DEN','IND','ARI','PIT']);
function mentionedClubs(index,question,namedPlayers){
  let text=teamText(question);
  for(const p of namedPlayers)text=text.replaceAll(new RegExp(teamText(p.name),'gi'),' ');
  const words=new Set(text.trim().split(/\s+/)),lower=text.toLowerCase();
  const clubs=new Map();
  for(const e of index.events){
    for(const side of ['home','away']){
      if(e[side])clubs.set(e[side],e[side+'Code']);
    }
  }
  for(const [code,name] of Object.entries(index.clubs||{}))clubs.set(name,code);
  const aliases=new Set(),matched=[];
  for(const [name,code] of clubs){
    const names=clubNames(name);
    for(const alias of names)aliases.add(alias);
    if(code)aliases.add(code.toLowerCase());
    const hasCode=code&&(code.length===2||UPPERCASE_CODES.has(code)?words.has(code.toUpperCase()):lower.includes(' '+code.toLowerCase()+' '));
    if(hasCode||names.some(alias=>lower.includes(' '+alias+' ')))matched.push({code,name});
  }
  const surnames=new Map();
  for(const p of index.players||[]){
    const last=normalize(p.name).split(' ').at(-1);
    surnames.set(last,surnames.has(last)?null:p.team);
  }
  for(const word of words){
    const last=word.toLowerCase(),code=surnames.get(last);
    if(code&&surnameWord(last,aliases))matched.push({code});
  }
  return matched;
}
function clubNames(name){
  const full=teamText(name).trim().toLowerCase(),parts=full.split(' '),nickname=parts.pop(),city=parts.join(' ');
  const names=[full,nickname,...(TEAM_SHORT_NAMES[nickname]||[])];
  if(city&&!SHARED_CITIES.has(city))names.push(city);
  return names;
}
const surnameWord=(last,aliases)=>last.length>=4&&!aliases.has(last)&&!CONTEXT_WORDS.has(last)&&!SURNAME_STOP_WORDS.has(last);
// The one recorded player in this game whose last name is a word of the question, by the surname-hint rules.
function surnameCandidate(index,event,question){
  const aliases=new Set([event.home,event.away,...Object.values(index.clubs||{})].filter(Boolean).flatMap(clubNames));
  for(const code of [event.homeCode,event.awayCode,...Object.keys(index.clubs||{})])if(code)aliases.add(code.toLowerCase());
  const words=new Set(teamText(question).trim().toLowerCase().split(/\s+/)),last=p=>normalize(p.name).split(' ').at(-1);
  const found=(index.players||[]).filter(p=>(p.events?.length?p.events.includes(event.id):[event.homeCode,event.awayCode].includes(p.team))&&words.has(last(p))&&surnameWord(last(p),aliases));
  return found.length===1?found[0].name:null;
}

export function mentionedPlayers(index,question){
  const q=' '+normalize(question)+' ';
  const players=index.players||[];
  const named=players.filter(p=>q.includes(' '+normalize(p.name)+' '));
  if(named.length)return named.filter(p=>!named.some(other=>other.name!==p.name&&normalize(other.name).includes(normalize(p.name))));
  const first=q.match(/\bis ([a-z]{4,}) (?:playing|starting|out|active|in)\b/)?.[1];
  const matches=first?players.filter(p=>normalize(p.name).split(' ')[0]===first):[];
  return matches.length===1?matches:[];
}

export function mentionedTeamCodes(index,question){
  return [...new Set(mentionedClubs(index,question,mentionedPlayers(index,question)).map(p=>p.code).filter(Boolean))];
}

export function resolveGame(index,question,context={},now=Date.now()){
  const {day:today}=easternKickoff(now),monday=today-((new Date(today).getUTCDay()+6)%7)*DAY_MS;
  const dateText=question.match(/\b(\d{4}-\d{2}-\d{2})\b/)?.[1];
  const exact=dateText?Date.parse(dateText+'T00:00:00Z'):/\btomorrow\b/i.test(question)?today+DAY_MS:null;
  const start=/\bnext week\b/i.test(question)?monday+7*DAY_MS:/\bthis week\b/i.test(question)?monday:null;
  const weekdays=GAME_WEEKDAYS.filter(([pattern])=>pattern.test(question)).map(([,weekday])=>weekday);
  const sundayNight=/\b(?:snf|sunday[\s-]+night)\b/i.test(question);
  const exactPlayers=mentionedPlayers(index,question);
  const matched=mentionedClubs(index,question,exactPlayers);
  const contextual=!matched.length&&!exactPlayers.length&&contextualGameQuestion(question);
  if(!matched.length&&!exactPlayers.length&&!contextual)return null;
  const options=[];
  for(const e of index.events){
    const time=Date.parse(e.startsAt);
    if(!(time>now)||contextual&&e.id!==context.eventId)continue;
    if(!exactPlayers.every(p=>p.events?.includes(e.id)))continue;
    if(!matched.every(({code,name})=>code&&[e.homeCode,e.awayCode].includes(code)||name&&[e.home,e.away].includes(name)))continue;
    const {day,hour}=easternKickoff(time),weekday=new Date(day).getUTCDay();
    if(exact!=null&&day!==exact||start!=null&&(day<start||day>=start+7*DAY_MS))continue;
    if(weekdays.length&&!weekdays.includes(weekday)||sundayNight&&(weekday!==0||hour<19))continue;
    options.push({event:e,time,day});
  }
  options.sort((a,b)=>a.time-b.time);
  const sameDay=/\b(?:today|tonight)\b/i.test(question)?options.find(o=>o.day===today):null;
  return (sameDay||options[0])?.event||null;
}

export function validQuotes(source,event,now){
  const {snapshot,index}=source;
  if(snapshot.odds?.testFixture||snapshot.props?.demo||!fresh(snapshot.props?.fetchedAt,now,18*3600000))return [];
  const identities=snapshot.odds?.coverage?.players||[];
  const latest=new Map();
  for(const q of snapshot.props?.quotes||[]){
    const s=q.selection;
    if(!s||s.eventId!==event.id||q.provider!=='the-odds-api'||BOOKS[q.bookId]!==q.book||q.demo||q.status!=='open'||!finite(q.decimal)||q.decimal<=1||q.decimal>1001||s.period!=='full_game'||!fresh(q.sourceAt,now,18*3600000)||!fresh(q.collectedAt,now,18*3600000)||Date.parse(q.sourceAt)>Date.parse(q.collectedAt)||Date.parse(q.collectedAt)>Date.parse(snapshot.props.fetchedAt))continue;
    if(GAME_MARKETS.has(s.market)){
      if(s.participant!==''||s.rules!=='game_market_unverified')continue;
      if(s.market==='h2h'){if(s.point!=null||![event.home,event.away,'Draw'].includes(s.outcome))continue;}
      else if(!finite(s.point)||Math.abs(s.point)>1000||s.point*2!==Math.round(s.point*2)||s.market==='spreads'&&![event.home,event.away].includes(s.outcome)||s.market==='totals'&&(!['Over','Under'].includes(s.outcome)||s.point<0))continue;
    }else{
      const identity=identities.find(p=>p.name===s.participant);
      if(!PROP_KEYS[s.market]||s.rules!=='player_prop_unverified'||!identity||!index.players.some(p=>p.id===identity.playerId&&p.name===s.participant&&p.events.includes(event.id))||!['Over','Under'].includes(s.outcome)||!finite(s.point)||s.point<0||s.point>1000||s.point*2!==Math.round(s.point*2))continue;
    }
    const key=quoteId(q),prior=latest.get(key);
    if(!prior||Date.parse(q.sourceAt)>Date.parse(prior.sourceAt)||q.sourceAt===prior.sourceAt&&Date.parse(q.collectedAt)>Date.parse(prior.collectedAt))latest.set(key,q);
  }
  return [...latest.values()];
}

export function outcome(selection,home,away,playerValue=null,threeWay=false){
  let difference;
  if(selection.market==='h2h'){
    if(selection.outcome==='Draw')return home===away?1:-1;
    difference=selection.outcome===selection.homeTeam?home-away:away-home;
    if(threeWay&&difference===0)return -1;
  }else if(selection.market==='spreads')difference=(selection.outcome===selection.homeTeam?home-away:away-home)+selection.point;
  else if(selection.market==='totals')difference=(home+away-selection.point)*(selection.outcome==='Over'?1:-1);
  else if(finite(playerValue))difference=(playerValue-selection.point)*(selection.outcome==='Over'?1:-1);
  else return null;
  return difference>1e-9?1:difference< -1e-9?-1:0;
}

function pairFor(q,quotes,event){
  const s=q.selection;
  const paired=quotes.filter(other=>other.bookId===q.bookId&&other.selection.market===s.market&&other.selection.participant===s.participant&&other.selection.outcome!==s.outcome&&other.sourceAt===q.sourceAt&&other.selection.rules===s.rules&&(s.market==='h2h'||s.market==='spreads'?s.market==='h2h'||other.selection.point===-s.point:other.selection.point===s.point));
  if(s.market==='h2h'){
    const group=[q,...paired];if(!group.some(x=>x.selection.outcome===event.home)||!group.some(x=>x.selection.outcome===event.away)||new Set(group.map(x=>x.selection.outcome)).size!==group.length)return null;
    return {chance:(1/q.decimal)/group.reduce((a,x)=>a+1/x.decimal,0),threeWay:group.some(x=>x.selection.outcome==='Draw')};
  }
  return paired.length===1?{chance:(1/q.decimal)/(1/q.decimal+1/paired[0].decimal),threeWay:false}:null;
}

function summarize(samples,selection,event,threeWay=false){
  let win=0,push=0,total=0;
  for(const [home,away,weight] of samples){const result=outcome({...selection,homeTeam:event.home},home,away,null,threeWay);if(result===1)win+=weight;else if(result===0)push+=weight;total+=weight;}
  return {win:win/total,push:push/total,loss:Math.max(0,(total-win-push)/total)};
}
const median=values=>{const a=[...values].sort((a,b)=>a-b);return a[Math.floor(a.length/2)];};
function scoreSamples(source,event,quotes){
  const model=source.index.scoreModel,forecast=event.forecast;
  if(!model||!forecast||!Array.isArray(model.residuals)||model.residuals.length<120||model.version!==forecast.modelVersion||!finite(forecast.homeMean)||!finite(forecast.awayMean))return null;
  const constraints=[];
  for(const market of ['spreads','totals','h2h']){
    const options=quotes.filter(q=>q.selection.market===market&&(market==='spreads'||market==='h2h'?q.selection.outcome===event.home:q.selection.outcome==='Over')).map(q=>({q,pair:pairFor(q,quotes,event)})).filter(x=>x.pair);
    if(!options.length)continue;
    const line=market==='h2h'?null:median(options.map(x=>x.q.selection.point));
    const same=options.filter(x=>market==='h2h'||x.q.selection.point===line);
    constraints.push({selection:same[0].q.selection,chance:median(same.map(x=>x.pair.chance)),threeWay:same[0].pair.threeWay});
  }
  const spread=constraints.find(c=>c.selection.market==='spreads'),total=constraints.find(c=>c.selection.market==='totals');
  let homeMean=forecast.homeMean,awayMean=forecast.awayMean;
  if(spread||total){const margin=spread?-spread.selection.point:homeMean-awayMean,sum=total?total.selection.point:homeMean+awayMean;homeMean=Math.max(0,(sum+margin)/2);awayMean=Math.max(0,(sum-margin)/2);}
  const errors=model.residuals.filter(e=>Array.isArray(e)&&e.length===2&&e.every(finite));
  if(errors.length<120)return null;
  const centers=[0,1].map(i=>constraints.length?errors.reduce((a,e)=>a+e[i],0)/errors.length:0);
  const researchWeights=model.version==='score-regime-kernel-v1'&&!constraints.length?regimeWeights(model.residualContexts||[],[homeMean,awayMean]):null;
  if(model.version==='score-regime-kernel-v1'&&(!researchWeights||researchWeights.length!==errors.length))return null;
  const sample=errors.map((e,i)=>[Math.max(0,Math.min(90,Math.round(homeMean+e[0]-centers[0]))),Math.max(0,Math.min(90,Math.round(awayMean+e[1]-centers[1]))),researchWeights?researchWeights[i]:1/errors.length]);
  // Fit market constraints jointly, preserving a single coherent distribution.
  // This is a market benchmark, not an independent claim of predictive edge.
  for(let step=0;step<24&&constraints.length;step++)for(const constraint of constraints){
    const p=summarize(sample,constraint.selection,event,constraint.threeWay),decided=1-p.push;
    if(p.win<1e-9||p.loss<1e-9||decided<1e-9)continue;
    const winScale=constraint.chance*decided/p.win,loseScale=(1-constraint.chance)*decided/p.loss;
    for(const row of sample){const result=outcome({...constraint.selection,homeTeam:event.home},row[0],row[1],null,constraint.threeWay);if(result===1)row[2]*=winScale;else if(result===-1)row[2]*=loseScale;}
  }
  const sum=sample.reduce((a,r)=>a+r[2],0);for(const row of sample)row[2]/=sum;
  return {sample,basis:constraints.length?'market_anchored':'experimental_score_candidate',independentScore:{home:forecast.homeMean,away:forecast.awayMean},anchorCount:constraints.length};
}

function cdf(x){if(x>8)return 1;if(x< -8)return 0;const z=Math.abs(x),t=1/(1+.2316419*z),tail=.3989422804014327*Math.exp(-z*z/2)*t*(.319381530+t*(-.356563782+t*(1.781477937+t*(-1.821255978+t*1.330274429))));return x>=0?1-tail:tail;}
export function playerProjection(player,market){
  const spec=PROP_KEYS[market];if(!spec)return null;
  const rows=player.games.slice(0,10).filter(g=>finite(g.stats?.[spec[0]])&&g.stats[spec[0]]>=0&&finite(g.stats?.[spec[1]])&&g.stats[spec[1]]>=0);
  if(rows.length<6)return null;
  const weights=rows.map((_,i)=>.5**(i/4)),sum=weights.reduce((a,b)=>a+b,0);
  const weighted=key=>rows.reduce((a,r,i)=>a+r.stats[key]*weights[i],0)/sum;
  const usage=weighted(spec[1]);if(usage<=0)return null;
  const rate=weighted(spec[0])/usage,recent=rows.slice(0,3).reduce((a,r)=>a+r.stats[spec[1]],0)/3;
  const volume=Math.min(usage*1.25,Math.max(usage*.75,.65*recent+.35*usage));
  const mean=volume*rate,observedMean=weighted(spec[0]);
  const variance=rows.reduce((a,r,i)=>a+weights[i]*(r.stats[spec[0]]-observedMean)**2,0)/sum;
  const sd=Math.sqrt(Math.max(1,mean*.15)**2+variance*(1+1/rows.length));
  return {playerId:player.id,name:player.name,market,metric:spec[0],label:spec[2],mean,sd,expectedWorkload:volume,workload:spec[1],efficiency:rate,records:rows.length,participation:'Conditional on the recorded role; current participation unconfirmed',opponentAdjustment:'Not modeled; forecast remains experimental',hasEdge:false};
}
function propChance(projection,selection){
  const below=k=>k<0?0:cdf((k+.5-projection.mean)/projection.sd);
  const line=selection.point,above=1-below(Math.floor(line)),under=below(Math.ceil(line)-1),push=Number.isInteger(line)?Math.max(0,1-above-under):0;
  const win=selection.outcome==='Over'?above:under;return {win,push,loss:Math.max(0,1-win-push)};
}
function percentile(samples,key,p){const rows=samples.map(r=>[key(r),r[2]]).sort((a,b)=>a[0]-b[0]);let total=0;for(const row of rows){total+=row[1];if(total>=p)return row[0];}return rows.at(-1)[0];}

export function analyzeGame(source,event,{now=Date.now(),telemetry=null,bookId=null,bookIds:requestedIds=undefined,anchorMarket=true,question='',includeProduction=true}={}){
  if(!event||Date.parse(event.startsAt)<=now)throw new Error('Upcoming game required');
  const model=source.index.scoreModel;
  if(!model||!fresh(model.trainedAt,now,22*86400000)||!fresh(model.cutoff+'T00:00:00Z',now,22*86400000))throw new Error('Forecast model unavailable');
  const quotes=validQuotes(source,event,now),distribution=scoreSamples(source,event,anchorMarket?quotes:[]);
  const selectedBooks=bookIds(requestedIds===undefined?(bookId?[bookId]:null):requestedIds);
  bookId=selectedBooks?.length===1?selectedBooks[0]:null;
  const scopedQuotes=quotes.filter(q=>!selectedBooks||selectedBooks.includes(q.bookId));
  if(!distribution)throw new Error('Score forecast unavailable');
  const live=telemetry&&fresh(telemetry.checkedAt,now,5*60000)?telemetry:null;
  const injury=live?.observations.filter(o=>o.eventId===event.id&&o.kind==='injury'&&fresh(o.observedAt,now,12*60000))||[];
  const players=source.index.players.filter(p=>p.events.includes(event.id));
  const context=gameContext(source,event,{now,telemetry:live});
  const projections=players.flatMap(p=>Object.keys(PROP_KEYS).map(m=>playerProjection(p,m)).filter(Boolean)).map(p=>{const warnings=projectionWarnings(p,context);return {...p,contextWarnings:warnings,roleReviewRequired:warnings.length>0};});
  const rows=[];
  for(const q of scopedQuotes){
    const s=q.selection,paired=pairFor(q,quotes,event);
    let probabilities,projection;
    if(GAME_MARKETS.has(s.market))probabilities=summarize(distribution.sample,s,event,paired?.threeWay);
    else{projection=projections.find(p=>p.name===s.participant&&p.market===s.market);if(!projection)continue;probabilities=propChance(projection,s);}
    const {win,push}=probabilities;
    const blocked=!!projection&&(projection.roleReviewRequired||injury.some(o=>o.playerId===projection.playerId&&['out','doubtful','inactive','injured reserve'].includes(String(o.value?.status).toLowerCase())));
    const same=scopedQuotes.filter(other=>JSON.stringify(other.selection)===JSON.stringify(s));
    const best=Math.max(...same.map(other=>other.decimal));
    rows.push({id:quoteId(q),selection:s,bookId:q.bookId,book:q.book,decimal:q.decimal,sourceAt:q.sourceAt,collectedAt:q.collectedAt,...probabilities,
      baseline:paired?.chance??null,minimumDecimal:win>0?(1-push)/win:null,conditionalEv:win*q.decimal-(1-push),priceStatus:fresh(q.sourceAt,now,120000)&&fresh(q.collectedAt,now,120000)?'recent_observation':'saved_snapshot',
      bestObservedPrice:q.decimal===best,blocked,reason:blocked?(projection.contextWarnings[0]||'Reported availability concern; check the original source before using this projection.'):null,contextWarnings:projection?.contextWarnings||[],
      playerId:projection?.playerId||null,threeWay:paired?.threeWay||false,forecastBasis:projection?'experimental_workload_rate':distribution.basis,modelValidated:false,hasEdge:false,rulesVerified:false});
  }
  rows.sort((a,b)=>Number(a.blocked)-Number(b.blocked)||Number(b.bestObservedPrice)-Number(a.bestObservedPrice)||b.conditionalEv-a.conditionalEv);
  const sample=distribution.sample,homeChance=summarize(sample,{market:'h2h',outcome:event.home},event);
  const categories=['spreads','totals','h2h','props'].map(market=>({market,label:{spreads:'Spread',totals:'Game total',h2h:'Moneyline',props:'Player props'}[market],rows:rows.filter(r=>market==='props'?PROP_KEYS[r.selection.market]:r.selection.market===market),status:rows.some(r=>market==='props'?PROP_KEYS[r.selection.market]:r.selection.market===market)?'priced_research':'prices_unavailable'}));
  const score={home:sample.reduce((a,r)=>a+r[0]*r[2],0),away:sample.reduce((a,r)=>a+r[1]*r[2],0),homeWin:homeChance.win,tie:homeChance.push,
    marginMedian:percentile(sample,r=>r[0]-r[1],.5),totalMedian:percentile(sample,r=>r[0]+r[1],.5),marginRange:[percentile(sample,r=>r[0]-r[1],.1),percentile(sample,r=>r[0]-r[1],.9)],totalRange:[percentile(sample,r=>r[0]+r[1],.1),percentile(sample,r=>r[0]+r[1],.9)]};
  const report={schemaVersion:1,version:GAME_VERSION,event,createdAt:new Date(now).toISOString(),cutoff:model.cutoff,modelVersion:model.version+'/'+GAME_VERSION,basis:distribution.basis,score,independentScore:distribution.independentScore,
    baselineHomeWin:source.index.scoreModel.baselineHomeWin??null,bookId,bookIds:selectedBooks,books:[...new Map(quotes.map(q=>[q.bookId,{id:q.bookId,name:q.book}])).values()],marketAsOf:quotes.filter(q=>GAME_MARKETS.has(q.selection.market)).map(q=>q.sourceAt).sort()[0]||null,availability:injury,weather:live?.observations.filter(o=>o.eventId===event.id&&o.kind==='weather'&&fresh(o.observedAt,now,35*60000))||[],categories:categories.map(c=>({...c,totalRows:c.rows.length,rows:c.rows.slice(0,150)})),projections:projections.slice(0,60),ranked:rows.filter(r=>!r.blocked).slice(0,12),validation:model.validation,legacyAudit:model.legacyAudit,hasEdge:false,recommendationsReady:false,
    summary:rows.length?'Game forecasts and exact-price comparisons are available. These are research estimates; no validated betting edge has been established.':selectedBooks?'The score outlook and player workload projections are available. A saved price from the selected books is unavailable for this game.':'The score outlook and player workload projections are available. Current sportsbook prices are unavailable for this game, so a priced comparison is not possible.',
    limits:['The score-only candidate did not beat historical market baselines; pricing stays market-anchored when two-sided quotes exist.','All displayed prices are observations, not guaranteed obtainable offers. Settlement rules are unverified.','Player projections condition on recorded appearances and do not establish availability. Opponent/role-change adjustments are not validated.','The score model is not a possession simulator; key-number and tail calibration remain unproven.'],
    sourceFingerprint:JSON.stringify([model.version,model.cutoff,event.id,selectedBooks,...quotes.map(q=>[quoteId(q),q.sourceAt,q.decimal])])};
  report.workloadTrial=workloadForecasts(source,event,{now,context});
  report.productionTrial=includeProduction?productionForecasts(source,event,{now,workloadTrial:report.workloadTrial,observations:rows}):{available:false,forecasts:[],rows:[],hasEdge:false};
  report.priceCoverage={checkedAt:report.createdAt,provider:'The Odds API',mode:'limited_saved_snapshots',bookIds:selectedBooks,markets:categories.map(c=>({market:c.market,quotes:c.rows.length,books:[...new Set(c.rows.map(r=>r.book))],newestAt:c.rows.map(r=>r.sourceAt).sort().at(-1)||null,oldestAt:c.rows.map(r=>r.sourceAt).sort()[0]||null})),notice:'Only listed exact selections are covered. Saved prices are not live or guaranteed available.'};
  report.priceCoverage.availability=priceAvailability(source.snapshot,now);
  const savedPriceAt=source.snapshot.odds?.fetchedAt;
  report.priceCoverage.savedSourceAt=savedPriceAt||null;
  report.priceCoverage.savedQuotesExpired=Number.isFinite(Date.parse(savedPriceAt))&&now-Date.parse(savedPriceAt)>18*3600000;
  report.context=context;report.decision=decisionBrief(report,context,{question,surnamePlayer:surnameCandidate(source.index,event,question)});report.visualEvidence=visualEvidence(source,event,report,question,now,scopedQuotes);report.comparison=compareResearch(report);return report;
}
