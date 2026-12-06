import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {decisionBrief} from './game-context.mjs';
import {selectionExplanation} from './answer-quality.mjs';
import {resolveGame,analyzeGame,requestedBook} from './game-analysis.mjs';
import worker,{deterministicGameRoute,deterministicPlan,validatePlan,retrieve,resetSourceCacheForTests} from './worker.mjs';
const cases=JSON.parse(readFileSync(new URL('./fixtures/answer-scenarios.json',import.meta.url)));
const now=Date.UTC(2026,10,17,12),at=new Date(now).toISOString();
const event={id:'nflverse:2026_11_KC_BUF',home:'Buffalo Bills',away:'Kansas City Chiefs',homeCode:'BUF',awayCode:'KC',startsAt:'2026-11-22T18:00:00Z',forecast:{homeMean:24,awayMean:20,modelVersion:'test',cutoff:'2026-11-12'}};
const players=[['receiver','Recorded Receiver','WR'],['qb','Recorded Quarterback','QB'],['runner','Recorded Runner','RB']].map(([id,name,position])=>({id,name,position,team:'BUF',events:[event.id],games:Array.from({length:8},(_,i)=>({date:'2026-11-08',week:10-i,stats:{attempts:30,passing_yards:240,targets:8,receiving_yards:60,receptions:5,carries:15,rushing_yards:65}}))}));
const defs=[['spreads',event.home,-3.5],['spreads',event.away,3.5],['totals','Over',45.5],['totals','Under',45.5],['h2h',event.home,null],['h2h',event.away,null],['player_reception_yds','Over',65.5,players[0]],['player_reception_yds','Under',65.5,players[0]],['player_receptions','Over',5.5,players[0]],['player_receptions','Under',5.5,players[0]],['player_pass_yds','Over',245.5,players[1]],['player_pass_yds','Under',245.5,players[1]],['player_rush_yds','Over',68.5,players[2]],['player_rush_yds','Under',68.5,players[2]]];
function source(){return {index:{events:[event],players,scoreModel:{version:'test',trainedAt:at,cutoff:'2026-11-12',residuals:Array.from({length:180},(_,i)=>[i%17-8,i*7%19-9]),validation:{adopted:false,hasEdge:false}}},snapshot:{odds:{coverage:{players:players.map(p=>({playerId:p.id,name:p.name}))}},props:{fetchedAt:at,demo:false,quotes:defs.map(([market,outcome,point,p])=>({selection:{eventId:event.id,market,outcome,point,participant:p?.name||'',period:'full_game',rules:p?'player_prop_unverified':'game_market_unverified'},bookId:'draftkings',book:'DraftKings',provider:'the-odds-api',sourceAt:at,collectedAt:at,decimal:1.91,status:'open',demo:false}))}}};}
for(const c of cases)test('answer contract: '+c.question,()=>{
 const data=source(),report=analyzeGame(data,event,{now,question:c.question});
 const d=report.decision;
 assert.equal(d.hasEdge,false);assert.equal(d.action,'pass');assert.equal(d.recommendationsReady,false);
 if(c.missing){assert.equal(d.price,null);assert.equal(d.judgment,null);assert.equal(d.priceBoundary,null);}
 else{
  assert.equal(d.price.selection.market,c.market);assert.equal(d.price.selection.outcome,c.outcome);assert.equal(d.price.selection.point,c.point);
  assert.equal(d.judgment.selection,d.price.selection);assert.ok(d.judgment.conditionalChance>=0&&d.judgment.conditionalChance<=1);assert.match(d.judgment.text,/not establish value/);
  assert.deepEqual(d.priceBoundary.selection,d.price.selection);assert.match(d.priceBoundary.linePolicy,/different line requires/);
  if(c.market==='spreads'||c.market==='totals'||c.market.startsWith('player_'))assert.equal(d.lean,null);
  for(const follow of d.followUps){assert.equal(resolveGame(data.index,follow.query,{},now)?.id,event.id);if(follow.label==='Show the opposing case'){const again=analyzeGame(data,event,{now,question:follow.query});assert.deepEqual(again.decision.price?.selection,d.price.selection);}}
 }
 if(c.clarify)assert.ok(d.clarification);
 if(c.ticket)assert.match(d.decidingFactor,/correlation-aware joint estimate/);
});
test('stale prices, blocked roles and an unavailable requested book cannot become a supported judgment',()=>{
 for(const mutate of [s=>s.snapshot.props.fetchedAt='2026-10-01T00:00:00Z',s=>s.snapshot.props.quotes.forEach(q=>q.status='closed')]){
  const data=source();mutate(data);assert.equal(analyzeGame(data,event,{now,question:'Bills spread -3.5'}).decision.judgment,null);
 }
 const data=source(),question='Bills spread -3.5 at FanDuel';assert.equal(analyzeGame(data,event,{now,question,bookId:requestedBook(question,{})}).decision.price,null);
 const report=analyzeGame(data,event,{now});report.categories.forEach(c=>c.rows.forEach(r=>r.blocked=true));assert.equal(decisionBrief(report,report.context,{question:'Recorded Receiver receiving yards over 65.5'}).judgment,null);
});

