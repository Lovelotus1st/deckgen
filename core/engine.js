const DECK=/*DECK*/null;
const PRESETS={};
const ICONS={spark:'M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2z',doc:'M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h6',tool:'M14 6a4 4 0 0 0 5 5l-9 9a2 2 0 0 1-3-3l9-9a4 4 0 0 1-2-2z',db:'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',loop:'M20 12a8 8 0 1 1-3-6.2M20 4v5h-5',shield:'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',search:'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5',lock:'M6 11V8a6 6 0 0 1 12 0v3M5 11h14v10H5z',alert:'M12 3L2 20h20zM12 10v4M12 17v.5',bot:'M12 3v3M5 8h14a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2zM9 13v1M15 13v1M9 17h6'};
const esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const col=c=>`var(--${c||'cyan'})`;
const rich=s=>esc(s).replace(/\[([^\]|]+)\|(\w+)\]/g,(_,t,c)=>`<span style="color:${col(c)}">${t}</span>`).replace(/\n/g,'<br>');
const ic=(n,z=1)=>ICONS[n]?`<svg class="ic" viewBox="0 0 24 24" style="width:${z}em;height:${z}em"><path d="${ICONS[n]}"/></svg>`:`<i class="em">${esc(n||'')}</i>`;
const hl=s=>esc(s).replace(/(#.*$|\/\/.*$)|("[^"]*"|'[^']*')|\b(def|return|if|not|while|True|False|None|import|from|for|in|const|let|function|await|async|class)\b|\b([A-Za-z_]\w*)(?=\()/gm,(m,c,q,k,f)=>c?`<i class="c">${m}</i>`:q?`<i class="s">${m}</i>`:k?`<i class="k">${m}</i>`:`<i class="f">${f}</i>`);
const st=i=>typeof i=='string'?{text:i}:i;
const norm=i=>typeof i=='string'?{text:i}:i;
const dr=r=>` data-ref="${esc(r)}"`;
const B={
text:(b,r)=>`<p class="st ${b.muted?'':'t'}"${dr(r)} style="font-size:${b.size||40}px">${rich(b.text)}</p>`,
cards:(b,r)=>`<div class="grid"${dr(r)} style="--n:${b.cols||b.items.length}">${b.items.map((i,j)=>`<div class="card st"${dr(i.ref||r+'.'+j)} style="--c:${col(i.color)}">${i.icon?`<div class="ib">${ic(i.icon)}</div>`:''}<h3>${rich(i.title)}</h3>${i.text?`<p>${rich(i.text)}</p>`:''}</div>`).join('')}</div>`,
chain:(b,r)=>`<div class="chain"${dr(r)}>${b.items.map((i,j)=>`<div class="lk st ${i.status||''}"${dr(i.ref||r+'.'+j)}>${i.icon?`<div class="big">${ic(i.icon,1.2)}</div>`:''}${rich(i.text)}</div>`).join('')}</div>`,
chips:(b,r)=>`<div class="chips"${dr(r)}>${b.items.map((i,j)=>{i=norm(i);return`<span class="chip st ${i.status||''}"${dr(i.ref||r+'.'+j)}>${rich(i.text)}</span>`}).join('')}</div>`,
compare:(b,r)=>`<div class="grid"${dr(r)} style="--n:${b.columns.length}">${b.columns.map((c,j)=>`<div class="card st"${dr(c.ref||r+'.'+j)} style="--c:${col(c.color)}"><h3 class="row">${ic(c.icon)}${rich(c.title)}</h3><p>${rich(c.subtitle||'')}</p>${(c.steps||[]).map((x,n)=>{x=norm(x);return`${n?'<div class="ar">↓</div>':''}<div class="n ${x.key?'k':''}">${rich(x.text)}</div>`}).join('')}</div>`).join('')}</div>`,
chat:(b,r)=>`<div class="chat"${dr(r)}>${b.messages.map((m,j)=>`<div class="bub st ${m.from=='user'?'u':'a'}"${dr(m.ref||r+'.'+j)}>${rich(m.text)}</div>`).join('')}</div>`,
stat:(b,r)=>`<div class="stat st"${dr(r)} style="--c:${col(b.color||'amber')}"><b>${rich(b.value)}</b><span>${rich(b.label||'')}</span></div>`,
code:(b,r)=>`<div class="ide st"${dr(r)}><div class="bar"><i></i><i></i><i></i><span>${esc(b.title||'')}</span></div><div class="tabs">${(b.tabs||[b.file]).filter(Boolean).map((t,j)=>`<span class="${t==b.file||(!b.file&&!j)?'act':''}">${esc(t)}</span>`).join('')}</div><pre>${hl(b.code)}</pre>${b.terminal?`<div class="term">${b.terminal.map((l,j)=>`<div class="st"${dr(r+'.'+j)}>${rich(l)}</div>`).join('')}</div>`:''}</div>`,
hub:(b,r)=>{const n=b.nodes.length,P=i=>{const a=-Math.PI/2+i*2*Math.PI/n;return[50+(b.rx||40)*Math.cos(a),50+(b.ry||40)*Math.sin(a)]};
 return`<div class="hub"${dr(r)}><svg viewBox="0 0 100 100" preserveAspectRatio="none">${b.nodes.map((_,i)=>`<line x1="50" y1="50" x2="${P(i)[0]}" y2="${P(i)[1]}"/>`).join('')}</svg><div class="hn mid st"${dr(b.center.ref||r+'.center')} style="left:50%;top:50%">${ic(b.center.icon)}${rich(b.center.title)}<small>${rich(b.center.text||'')}</small></div>${b.nodes.map((x,i)=>`<div class="hn st"${dr(x.ref||r+'.'+i)} style="left:${P(i)[0]}%;top:${P(i)[1]}%">${ic(x.icon)} ${rich(x.title)}<small>${rich(x.text||'')}</small></div>`).join('')}</div>`},
diagram:(b,r,portrait=false)=>{const N=b.nodes,E=b.edges||[],id=Object.fromEntries(N.map(n=>[n.id,n])),W=280,H=120,V=b.direction=='TB'||portrait;N.forEach(n=>n.l=0);
 for(let q=0;q<N.length;q++)E.forEach(([a,c])=>{if(id[c].l<id[a].l+1&&id[a].l<N.length)id[c].l=id[a].l+1});
 const by={};N.forEach(n=>(by[n.l]??=[]).push(n));const Ls=Object.keys(by).map(Number).sort((a,c)=>a-c),mk=Math.max(...Ls.map(l=>by[l].length));
 Ls.forEach(l=>by[l].forEach((n,k)=>{const o=k+(mk-by[l].length)/2;n.x=V?o*(W+60):l*(W+130);n.y=V?l*(H+90):o*(H+40)}));
 const vw=Math.max(...N.map(n=>n.x))+W,vh=Math.max(...N.map(n=>n.y))+H;
 const edge=([a,c,t])=>{a=id[a];c=id[c];const x1=V?a.x+W/2:a.x+W,y1=V?a.y+H:a.y+H/2,x2=V?c.x+W/2:c.x,y2=V?c.y:c.y+H/2,d=60;
  const p=V?`M${x1} ${y1}C${x1} ${y1+d} ${x2} ${y2-d} ${x2} ${y2}`:`M${x1} ${y1}C${x1+d} ${y1} ${x2-d} ${y2} ${x2} ${y2}`;
  return`<path class="ed" d="${p}" marker-end="url(#ah)"/>${t?`<text x="${(x1+x2)/2}" y="${(y1+y2)/2-12}" text-anchor="middle">${esc(t)}</text>`:''}`};
 const node=n=>`<foreignObject x="${n.x}" y="${n.y}" width="${W}" height="${H}"><div xmlns="http://www.w3.org/1999/xhtml" class="dn" style="--c:${col(n.color)}">${n.icon?ic(n.icon,1):''}<div><b>${rich(n.label)}</b>${n.sub?`<small>${rich(n.sub)}</small>`:''}</div></div></foreignObject>`;
 return`<svg class="dg"${dr(r)} viewBox="-6 -6 ${vw+12} ${vh+12}"><defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" fill="#8e9acb"/></marker></defs>${Ls.map(l=>`<g class="st"${dr(r+'.'+l)}>${E.filter(e=>id[e[1]].l==l).map(edge).join('')}${by[l].map(node).join('')}</g>`).join('')}</svg>`}};
const slideHTML=(s,portrait=false)=>{let n=0;const bl=a=>(a||[]).map(b=>{const k=n++;return B[b.type]?B[b.type](b,b.ref||'b'+k,portrait):`<p>Unknown block: ${esc(b.type)}</p>`}).join('');
 const body=s.layout=='split'?`<div class="split"><div class="col">${bl(s.left)}</div><div class="col">${bl(s.right)}</div></div>${bl(s.blocks)}`:bl(s.blocks);
 return`<section class="s ${s.layout=='center'?'ctr':''}" id="${esc(s.id||'')}">${s.hero?`<div class="hero"${dr('hero')}><span class="he">${ic(s.hero.icon,1)}</span><span class="hc">${rich(s.hero.caption||'')}</span></div>`:''}${s.kicker?`<div class="k">${rich(s.kicker)}</div>`:''}${s.title?`<h1 class="st"${dr('title')}>${rich(s.title)}</h1>`:''}${body}</section>`};
/* ---- steps & timeline ---- */
const refEls=(root,ref)=>[...root.querySelectorAll('[data-ref="'+String(ref).replace(/["\\]/g,'\\$&')+'"]')];
const stEls=(root,ref)=>refEls(root,ref).flatMap(e=>e.classList.contains('st')?[e]:[...e.querySelectorAll('.st')]);
function buildSteps(d,S,warn){const TL={};(d.timeline||[]).forEach(t=>{const k=typeof t.slide=='number'?t.slide:d.slides.findIndex(s=>s.id===t.slide);k<0||!S[k]?warn.push('timeline: unknown slide "'+t.slide+'"'):TL[k]=t.steps||[]});
 return S.map((el,i)=>{const all=[...el.querySelectorAll('.st')],hero=!!el.querySelector('.hero'),tag=d.slides[i].id||i;let steps;
  if(TL[i]&&TL[i].length){steps=TL[i].map(x=>({voice:x.voice||'',voice_id:x.voice_id,language_code:x.language_code,subtitle:x.subtitle,hold:x.hold,show:x.show==='all'?['all']:[].concat(x.show||[])}));const seen=new Set();
   steps.forEach((x,n)=>x.show.forEach(r=>{if(r=='all')return all.forEach(e=>seen.add(e));if(r=='hero')return hero||warn.push(`slide "${tag}" step ${n}: no hero`);const g=stEls(el,r);if(!refEls(el,r).length)warn.push(`slide "${tag}" step ${n}: unknown ref "${r}"`);g.forEach(e=>seen.add(e))}));
   const rest=all.filter(e=>!seen.has(e));if(rest.length){steps[steps.length-1].show.push('all');warn.push(`slide "${tag}": ${rest.length} element(s) never shown, added to the last step`)}}
  else steps=[{show:hero?['hero']:[],voice:'',implicit:1},...all.map(e=>({show:[e.dataset.ref],voice:'',implicit:1}))];
  return steps})}
function start(d){const cfg=d.settings||{},th={...(PRESETS[cfg.palette||cfg.theme]||{}),...(cfg.colors||{})};for(const k in th)document.documentElement.style.setProperty('--'+k,th[k]);
 const format=cfg.format||'16:9',portrait=format==='9:16';
 document.body.classList.toggle('format-9x16',portrait);
 document.title=d.title||'Deck';const stage=document.getElementById('stage');stage.innerHTML=d.slides.map(s=>slideHTML(s,portrait)).join('');
 const S=[...stage.querySelectorAll('section.s')],warn=[],STEPS=buildSteps(d,S,warn);let cur=[0,0],timer=null,ready=0;
 const apply=(i,j)=>{i=Math.max(0,Math.min(S.length-1,i|0));const A=STEPS[i];j=j==='last'?A.length-1:Math.max(0,Math.min(A.length-1,j|0));const el=S[i],on=new Set();let hero=false;
  A.slice(0,j+1).forEach((x,n)=>x.show.forEach(r=>{if(r=='hero'){if(n==j)hero=true}else(r=='all'?[...el.querySelectorAll('.st')]:stEls(el,r)).forEach(e=>on.add(e))}));
  if(!ready||i!==cur[0]){S.forEach((s,n)=>s.classList.toggle('on',n==i));el.querySelectorAll('.st').forEach(e=>e.classList.remove('on'));void el.offsetHeight;ready=1}
  S.forEach((s,n)=>s.classList.toggle('on',n==i));el.classList.toggle('hv',hero&&!!el.querySelector('.hero'));el.querySelectorAll('.st').forEach(e=>e.classList.toggle('on',on.has(e)));cur=[i,j];try{history.replaceState(null,'','#'+(i+1))}catch(e){}};
const plan=()=>S.flatMap((el,i)=>STEPS[i].map((x,j)=>({x,j})).filter(o=>!(o.x.implicit&&!o.x.show.length&&STEPS[i].length>1)).map(({x,j})=>({slide:d.slides[i].id||String(i),slideIndex:i,step:j,voice:x.voice,voice_id:x.voice_id,language_code:x.language_code,subtitle:x.subtitle,hold:x.hold??null,show:x.show})));
 window.deck={slideCount:S.length,stepCount:i=>STEPS[i].length,showSlide:(i,j=0)=>apply(i,j),showStep:apply,plan,warnings:warn,current:()=>cur.slice(),setInstant:v=>document.body.classList.toggle('noanim',!!v),settings:cfg};
 const inf=a=>a.effect.getComputedTiming().iterations===Infinity,end=a=>a.effect.getComputedTiming().endTime;
 window.deck.motion={A:[],begin(){void document.body.offsetHeight;this.A=document.getAnimations();this.A.forEach(a=>a.pause());return Math.max(0,...this.A.filter(a=>!inf(a)).map(end))},seek(ts,tg){this.A.forEach(a=>{a.currentTime=inf(a)?tg:Math.min(ts,end(a))})}};
 window.showSlide=window.deck.showSlide;window.showStep=window.deck.showStep;
 const stop=()=>{clearInterval(timer);timer=null},play=()=>{stop();timer=setInterval(next,cfg.autoplay||2500)};
 const next=()=>{const[i,j]=cur;j<STEPS[i].length-1?apply(i,j+1):i<S.length-1?apply(i+1,0):stop()},prev=()=>{const[i,j]=cur;j>0?apply(i,j-1):i>0&&apply(i-1,'last')};
 const fit=()=>{const width=portrait?1080:1920,height=portrait?1920:1080;stage.style.width=width+'px';stage.style.height=height+'px';const z=Math.min(innerWidth/width,innerHeight/height);stage.style.transform=`translate(${(innerWidth-width*z)/2}px,${(innerHeight-height*z)/2}px) scale(${z})`};
 addEventListener('resize',fit);fit();
 addEventListener('keydown',e=>{if(['ArrowRight','ArrowDown',' ','Enter','PageDown'].includes(e.key)){e.preventDefault();next()}else if(['ArrowLeft','ArrowUp','PageUp'].includes(e.key)){e.preventDefault();prev()}else if(e.key=='p')timer?stop():play();else if(e.key=='f')document.documentElement.requestFullscreen?.()});
 addEventListener('click',e=>e.clientX<innerWidth*.12?prev():next());
 const previewValue=new URLSearchParams(location.search).get('preview'),previewParts=previewValue&&previewValue.split(',').map(Number),preview=previewParts&&previewParts.length===2&&previewParts.every(Number.isInteger)&&previewParts[0]>=0&&previewParts[0]<S.length&&previewParts[1]>=0&&previewParts[1]<STEPS[previewParts[0]].length?previewParts:null;
 const start=preview||[(parseInt(location.hash.slice(1))||1)-1,0];if(preview)document.body.classList.add('noanim');warn.forEach(w=>console.warn('[deck] '+w));apply(start[0],start[1]);if(cfg.autoplay&&!preview)play()}
if(DECK)start(DECK);else{document.body.insertAdjacentHTML('beforeend','<label id="pick">Drop or choose a deck.json <input type="file" accept=".json"></label>');
 document.querySelector('#pick input').onchange=async e=>{const t=await e.target.files[0].text();document.getElementById('pick').remove();start(JSON.parse(t))}}
