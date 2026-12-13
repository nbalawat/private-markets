{
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const NS="http://www.w3.org/2000/svg";
const RM=matchMedia("(prefers-reduced-motion: reduce)").matches;
const D=window.__VD;

/* ---------- hero flow ---------- */
{
const svg=$("flow");
const SRC=[["Fund administrator","10 feeds","cash flows · NAV · commitments"],["Loan servicer","7 feeds","positions · covenants"],["Portfolio companies","6 feeds","financials · valuations"],["Market and reference","7 feeds","indices · rates · FX · peers"]];
const DOM=[["Fund administration",8],["Fund finance",2],["Portfolio monitoring",6],["Loan servicing",7],["Market reference",7]];
const APP=[["LP portal","briefing · explain · exposure"],["GP workbench","firm · funds · credit · operations"],["Ask in plain English","governed metric views"],["Board packs","same governed numbers"],["Data sharing to LPs","governed delivery"]];
const LINK=[[0,0],[0,1],[1,3],[2,2],[3,4]];
let h="";
const box=(x,y,w,hh,cls)=>`<rect x="${x}" y="${y}" width="${w}" height="${hh}" class="${cls}"/>`;
const sy=i=>40+i*128, dy=i=>40+i*100, ay=i=>40+i*100;
h+=`<text x="20" y="24" class="fh">Sources</text><text x="380" y="24" class="fh">Canonical model</text><text x="700" y="24" class="fh">Metrics and proof</text><text x="985" y="24" class="fh">Experiences</text>`;
const paths=[];
LINK.forEach(([s,d])=>paths.push(`M250 ${sy(s)+45} C 320 ${sy(s)+45}, 310 ${dy(d)+35}, 380 ${dy(d)+35}`));
DOM.forEach((_,d)=>paths.push(`M600 ${dy(d)+35} C 650 ${dy(d)+35}, 650 280, 700 280`));
APP.forEach((_,a)=>paths.push(`M900 280 C 940 280, 945 ${ay(a)+32}, 985 ${ay(a)+32}`));
paths.forEach((p,i)=>{h+=`<path d="${p}" class="fl" id="fp${i}"/>`;});
SRC.forEach(([t,n,s],i)=>{h+=box(20,sy(i),230,90,"fb")+`<text x="34" y="${sy(i)+28}" class="ft">${esc(t)}</text><text x="34" y="${sy(i)+52}" class="fn">${esc(n)}</text><text x="34" y="${sy(i)+74}" class="fs">${esc(s)}</text>`;});
DOM.forEach(([t,n],i)=>{h+=box(380,dy(i),220,70,"fb dom")+`<text x="394" y="${dy(i)+30}" class="ft">${esc(t)}</text><text x="394" y="${dy(i)+54}" class="fs">${n} entities</text>`;});
h+=box(700,150,200,260,"fb big")+`<text x="800" y="210" class="bign" text-anchor="middle">388</text><text x="800" y="238" class="ftw" text-anchor="middle">governed metrics</text><text x="800" y="262" class="fsw" text-anchor="middle">29 reporting tables</text><line x1="725" x2="875" y1="290" y2="290" class="wl"/><text x="800" y="330" class="bign2" text-anchor="middle">9,045</text><text x="800" y="356" class="ftw" text-anchor="middle">tests passing</text><text x="800" y="380" class="fsw" text-anchor="middle">0 failing</text>`;
APP.forEach(([t,s],i)=>{h+=box(985,ay(i),200,64,"fb"+(i<2?" app":""))+`<text x="999" y="${ay(i)+28}" class="ft">${esc(t)}</text><text x="999" y="${ay(i)+48}" class="fs">${esc(s)}</text>`;});
if(!RM){paths.forEach((p,i)=>{for(let k=0;k<2;k++){const dur=(2.6+((i*7)%5)*0.35).toFixed(2);h+=`<circle r="4" class="dot${i>=LINK.length+DOM.length?" r":""}"><animateMotion dur="${dur}s" begin="-${(k*dur/2+i*0.17).toFixed(2)}s" repeatCount="indefinite" path="${p}"/></circle>`;}});}
svg.insertAdjacentHTML("beforeend",h);
}

/* ---------- pain and cast ---------- */
$("pain").innerHTML=[
 ["Numbers that disagree","IRR, unfunded and DPI computed slightly differently by the administrator, the GP and the LP, with no record of which convention was used.","M10 50h30v-30h-30z M50 50h30v-38h-30z M90 50h30v-24h-30z"],
 ["Answers that take days","\"How was this calculated?\" becomes an email chain back to finance, at the moment the investor wants confidence.","M10 14h110v40h-110z M10 14l55 26l55-26"],
 ["Every client starts again","Each administrator's files have their own layout and codes, so each onboarding rebuilds the same logic in a new spreadsheet.","M10 10h30v18h-30z M50 10h30v18h-30z M90 10h30v18h-30z M10 36h30v18h-30z M50 36h30v18h-30z M90 36h30v18h-30z"]
].map(([t,b,p])=>`<div><svg viewBox="0 0 130 64" class="pic" aria-hidden="true"><path d="${p}"/></svg><h3>${esc(t)}</h3><p>${esc(b)}</p></div>`).join("");
$("cast").innerHTML=[["MC","Maria Chen","COO at the manager. Owns the quarter close and the firm's numbers in front of the board."],["JO","James Okafor","Head of investor relations. Prepares capital calls and answers LP questions."],["DW","Dana Whitfield","CIO of Delacroix Capital, a family office invested in five of the manager's funds."],["388","The platform","Sits between the administrator's files and everyone who reads the numbers."]]
 .map(([i,n,r],k)=>`<div><span class="av${k===3?" p":""}">${esc(i)}</span><b>${esc(n)}</b><span class="muted">${esc(r)}</span></div>`).join("");

/* ---------- feeds wall ---------- */
{
const G=[["Fund administrator",["funds","investors","commitments","fund_cash_flows","investor_cash_flows","capital_account_statements","fund_nav_reports","carried_interest","fund_financing_facilities","fund_financing_balances"]],
 ["Loan servicer",["borrowers","loan_facilities","loan_positions","loan_transactions","facility_amendments","covenant_tests","borrower_financials"]],
 ["Portfolio companies",["companies","investments","investment_transactions","company_financials","valuations","board_commentary"]],
 ["Market and reference",["index_levels","index_metadata","reference_rates","fx_rates","peer_benchmarks","sectors","countries"]]];
const BAD={fund_cash_flows:"null amounts, orphan fund, duplicates, US dates",investor_cash_flows:"duplicate rows",fund_nav_reports:"estimate → final → restated",company_financials:"revenue ×1000, missing EBITDA",loan_positions:"negative principal",valuations:"restated (version 2)",index_levels:"missing days",funds:"changes over time"};
$("feeds").innerHTML=G.map(([g,fs])=>`<div class="fg"><h3>${esc(g)}</h3><div class="tiles">${fs.map(f=>`<div class="tile${BAD[f]?" bad":""}"><b>${esc(f.replace(/_/g," "))}</b>${BAD[f]?`<span>${esc(BAD[f])}</span>`:""}</div>`).join("")}</div></div>`).join("");
$("dq").innerHTML=[["6","fund cash-flow rows quarantined","never silently dropped"],["3","revenue figures corrected","reported ×1000 by the company"],["5","loan balances sign-corrected","delivered negative"],["7 / 7","controls passing","each with a threshold"],["31,613","graph relationships checked","no dangling links"]]
 .map(([n,a,b])=>`<div><div class="num">${esc(n)}</div><b>${esc(a)}</b><span class="muted">${esc(b)}</span></div>`).join("");
}

/* ---------- transaction translation ---------- */
{
const A=[["transaction_id","F001-TX00031"],["fund_id","F001"],["transaction_date","2014-07-07"],["direction","CALL"],["transaction_type","FUND_EXPENSES"],["amount","220000.0"],["recallable","False"]];
const B=[["TxnRef","F001-TX00031"],["FundCode","F001"],["ValueDate","07/07/2014"],["Category","EXP"],["SubCategory","EXP"],["NetAmount","-220000.0"],["Recallable","N"]];
const C=[["transaction_id","F001-TX00031"],["fund_id","F001"],["transaction_date","7 Jul 2014"],["direction","CALL"],["transaction_type","FUND_EXPENSES"],["amount","220,000.00 USD"],["recallable","false"]];
const DIFF=new Set([2,3,4,5,6]);
const card=(t,s,rows,cls)=>`<div class="tcard ${cls}"><div class="th"><b>${esc(t)}</b><span>${esc(s)}</span></div><dl>${rows.map(([k,v],i)=>`<dt>${esc(k)}</dt><dd class="${DIFF.has(i)&&cls!=="can"?"hl":""}">${esc(v)}</dd>`).join("")}</dl></div>`;
$("tx").innerHTML=`<div class="tsrc">${card("Administrator A","fund_cash_flows.csv · ISO dates, positive amounts",A,"a")}${card("Administrator B","CapitalActivity_2014Q2.csv · dd/MM/yyyy, signed ledger, short codes",B,"b")}</div>
<div class="tarrow" aria-hidden="true"><span>mapping files</span><svg viewBox="0 0 60 120"><path d="M5 30 C 30 30, 30 60, 55 60 M5 90 C 30 90, 30 60, 55 60 M45 52 L55 60 L45 68"/></svg></div>
<div class="tdst">${card("Canonical fund transaction","one meaning, whichever administrator sent it",C,"can")}<p class="small">Highlighted: what the mapping translated. B's codes EXP, CC, MF, DIST and its own codes for equalisation and transfers (EQL, EQLR, EQLI, XFRI, XFRO) map to the same canonical vocabulary.</p></div>`;
}

/* ---------- canonical model diagram ---------- */
{
const svg=$("erd");
const COL=[["Fund administration",20,["fund","investor","commitment","fund transaction","investor transaction","fund NAV report","capital account statement","carried interest payment"]],
 ["Portfolio monitoring",270,["portfolio company","investment","investment transaction","company financials","valuation","board document"]],
 ["Loan servicing",520,["borrower","loan facility","loan position","loan transaction","borrower financials","covenant test","facility amendment"]],
 ["Market reference",770,["market index","index level","reference rate","FX rate","peer benchmark","sector","country"]]];
const pos={};let h="";
COL.forEach(([t,x,es])=>{h+=`<text x="${x}" y="22" class="eh">${esc(t)}</text>`;es.forEach((e,i)=>{const y=40+i*50;pos[e]=[x,y];h+=`<rect x="${x}" y="${y}" width="200" height="34" class="eb"/><text x="${x+12}" y="${y+22}" class="et">${esc(e)}</text>`;});});
h+=`<text x="270" y="352" class="eh">Fund finance</text>`;[["fund financing facility",370],["fund financing balance",420]].forEach(([e,y])=>{pos[e]=[270,y];h+=`<rect x="270" y="${y}" width="200" height="34" class="eb"/><text x="282" y="${y+22}" class="et">${esc(e)}</text>`;});
const E=[["commitment","fund"],["commitment","investor"],["fund transaction","fund"],["investor transaction","fund transaction"],["investor transaction","investor"],["fund NAV report","fund"],["capital account statement","investor"],["investment","fund"],["investment","portfolio company"],["valuation","investment"],["company financials","portfolio company"],["investment transaction","investment"],["loan facility","fund"],["loan facility","borrower"],["loan position","loan facility"],["covenant test","loan facility"],["facility amendment","loan facility"],["borrower financials","borrower"],["index level","market index"],["fund financing facility","fund"],["fund financing balance","fund financing facility"],["peer benchmark","fund"]];
let lines="";
E.forEach(([a,b])=>{const [ax,ay]=pos[a],[bx,by]=pos[b];const y1=ay+17,y2=by+17;
 if(ax===bx){const x=ax;lines+=`<path d="M${x} ${y1} C ${x-24} ${y1}, ${x-24} ${y2}, ${x} ${y2}" class="el"/>`;}
 else{const L=ax<bx?[ax+200,bx]:[ax,bx+200];lines+=`<path d="M${L[0]} ${y1} C ${(L[0]+L[1])/2} ${y1}, ${(L[0]+L[1])/2} ${y2}, ${L[1]} ${y2}" class="el"/>`;}});
svg.innerHTML=lines+h;
}

/* ---------- metric treemap ---------- */
{
const F=[["Loan analytics",75,"c"],["Credit portfolio",54,"c"],["Deal performance",53,"p"],["Portfolio company KPIs",23,"p"],["NAV bridge",22,"f"],["Defaults and recoveries",21,"c"],["Gross vs net",18,"f"],["Peer benchmarking",16,"f"],["Credit return attribution",15,"c"],["Risk and value creation",14,"p"],["Covenant monitoring",11,"c"],["LP liquidity",11,"l"],["Forecasting",10,"f"],["J-curve",9,"f"],["Valuation quality",8,"f"],["Fund net performance",7,"f"],["Firm AUM",7,"f"],["Credit risk models",7,"c"],["Rating migration",4,"c"]];
$("tree").innerHTML=F.map(([n,v,k])=>`<div class="tm ${k}" style="flex:${v} 1 ${Math.max(90,v*9)}px;min-height:${Math.max(70,v*2.2)}px"><b>${v}</b><span>${esc(n)}</span></div>`).join("")+`<p class="small" style="flex-basis:100%;margin-top:8px">Red: private credit. Black: deals and portfolio companies. Grey: fund and LP performance. A metric can sit in two families.</p>`;
$("layers").innerHTML=[["Reference implementations","Every formula is recomputed by a separate calculator and must agree with the production engine."],["Invariants on every table","Identities that must always hold, such as TVPI = DPI + RVPI, checked across every reporting table."],["Golden dataset","8,121 expected values worked out by hand on a deliberately awkward dataset, run end to end."],["Two-client equivalence","91 checks: a second administrator's formats must give identical results."],["Browser journeys","49 journeys through every page; no blank figure without a reason, no screen value the data does not support."]]
 .map(([t,b],i)=>`<div style="margin-left:${i*3}%"><span class="li">${i+1}</span><div><b>${esc(t)}</b><span class="muted">${esc(b)}</span></div></div>`).join("");
const svg=$("dp");const mx=12000,W=420,x0=120;const bw=v=>v/mx*W;
svg.innerHTML=`<text x="0" y="52" class="ct">Before the fix</text><rect x="${x0}" y="34" width="${bw(10457.1)}" height="28" class="bk"/><rect x="${x0+bw(10457.1)}" y="34" width="${bw(695.4)}" height="28" class="rd"/><text x="${x0+bw(11152.5)+6}" y="53" class="cv">$11,152.5m</text>
<text x="0" y="122" class="ct">After the fix</text><rect x="${x0}" y="104" width="${bw(10457.1)}" height="28" class="bk"/><text x="${x0+bw(10457.1)+6}" y="123" class="cv">$10,457.1m</text>
<text x="${x0+bw(10457.1)}" y="22" class="cr" text-anchor="middle">+$695.4m overstated</text><text x="${x0}" y="170" class="cs">Firm dry powder at 30 September 2026</text>`;
}

/* ---------- annotated screenshots ---------- */
{
const CO={
 "an-dq":[[34.5,21,"Seven controls, all passing: anything failing would block the quarter close."],[82.6,21,"31,613 knowledge-graph relationships checked for dangling links."],[18.4,44.9,"Each control shows what it checks, what was observed and its threshold."],[18.4,85.9,"Graph integrity by relationship type."]],
 "an-gp":[[35,13.5,"The quarter in one sentence: 28 funds, $19.67bn NAV, $10.46bn dry powder."],[18.4,22.8,"Six headline figures, each with its definition and its own explanation."],[18.4,43.7,"What needs attention, ranked by materiality: 12 covenant breaches first."],[70,42.8,"Every fund's TVPI quartile against its vintage peers."],[78.6,18.5,"Board pack and capital calls start from the same governed numbers."]],
 "an-loan":[[18.4,20.5,"Watchlist status, seniority, sector and fund at a glance."],[58.6,24.2,"Net leverage 11.69x and interest cover 0.79x, each against its covenant."],[58.7,38,"Interest cover against the 1.00x minimum, quarter by quarter."],[58.7,72.3,"Direction-aware headroom for every covenant, with a 10% early-warning line."]],
 "an-cc":[[54.3,10.9,"Four steps: prepared, approved, published, acknowledged. Who and when is recorded."],[54.3,26,"Blocked: the preparer cannot approve their own batch."],[54.3,50,"Allocation across 19 LPs by commitment, with unfunded before and after."],[74.2,92.8,"The approval itself is refused by the server, with the reason."]],
 "an-lp":[[48.6,3.4,"Dana sees only Delacroix Capital: enforced in the data, not just the screen."],[18.4,22.8,"NAV, TVPI, IRR, DPI, public-market comparison and unfunded, each explainable."],[18.4,43.7,"What matters this quarter, in plain English, with links to evidence."],[72.7,42.8,"The next 90 days of cash: expected calls and distributions."],[18.4,93.6,"Every fund, in its own currency, sortable."]]};
for(const [id,pts] of Object.entries(CO)){const f=$(id);if(!f)continue;
 f.insertAdjacentHTML("beforeend",pts.map(([x,y],i)=>`<span class="mk" style="left:${x}%;top:${y}%">${i+1}</span>`).join(""));
 const ol=document.querySelector(`ol.callouts[data-for="${id}"]`);if(ol)ol.innerHTML=pts.map(p=>`<li>${esc(p[2])}</li>`).join("");}
}

/* ---------- workflow ---------- */
$("wf").innerHTML=[["JO","Prepared","James allocates €2.5m across 19 LPs",""],["JO","Approve?","James tries to approve his own batch","x"],["MC","Approved","Maria, a second person, approves",""],["","Published","Notices go to all 19 LPs",""],["LP","Acknowledged","Each LP confirms receipt",""]]
 .map(([a,t,b,x])=>`<div class="ws${x?" blk":""}"><span class="av${x?" x":""}">${esc(a||"✉")}</span><b>${esc(t)}</b><span class="muted">${esc(b)}</span>${x?'<em>Blocked by four-eyes control</em>':""}</div>`).join("")+`<p class="small" style="flex-basis:100%">Every step lands in an insert-only audit log.</p>`;

/* ---------- charts ---------- */
const charts=[];
function chart(id,draw){const s=$(id);if(!s)return;charts.push([s,draw]);}
function axisY(s,w,h,pad,lo,hi,ticks,fmt){let o="";for(const t of ticks){const y=pad.t+(1-(t-lo)/(hi-lo))*(h-pad.t-pad.b);o+=`<line x1="${pad.l}" x2="${w-pad.r}" y1="${y}" y2="${y}" class="gl"/><text x="${pad.l-8}" y="${y+4}" class="ax" text-anchor="end">${fmt(t)}</text>`;}return o;}
function lineChart(s,rows,key,cov,covLabel,lo,hi,ticks,fmt,title,breachBelow){
 const w=s.clientWidth||700,h=260,p={l:52,r:16,t:30,b:28};s.setAttribute("viewBox",`0 0 ${w} ${h}`);s.setAttribute("height",h);
 const X=i=>p.l+i/(rows.length-1)*(w-p.l-p.r),Y=v=>p.t+(1-(v-lo)/(hi-lo))*(h-p.t-p.b);
 let o=`<text x="${p.l}" y="16" class="ct">${esc(title)}</text>`+axisY(s,w,h,p,lo,hi,ticks,fmt);
 if(cov!=null){const yc=Y(cov);const area=rows.map((r,i)=>[X(i),Y(r[key])]);
  if(breachBelow){o+=`<path d="M${area.map(([x,y])=>`${x} ${Math.max(y,yc)}`).join(" L")} L${X(rows.length-1)} ${yc} L${X(0)} ${yc}Z" class="breach"/>`;}
  o+=`<line x1="${p.l}" x2="${w-p.r}" y1="${yc}" y2="${yc}" class="cov"/><text x="${w-p.r}" y="${yc-6}" class="cl" text-anchor="end">${esc(covLabel)}</text>`;}
 o+=`<path d="M${rows.map((r,i)=>`${X(i)} ${Y(r[key])}`).join(" L")}" class="ln"/>`;
 rows.forEach((r,i)=>{if(i%4===0&&String(r[0]).endsWith("03-31"))o+=`<text x="${X(i)}" y="${h-8}" class="ax" text-anchor="middle">${String(r[0]).slice(0,4)}</text>`;});
 const last=rows[rows.length-1];o+=`<circle cx="${X(rows.length-1)}" cy="${Y(last[key])}" r="5" class="end"/><text x="${X(rows.length-1)-8}" y="${Y(last[key])-10}" class="cv" text-anchor="end">${fmt(last[key])}</text>`;
 s.innerHTML=o;}
chart("icr",s=>lineChart(s,D.loan,1,1.0,"Covenant minimum 1.00x",0.6,1.8,[0.6,1.0,1.4,1.8],v=>v.toFixed(2)+"x","Interest coverage (LTM EBITDA / interest)",true));
chart("lev",s=>lineChart(s,D.loan,2,14.99,"Covenant maximum 14.99x",4,16,[4,8,12,16],v=>v.toFixed(1)+"x","Net leverage (net debt / LTM EBITDA)",false));
chart("tv",s=>lineChart(s,D.hist,4,1.0,"1.0x: money back",0.6,2.0,[0.6,1.0,1.4,1.8],v=>v.toFixed(2)+"x","Programme TVPI by quarter",false));
chart("cf",s=>{const w=s.clientWidth||700,h=280,p={l:52,r:16,t:30,b:30};s.setAttribute("viewBox",`0 0 ${w} ${h}`);s.setAttribute("height",h);
 const rows=D.flows,mx=12,mid=p.t+(h-p.t-p.b)/2,sc=(h-p.t-p.b)/2/mx,bw=(w-p.l-p.r)/rows.length;
 let o=`<text x="${p.l}" y="16" class="ct">Cash flows by year, $m</text>`;
 for(const t of [-12,-6,0,6,12]){const y=mid-t*sc;o+=`<line x1="${p.l}" x2="${w-p.r}" y1="${y}" y2="${y}" class="gl"/><text x="${p.l-8}" y="${y+4}" class="ax" text-anchor="end">${Math.abs(t)}</text>`;}
 rows.forEach(([y,c,d],i)=>{const x=p.l+i*bw+bw*0.18,bwi=bw*0.64;o+=`<rect x="${x}" y="${mid-d*sc}" width="${bwi}" height="${d*sc}" class="rd"><title>${y}: distributions $${d}m</title></rect><rect x="${x}" y="${mid}" width="${bwi}" height="${c*sc}" class="bk"><title>${y}: contributions $${c}m</title></rect>`;if(i%2===0||bw>40)o+=`<text x="${x+bwi/2}" y="${h-8}" class="ax" text-anchor="middle">${y}</text>`;});
 s.innerHTML=o;});
function drawAll(){for(const [s,d] of charts)d(s);}
const cro=new ResizeObserver(drawAll);charts.forEach(([s])=>cro.observe(s));drawAll();

$("trace").innerHTML=[["20.84%","net IRR on Dana's screen"],["XIRR","the rate that balances every dated flow, ACT/365"],["404 flows","contributions and distributions, plus NAV $18.5m"],["5 funds","her positions, converted to USD"],["7 feeds","cash flows, statements, commitments, FX, indices"],["682 files","the quarter's raw delivery"]]
 .map(([a,b],i)=>`<div><b class="${i===0?"r":""}">${esc(a)}</b><span>${esc(b)}</span></div>`).join('<i aria-hidden="true">&larr;</i>');

/* ---------- PME bars ---------- */
{
const s=$("pme");const x0=230,W=700,mx=100,bw=v=>v/mx*W;
s.innerHTML=`<text x="0" y="70" class="ct">Her contributions, grown at the index</text><rect x="${x0}" y="48" width="${bw(66.70)}" height="40" class="gy"/><text x="${x0+bw(66.70)+8}" y="74" class="cv">$66.7m</text>
<text x="0" y="170" class="ct">Dana's programme</text><rect x="${x0}" y="148" width="${bw(76.38)}" height="40" class="bk"/><rect x="${x0+bw(76.38)}" y="148" width="${bw(18.54)}" height="40" class="rd"/><text x="${x0+bw(94.92)+8}" y="174" class="cv">$94.9m</text>
<text x="${x0+bw(76.38)/2}" y="210" class="cs" text-anchor="middle">$76.4m distributions, grown at the index</text><text x="${x0+bw(76.38)+bw(18.54)/2}" y="210" class="cs" text-anchor="middle">$18.5m NAV</text>
<text x="0" y="265" class="big2">94.9 ÷ 66.7 = 1.42x</text><text x="330" y="265" class="cs">Kaplan–Schoar PME against GLOBAL_EQUITY_TR, 30 September 2026</text>`;
}

/* ---------- knowledge graph ---------- */
{
const s=$("kg");const F=D.funds;
const CO=[["Glacierpeak Analytics",3.52],["Lumenhaven Beauty",2.79],["Deltawell Compliance Group",1.96],["Meridianfield Medical",1.50],["Vertexbridge Flow Controls",1.31],["Cedarmark Software",1.25]];
let e="",n="";
const lp=[90,210];
F.forEach((f,i)=>{const y=40+i*82,x=400;e+=`<path d="M${lp[0]+70} ${lp[1]} C 280 ${lp[1]}, 280 ${y+22}, ${x} ${y+22}" class="ke"/>`;
 const live=f[3]>0;n+=`<rect x="${x}" y="${y}" width="230" height="44" class="kn ${live?"":"done"}"/><text x="${x+12}" y="${y+19}" class="kt">${esc(f[1].replace("Halcyon Crest ",""))}</text><text x="${x+12}" y="${y+36}" class="ks">${live?"NAV $"+(f[3]/1e6).toFixed(1)+"m":"realised"} · TVPI ${Number(f[4]).toFixed(2)}x</text>`;
 if(f[0]==="F017"){CO.forEach(([c,v],j)=>{const cy=20+j*66,cx=760;e+=`<path d="M${x+230} ${y+22} C 700 ${y+22}, 700 ${cy+20}, ${cx} ${cy+20}" class="ke r"/>`;n+=`<rect x="${cx}" y="${cy}" width="230" height="40" class="kn co"/><text x="${cx+12}" y="${cy+18}" class="kt">${esc(c)}</text><text x="${cx+12}" y="${cy+34}" class="ks">Dana's share $${v.toFixed(2)}m</text>`;});}});
n+=`<circle cx="${lp[0]}" cy="${lp[1]}" r="70" class="kl"/><text x="${lp[0]}" y="${lp[1]-4}" class="klt" text-anchor="middle">Delacroix</text><text x="${lp[0]}" y="${lp[1]+16}" class="klt" text-anchor="middle">Capital</text><text x="${lp[0]}" y="${lp[1]+36}" class="kls" text-anchor="middle">LP001</text>
<text x="275" y="${lp[1]-30}" class="ks">commits to</text><text x="650" y="14" class="ks">largest 6 of 11 holdings · her share of the fund 1.21%</text>`;
s.innerHTML=e+n;
$("sect").innerHTML=`<h3 style="margin-top:18px">Look-through by sector</h3>`+[["Technology",5.5,28],["Consumer",4.9,25],["Business services",4.1,20],["Financial services",2.2,11],["Healthcare",1.7,9],["Industrials",1.5,8]]
 .map(([k,v,p],i)=>`<div class="bar"><span>${esc(k)}</span><i class="${i===0?"r":""}" style="width:${p/28*100}%"></i><b>$${v}m</b></div>`).join("");
}

/* ---------- every seat ---------- */
{
const CH=["Data arrives","One language","Proven","GP Monday","Capital call","LP portal","The board"];
const P=[["GP","CEO / managing partner","Are we winning, and can I defend every number to LPs and regulators?",[3,4,7]],
 ["GP","Chief financial officer","Do the administrator, fund accounting and our reports tie out?",[1,2,3]],
 ["GP","Chief operating officer","Can we close the quarter faster, with fewer people and no surprises?",[1,3,4,5]],
 ["GP","CIO and deal partners","Which deals are creating value, and are we beating public markets?",[4,7]],
 ["GP","Head of private credit","Which loans are drifting towards a covenant, and what is the expected loss?",[4]],
 ["GP","Chief risk officer","Where are the breaches, the downgrades and the concentrations?",[3,4]],
 ["GP","Head of investor relations","Can I answer any LP question the same day, with evidence?",[5,6,7]],
 ["GP","Fund controller","Are calls and distributions right, approved and audited?",[1,5]],
 ["GP","Chief compliance officer","Who saw what, who approved what, and can we prove it?",[5,6]],
 ["GP","CTO / chief data officer","Will the next fund, administrator or acquisition need a rebuild?",[1,2,3]],
 ["LP","LP CIO / investment committee","Is the manager beating public markets, on a basis I can check?",[6,7]],
 ["LP","LP analyst / operations","Does my statement reconcile, and when is the next call?",[6]]];
const th=CH.map((c,i)=>`<th scope="col"><a href="#ch${i+1}"><span>${i+1}</span>${esc(c)}</a></th>`).join("");
$("seats").innerHTML=`<table class="seats"><thead><tr><th scope="col">Seat</th><th scope="col">The question they bring</th>${th}</tr></thead><tbody>${P.map(([s,r,q,cs])=>`<tr><th scope="row"><span class="side ${s==="LP"?"lp":""}">${s}</span>${esc(r)}</th><td>${esc(q)}</td>${CH.map((_,i)=>cs.includes(i+1)?`<td class="dt"><a href="#ch${i+1}" aria-label="Answered in chapter ${i+1}, ${esc(CH[i])}"><i></i></a></td>`:`<td class="dt"><b aria-hidden="true"></b></td>`).join("")}</tr>`).join("")}</tbody></table>`;
}
}