test('shorthand routes without model inference and charts preserve the actual requested market',()=>{
 const data=source();
 for(const question of ['Bills -3.5','Bills ML -150','Bills under 45.5','Recorded Receiver rec yds over 65.5'])assert.equal(deterministicGameRoute(question,data.index,{},now),true);
 assert.equal(analyzeGame(data,event,{now,question:'Bills -3.5'}).visualEvidence.teamMetric,'margin');
 const r=analyzeGame(data,event,{now,question:'Recorded Receiver over 65.5'});
 assert.match(r.decision.clarification,/Which player market/);assert.equal(r.decision.price,null);assert.equal(r.visualEvidence.players[0].line,null);
 const rec=analyzeGame(data,event,{now,question:'Recorded Receiver rec yds over 65.5'});
 assert.equal(rec.visualEvidence.players[0].metric,'receiving_yards');assert.equal(rec.visualEvidence.players[0].line,65.5);
 const total=analyzeGame(data,event,{now,question:'Bills under 45.5'});
 assert.equal(total.visualEvidence.teamMetric,'total');
 assert.equal(total.visualEvidence.teams[0].series.find(s=>s.metric==='total').line,45.5);
});

test('a player or matchup overview never silently chooses a priced side',()=>{
 const data=source();
 for(const question of ['Recorded Receiver','Tell me about the Bills']){
  const r=analyzeGame(data,event,{now,question});
  assert.equal(r.decision.price,null);assert.equal(r.decision.judgment,null);assert.equal(r.decision.priceBoundary,null);
  assert.match(r.decision.priceNotice,/No exact selection/);
 }
});

test('a team under question without a number requests the line rather than giving a winner lean',()=>{
 const data=source();
 for(const question of ['Bills under this week','Bills over','What about the under?']){
  const r=analyzeGame(data,event,{now,question});
  assert.equal(r.decision.reason,'selection_incomplete');assert.ok(r.decision.clarification);
  assert.equal(r.decision.price,null);assert.equal(r.decision.lean,null);
  assert.equal(r.visualEvidence.teamMetric,'total');
  for(const team of r.visualEvidence.teams)assert.equal(team.series.find(s=>s.metric==='total').line,null);
 }
});

test('unsupported scope cannot borrow full-game prices, chart lines or winner leans',()=>{
 const data=source();
 for(const question of ['Bills first-half spread -3.5','Bills team total under 45.5','Recorded Quarterback 1H passing yards under 245.5','Bills regulation-only moneyline','Bills live spread -3.5']){
  const r=analyzeGame(data,event,{now,question});
  assert.equal(r.decision.reason,'unsupported_scope');assert.equal(r.decision.price,null);assert.equal(r.decision.lean,null);assert.equal(r.comparison.summary.primary,false);
  assert.equal(r.visualEvidence.priceComparison.selection,null);
  for(const p of r.visualEvidence.players)assert.equal(p.line,null);
  for(const t of r.visualEvidence.teams)for(const s of t.series)assert.ok(s.line==null);
 }
 assert.throws(()=>validatePlan({tool:'analyze_game',query:'Bills spread -3.5'},'Bills first-half spread -3.5',data.index,{}),/market scope/);
 assert.throws(()=>validatePlan({tool:'analyze_game',query:'Recorded Receiver rushing yards under 65.5'},'Recorded Receiver receiving yards under 65.5',data.index,{}),/requested market/);
 assert.throws(()=>validatePlan({tool:'analyze_game',query:'Recorded Receiver receiving yards under 65.5'},'Recorded Receiver under 65.5',data.index,{}),/requested market/);
});

test('an unknown new subject cannot reuse a previous game, while clear contextual questions and lowercase three-letter codes work',()=>{
 const data=source(),context={eventId:event.id};
 for(const q of ['Lakers total over 221.5','Unknown Receiver receiving yards under 65.5']){
  assert.equal(resolveGame(data.index,q,context,now),null);
  assert.equal(validatePlan({tool:'analyze_game',query:'Game total over '+(q.includes('221.5')?'221.5':'65.5')},q,data.index,context,now).tool,'clarify');
 }
 for(const q of ['Is that still a good bet?','What about the under at DraftKings?','Game total under 45.5','over/under 45.5','the money line'])assert.equal(resolveGame(data.index,q,context,now)?.id,event.id);
 for(const q of ['buf -3.5','KC moneyline'])assert.equal(resolveGame(data.index,q,{},now)?.id,event.id);
 assert.equal(resolveGame(data.index,'kc moneyline',{},now),null);
 const r=analyzeGame(data,event,{now,question:'Game spread -3.5'});
 assert.ok(r.decision.clarification);for(const t of r.visualEvidence.teams)assert.equal(t.series.find(s=>s.metric==='margin').line,null);
});
test('break-even arithmetic preserves pushes and never creates an alternate-line cutoff or a guaranteed value claim',()=>{
 const row={selection:{market:'spreads',outcome:'Bills',point:-3},win:.45,push:.1,decimal:1.91,forecastBasis:'market_anchored'};
 const result=selectionExplanation({basis:'experimental_score_candidate'},row);assert.equal(result.priceBoundary.minimumDecimal,2);assert.equal(result.judgment.conditionalChance,.5);assert.equal(result.judgment.direction,'balanced');assert.equal(result.priceBoundary.relation,'below_model_threshold');assert.match(result.judgment.text,/Market-based/);
 assert.equal(selectionExplanation({}, {...row,win:0}).priceBoundary,null);assert.equal(selectionExplanation({}, {...row,win:.95,push:.1}).judgment,null);
});
test('a lineup concern is not misrepresented as a directional case against the requested side',()=>{
 const data=source(),report=analyzeGame(data,event,{now});
 report.context.alerts=[{team:'KC',kind:'offensive_line',text:'KC has a reported line concern.'}];
 const brief=decisionBrief(report,report.context,{question:'Bills spread line -3.5'});
 assert.match(brief.decidingFactor,/KC has/);assert.match(brief.counterargument,/selection losing/);assert.match(brief.counterargument,/could change/);
 assert.notEqual(brief.counterargument,brief.decidingFactor);
});
test('everyday wording keeps the asked team and total, and a missing price stays unavailable',()=>{
 const data=source();
 for(const question of ['over/under 45.5','game o/u 45.5']){
  const r=analyzeGame(data,event,{now,question});
  assert.equal(r.decision.price,null);assert.equal(r.decision.lean,null);assert.equal(r.decision.reason,'selection_incomplete');
  assert.match(r.decision.clarification,/over or under/);assert.equal(r.visualEvidence.teamMetric,'total');
  assert.equal(r.visualEvidence.teams[0].series.find(s=>s.metric==='total').line,45.5);
 }
 const under=analyzeGame(data,event,{now,question:'Bills o/u under 45.5'});
 assert.equal(under.decision.price.selection.outcome,'Under');assert.equal(under.decision.price.selection.point,45.5);assert.equal(under.decision.lean,null);
 const ml=analyzeGame(data,event,{now,question:'Bills money line'});
 assert.equal(ml.decision.price.selection.market,'h2h');assert.equal(ml.decision.price.selection.outcome,'Buffalo Bills');assert.equal(ml.decision.lean,null);
 assert.match(ml.decision.judgment.text,/comparison, not a pick/);
 assert.equal(analyzeGame(data,event,{now,question:'Bills to win'}).decision.price.selection.outcome,'Buffalo Bills');
 assert.equal(analyzeGame(data,event,{now,question:'KC money line at +150'}).decision.price.selection.outcome,'Kansas City Chiefs');
 const prop=analyzeGame(data,event,{now,question:'Recorded Receiver over/under 65.5'});
 assert.equal(prop.decision.price,null);assert.equal(prop.decision.lean,null);assert.match(prop.decision.clarification,/Which player market/);
 const missing=analyzeGame(data,event,{now,question:'Bills spread -2.5'});
 assert.equal(missing.decision.price,null);assert.match(missing.decision.headline,/unavailable/);assert.match(missing.decision.priceNotice,/unavailable/);
 assert.throws(()=>validatePlan({tool:'analyze_game',query:'Game total under 45.5'},'over/under 45.5',data.index,{},now),/explicit side/);
 assert.equal(deterministicGameRoute('Bills money line',data.index,{},now),true);
 assert.equal(deterministicPlan('Recorded Receiver over/under 65.5',data.index,{},now).tool,'clarify');
});

const clubs=Object.fromEntries([
 'ARI Arizona Cardinals','ATL Atlanta Falcons','BAL Baltimore Ravens','BUF Buffalo Bills','CAR Carolina Panthers','CHI Chicago Bears',
 'CIN Cincinnati Bengals','CLE Cleveland Browns','DAL Dallas Cowboys','DEN Denver Broncos','DET Detroit Lions','GB Green Bay Packers',
 'HOU Houston Texans','IND Indianapolis Colts','JAX Jacksonville Jaguars','KC Kansas City Chiefs','LV Las Vegas Raiders',
 'LAC Los Angeles Chargers','LAR Los Angeles Rams','MIA Miami Dolphins','MIN Minnesota Vikings','NE New England Patriots','NO New Orleans Saints',
 'NYG New York Giants','NYJ New York Jets','PHI Philadelphia Eagles','PIT Pittsburgh Steelers','SF San Francisco 49ers','SEA Seattle Seahawks',
 'TB Tampa Bay Buccaneers','TEN Tennessee Titans','WAS Washington Commanders',
].map(row=>[row.slice(0,row.indexOf(' ')),row.slice(row.indexOf(' ')+1)]));
const week13Now=Date.parse('2026-12-06T02:40:00Z');
const week13Index={clubs,events:[
 ['BUF','NE','06T21:25'],['CAR','MIN','06T21:25'],['CIN','CLE','06T18:00'],
 ['DET','ATL','06T18:00'],['WAS','TEN','06T18:00'],['LAC','TB','06T18:00'],
 ['HOU','PIT','07T01:20'],['DAL','SEA','08T01:15'],['MIN','NE','11T01:15'],
].map(([awayCode,homeCode,kickoff])=>({id:awayCode+'_'+homeCode,home:clubs[homeCode],away:clubs[awayCode],awayCode,homeCode,startsAt:'2026-12-'+kickoff+':00Z'})),players:[
 {name:'Justin Jefferson',team:'MIN',events:['CAR_MIN','MIN_NE']},
 {name:'Jahmyr Gibbs',team:'DET',events:['DET_ATL']},
 {name:"Ja'Marr Chase",team:'CIN',events:['CIN_CLE']},
]};
for(const [question,expected] of [
 ['LAC LV total feels low, over 44.5 or nah?',null],
 ['Bills total was 44 earlier, did it move?','BUF_NE'],
 ['Lions spread, ten point favorites','DET_ATL'],
 ['Bills under 44 a car crash','BUF_NE'],
 ['jefferson over 85.5 rec yds at NE thursday?','MIN_NE'],
 ["gibbs anytime TD vs titans what's the price",null],
 ['Better Thursday bet, Vikings ML or Lakers -4.5?','MIN_NE'],
 ['does lambeau cold in december actually help unders? thinking under on bills pack SNF',null],
 ["why'd the KC CIN line move? sharps on the bengals?",null],
 ["Bengals-Browns tomorrow, do we know who's starting at QB for Cleveland",'CIN_CLE'],
 ['Did the total for Lions-Falcons really drop','DET_ATL'],
 ['Dallas ML at Seattle Monday is +155','DAL_SEA'],
 ['Jefferson over 85.5 rec yds vs Carolina tomorrow','CAR_MIN'],
 ['texans steelers SNF line moved like 2 pts today, injury news or sharp action?','HOU_PIT'],
 ['Is the wind in Pittsburgh tomorrow night bad enough to matter for Texans-Steelers?','HOU_PIT'],
 ["Ja'Marr Chase over 85.5 rec yds",'CIN_CLE'],
 ['cincy@Cleveland/CLE tomorrow','CIN_CLE'],
 ['no way the bolts cover against the bucs','LAC_TB'],
 ['Bills/Pats sunday night',null],
 ['Vikings TNF tomorrow',null],
 ['Vikings next week','MIN_NE'],
 ['Vikings this week','CAR_MIN'],
 ['Vikings on 2026-12-10','MIN_NE'],
 ['Los Angeles ML',null],
])test('game resolution: '+question,()=>{
 assert.equal(resolveGame(week13Index,question,{},week13Now)?.id??null,expected);
});

test('surname hints exclude ambiguous surnames, club aliases and betting words',()=>{
 const index={...week13Index,players:[...week13Index.players,
  {name:'Other Jefferson',team:'BUF',events:['BUF_NE']},
  {name:'Other Sharp',team:'DET',events:['DET_ATL']},
  {name:'Other Love',team:'DET',events:['DET_ATL']},
  {name:'Other Vikings',team:'DET',events:['DET_ATL']},
 ]};
 assert.equal(resolveGame(index,'Jefferson over 85.5 rec yds',{},week13Now),null);
 assert.equal(resolveGame(index,'Love the Vikings here. Sharp money?',{},week13Now)?.id,'CAR_MIN');
 assert.equal(resolveGame(index,'Justin Jefferson over 85.5 rec yds',{},week13Now)?.id,'CAR_MIN');
});

const lamar={id:'lamar',name:'Lamar Jackson',team:'BAL',position:'QB',events:[]};
const adams={id:'adams',name:'Davante Adams',team:'LAR',position:'WR',events:[]};
const outsideIndex={...week13Index,schemaVersion:1,cutoff:'2026-12-05',retrievedAt:'2026-12-06T01:00:00Z',
 scoreModel:{...source().index.scoreModel,trainedAt:'2026-12-06T01:00:00Z',cutoff:'2026-12-05'},
 events:week13Index.events.map(game=>({...game,forecast:event.forecast})),
 players:[...week13Index.players,lamar,adams]};
const snapshot={schemaVersion:1,props:{quotes:[]}};

for(const [question,teams,player] of [
 ['LAC LV total feels low, over 44.5 or nah?',['Los Angeles Chargers','Las Vegas Raiders']],
 ['is lamar playing vs bucs?',['Tampa Bay Buccaneers','Baltimore Ravens'],lamar],
 ['davante adams over 60.5 yds for the jets vs broncos?',['Denver Broncos','New York Jets'],adams],
])test('retrieval stays on the request: '+question,()=>{
 const checkedAt=new Date(week13Now).toISOString();
 const evidence=retrieve(question,{eventId:'BUF_NE'},{index:outsideIndex,snapshot},{
  checkedAt,sources:[],observations:[{kind:'injury',eventId:'LAC_TB',observedAt:checkedAt},
   {kind:'news',eventId:'nfl',observedAt:checkedAt}],
 },week13Now);
 const team=evidence.team_evidence[0];
 assert.deepEqual(team.events,[]);
 assert.deepEqual(team.telemetry,[]);
 assert.equal(team.requestedGame.state,'not_in_research_window');
 assert.deepEqual(team.requestedGame.teams,teams);
 assert.equal(team.requestedGame.researchWindowEndsAt,'2026-12-11T01:15:00Z');
 if(player)assert.deepEqual(evidence.player_evidence,[{
  id:player.id,name:player.name,team:player.team,position:player.position,recordedThrough:outsideIndex.cutoff,
  noGameInResearchWindow:true,notice:'Recorded team from box scores through the cutoff; not a confirmed current roster.',
 }]);
});

test('surname-only player questions name the one recorded candidate without pricing it',()=>{
 const index={...outsideIndex,players:outsideIndex.players.map(player=>({games:[],...player}))},data={index,snapshot};
 const game=id=>index.events.find(e=>e.id===id),ask=(question,id='MIN_NE',players=index.players)=>analyzeGame({...data,index:{...index,players}},game(id),{now:week13Now,question}).decision;
 let d=ask('jefferson over 85.5 rec yds at NE thursday?');
 assert.equal(d.clarification,'Did you mean Justin Jefferson? Ask again with his full name, the market, side and line (for example: Justin Jefferson receiving yards over 85.5).');
 assert.equal(d.price,null);assert.equal(d.judgment,null);
 d=ask('jefferson rec yds at NE thursday?');
 assert.equal(d.clarification,'Did you mean Justin Jefferson? Ask again with his full name, the market, side and line.');
 assert.equal(d.price,null);
 const generic='Which recorded player should I use? Give one full player name with the market, side and line.';
 assert.equal(ask('jefferson over 85.5 rec yds',undefined,[...index.players,{name:'Other Jefferson',team:'NE',events:['MIN_NE'],games:[]}]).clarification,generic);
 assert.equal(ask('jefferson over 85.5 rec yds','BUF_NE').clarification,generic);
 assert.equal(ask('vikings receiver over 85.5 rec yds').clarification,generic);
});

test('out-of-window game analysis and Coach chat use the saved matchup',async t=>{
 t.mock.method(Date,'now',()=>week13Now);
 const doc=JSON.parse(readFileSync(new URL('./fixtures/line-moves.json',import.meta.url)));
 const original=globalThis.fetch;
 let lineFetches=0,modelInputs;
 try{
  resetSourceCacheForTests();
  globalThis.fetch=async url=>{
   const path=new URL(url).pathname;
   if(path.endsWith('/coach-index.json'))return Response.json(outsideIndex);
   if(path.endsWith('/snapshot.json'))return Response.json(snapshot);
   if(path.endsWith('/line-moves.json')){lineFetches++;return Response.json(doc);}
   return new Response(null,{status:404});
  };
  const env={
   STATE:{idFromName:name=>name,get:()=>({fetch:async()=>Response.json({observations:[]})})},
   AI:{run:async (_,request)=>{
    modelInputs=JSON.parse(request.messages[1].content).providedInputs;
    return {response:{answer:'This game is outside the research window.',cited:['team_evidence']}};
   }},
  };
  const ask=async (question,route='game-analysis')=>{
   const response=await worker.fetch(new Request('https://coach.test/v1/'+route,{
    method:'POST',headers:{Origin:'https://addversity.github.io','Content-Type':'application/json'},
    body:JSON.stringify({question}),
   }),env);
   assert.equal(response.status,200);
   return response.json();
  };
  const question='LAC LV total feels low, over 44.5 or nah?';
  const result=await ask(question);
  assert.equal(result.available,false);
  assert.equal(result.reason,'choose_game');
  assert.equal(result.games[0].id,'BUF_NE');
  assert.match(result.notice,/Los Angeles Chargers at Las Vegas Raiders on Sun Dec 13/);
  assert.match(result.notice,/not in Coach's game research window yet.*through Thu Dec 10.*no score outlook, injury or weather/);
  assert.match(result.notice,/total 43.5, unchanged/);
  assert.equal(result.marketLines.find(row=>row.market==='totals').closeLine,43.5);
  assert.match((await ask('BUF DEN total')).notice,/Saved prices for it are unavailable/);
  assert.equal((await ask('game total')).notice,undefined);
  const resolved=await ask('Bills total was 44 earlier, did it move?');
  assert.equal(resolved.available,true);
  assert.match(resolved.summary,/total 44, moved from 44.5/);
  assert.match(resolved.summary,/^The score outlook and player workload projections are available\. Exact quotes for a priced comparison are unavailable; the saved market lines below are for reference only\.\n\nSaved market lines/);
  assert.doesNotMatch(resolved.summary,/Current sportsbook prices are unavailable/);
  assert.ok(resolved.summary.length<=2000);
  assert.equal(resolved.marketLines.find(row=>row.market==='spreads').closeLine,9.5);
  assert.equal((await ask(question,'coach')).available,true);
  let evidence=modelInputs.team_evidence[0];
  assert.deepEqual(evidence.events,[]);
  assert.match(evidence.savedMarketLines.text,/total 43.5/);
  assert.deepEqual(evidence.savedMarketLines.rows.map(row=>row.market),['spreads','totals']);
  assert.equal((await ask('Bills total was 44 earlier, did it move?','coach')).available,true);
  evidence=modelInputs.team_evidence[0];
  assert.match(evidence.savedMarketLines.text,/total 44, moved from 44.5/);
  assert.equal(lineFetches,1);
 }finally{globalThis.fetch=original;resetSourceCacheForTests();}
});

test('game analysis and Coach chat scope slow-book and weather notes to the question', async t=>{
 t.mock.method(Date,'now',()=>week13Now);
 const flags=JSON.parse(readFileSync(new URL('./fixtures/slow-book-flags.json',import.meta.url)));
 flags.current.push({...flags.current[2],home:'WAS',away:'TEN'});
 const weather=[
  {kind:'weather',eventId:'BUF_NE',value:{wind:31}},
  {kind:'weather',eventId:'DET_ATL',value:{wind:12}},
 ];
 resetSourceCacheForTests();
 t.after(resetSourceCacheForTests);
 t.mock.method(globalThis,'fetch',async url=>{
  const path=new URL(url).pathname;
  if(path.endsWith('/coach-index.json'))return Response.json({...outsideIndex,players:outsideIndex.players.map(player=>({games:[],...player}))});
  if(path.endsWith('/snapshot.json'))return Response.json(snapshot);
  if(path.endsWith('/assets/assets/slow-book.json'))return Response.json(flags);
  return new Response(null,{status:404});
 });
 const env={
  STATE:{idFromName:name=>name,get:()=>({fetch:async()=>Response.json({observations:weather})})},
  AI:{run:async()=>({response:{answer:'Here is the saved research.',cited:['team_evidence']}})},
 };
 const ask=async (route,question,context)=>{
  const response=await worker.fetch(new Request('https://coach.test/v1/'+route,{
   method:'POST',headers:{Origin:'https://addversity.github.io','Content-Type':'application/json'},
   body:JSON.stringify({question,context}),
  }),env);
  assert.equal(response.status,200);
  const result=await response.json();
  assert.equal(result.available,true,JSON.stringify(result));
  return result;
 };
 for(const route of ['game-analysis','coach']){
  const prop=await ask(route,'jefferson over 85.5 rec yds at NE thursday?');
  if(route==='game-analysis'){
   assert.equal(prop.event.id,'MIN_NE');
   assert.match(prop.decision.clarification,/^Did you mean Justin Jefferson\? .*\(for example: Justin Jefferson receiving yards over 85\.5\)\.$/);
   assert.equal(prop.decision.price,null);
  }
  assert.doesNotMatch(prop.summary||prop.answer,/hasn't moved yet|Hard Rock/);
  const total=await ask(route,'Did the total for Lions-Falcons really drop from 49.5 to 47?',{eventId:'BUF_NE'});
  assert.match(total.summary||total.answer,/Hard Rock is still at 49\.5 on the total \(DET at ATL\).*moved to 47\.0/);
  assert.doesNotMatch(total.summary||total.answer,/Goff passing yards|31 mph wind/);
  const spread=await ask(route,'Bills spread at NE');
  assert.match(spread.summary||spread.answer,/Hard Rock is still at 9\.5 on the spread \(BUF at NE\).*moved to 8\.5/);
  if(route==='coach')assert.match(total.answer,/12 mph wind/);
 }
 for(const question of ['the total was 44','ten point favorites']){
  assert.doesNotMatch((await ask('coach',question)).answer,/hasn't moved yet|Hard Rock/);
 }
});
