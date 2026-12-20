window.installPresentation=dialog=>{
 const $=id=>document.getElementById(id),voice=window.officeVoice;
 const set=dialog.querySelector('.set'),board=$('display'),nav=$('slideNav');
 const actor=$('stage')||$('portrait'),home=actor.parentNode,anchor=actor.nextSibling;
 dialog.classList.toggle('kuiStanding',!!window.standingPresenter);
 const name=window.portraitName||'Codex';
 const male=window.officeCast.find(row=>row[0]===window.officeActor)?.[3]==='male';
 const example={sample:true,title:officeText('双层 Agent 如何协作'),
  steps:[officeText('老板'),officeText('上层 Agent'),officeText('确认派发'),officeText('调度服务'),officeText('下层 Agent'),officeText('工作记录')],
  subtitles:[officeText('提出需求'),officeText('对话与起草'),officeText('核对任务'),'Command Hub',officeText('Codex 或 Agy'),officeText('进度与汇报')],
  notes:[officeText('举个例子。老板问，登录接口为什么会超时？我们从这个问题开始。'),
   officeText('上层负责和你交流。如果已有的汇报不能解释原因，它会起草一项排查任务。'),
   officeText('你核对项目、执行会话和任务内容。确认之后，这份草稿才会交给后台。'),
   officeText('调度服务把任务交给选定的开发工具。收到任务和完成任务是两个不同的状态。'),
   officeText('下层在项目里检查代码和日志。这时你可以随时打断我的汇报，后台工作会继续。'),
   officeText('执行结果和待审批事项保存在工作记录中。下次你问我错过了什么，我就能根据这些记录复盘。')],
  links:['1>2','2>3','3>4','4>5','5>6','6>1']};
 const el=(tag,text,cls)=>{const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n};
 set.insertAdjacentHTML('afterbegin','<div id="presenter"></div>');
 dialog.insertAdjacentHTML('beforeend',`
  <div id="briefCaption"><b></b><span></span></div>
  <form id="inquiry" hidden><input aria-label="${officeText('追问内容')}" placeholder="${officeText('围绕当前画面提问…')}" autocomplete="off" maxlength="600"><button>${officeText('发送')}</button>
  <button type="button" id="talkSlide">${officeText('开麦')}</button><small>${officeText('提问和当前画面文字将发往百炼，可能产生费用')}</small></form>`);
 nav.innerHTML=`<button id="priorSlide" aria-label="${officeText('上一步')}">‹</button><span></span><button id="nextSlide" aria-label="${officeText('下一步')}">›</button><button id="readSlide">${officeText('开始讲解')}</button><button id="askSlide">${officeText('追问')}</button><button id="rewindSlide">${officeText('从头')}</button>`;
 const workStatus=el('small','','meetingWork');
 dialog.append(workStatus);
 const form=$('inquiry'),input=form.querySelector('input'),caption=$('briefCaption');
 let openedMic=false;
 let materials;
 let deck,parts=[],links=[],at=0,playing=false,asking=false,active=false,run=0;
 let ctx,source,analyser,cue=-Infinity,cache=new Map(),request,phase='idle';
 const localPose=s=>{voice.pose(s);dialog.dataset.pose=s};
 function say(text,who=window.portraitName||name){
  caption.firstChild.textContent=who;
  caption.lastChild.textContent=text.length>108?text.slice(0,107)+'…':text;
 }
 function point(){
  cue=performance.now();
  if(window.officeTeam&&!window.standingPresenter)return;
  if(actor.id==='portrait'&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
   if(window.standingPresenter){
    actor.animate([{rotate:'0deg'},{rotate:'1.3deg',offset:.37},{rotate:'-.3deg',offset:.75},{rotate:'0deg'}],{duration:1450,easing:'ease-in-out'});
    return;
   }
   actor.animate([{transform:'translateX(-50%)'},{transform:'translateX(-49.7%) rotate(1.3deg) scale(1.015)'},{transform:'translateX(-50%)'}],{duration:1350});
  }
 }
 function controls(){
  $('priorSlide').disabled=!at;$('nextSlide').disabled=at===parts.length-1;
  nav.querySelector('span').textContent=(at+1)+' / '+parts.length;
  $('readSlide').textContent=playing?officeText('暂停讲解'):asking?officeText('继续讲解'):phase==='end'?officeText('再听一遍'):phase==='paused'?officeText('继续讲解'):officeText('开始讲解');
  $('askSlide').textContent=asking?officeText('收起追问'):officeText('追问');form.hidden=!asking;
  $('talkSlide').textContent=voice.microphone?officeText('关麦'):officeText('开麦');
  $('stopSpeech').hidden=!voice.active;
  dialog.dataset.playing=String(playing);
 }
 function context(){
  return [deck.title,officeText('当前节点：')+parts[at].label,parts[at].note,
    officeText('图中节点：')+parts.filter(p=>!p.article).map(p=>p.label).join(officeText('、')),officeText('连接：')+links.map(l=>l.join('>')).join(officeText('，'))].join('\n').slice(0,1250);
 }
 function drawProject(){
  const rows=deck.project,row=rows[at-1];
  const header=el('div','','slideTop');
  header.append(el('small','LALO   /   '+officeText('项目进度')+'     ·     '+deck.clock+' '+officeText('更新')),
   el('h2',row?row.name+'　·　'+row.state:officeText('团队概览')));
  const box=el('div','','projectBoard');
  if(!row){
   box.append(el('p',deck.summary));
   rows.forEach((r,i)=>{
    const line=el('button','','projectRow');line.dataset.status=r.status;
    line.append(el('strong',r.name),el('b',r.state),el('span',r.task||r.progress));
    line.onclick=()=>go(i+1);box.append(line);
   });
  }else{
   box.append(el('small',row.status==='completed'?officeText('最近任务'):officeText('当前任务')),
    el('p',row.task||officeText('暂无已记录的任务描述')),el('small',row.pending.length?officeText('等待你的决定'):officeText('最新进展')),el('p',row.progress));
   if(row.pending.length){
    const call=el('button',officeText('召见{0}，查看审批 ↗',row.name),'projectSummon');
    call.onclick=()=>window.officeGame.byTarget(row.target);box.append(call);
   }
  }
  board.append(header,box);
 }
 function draw(){
  board.replaceChildren();
  const part=parts[at];
  if(deck.project){drawProject();say(part.note);point();controls();return}
  const top=el('div','','slideTop');
  top.append(el('small',deck.sample?officeText('架构讲解  /  示例'):deck.chat?officeText('现场讲解'):officeText('工作汇报')),el('h2',deck.title));
  if(part.page){
   top.firstChild.textContent=[deck.title,deck.source,deck.notice].filter(Boolean).join(' · ');
   top.lastChild.textContent=part.page.title;
  }
  board.append(top);
  if(part.page?.kind==='image')materials.image(part.page);
  else if(part.article){
   const text=el('article',part.note);board.append(text);
  }else{
   const offset=part.page?at-part.idx:Math.floor(at/6)*6;
   const shown=part.page?parts.slice(offset,offset+part.page.nodes.length):parts.filter(p=>!p.article).slice(offset,offset+6);
   const chart=el('div','','slideChart');board.append(chart);
   const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
   svg.setAttribute('viewBox','0 0 900 360');svg.setAttribute('preserveAspectRatio','none');
   svg.innerHTML='<defs>'+['#7196b7','#ffd08c'].map((c,i)=>'<marker id="officeTip'+i+'" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><polygon fill="'+c+'" stroke="none" points="0,0 8,4 0,8"/></marker>').join('')+'</defs>';
   chart.append(svg);
   const coords=shown.map((_,i)=>[shown.length<3?450+(i-(shown.length-1)/2)*360:[130,450,770,770,450,130][i],shown.length<4?180:i<3?83:277]);
   for(const [a,b] of links){
    const start=coords[a-1-offset],end=coords[b-1-offset];
    if(!start||!end||a===b)continue;
    const [x,y]=start,[u,v]=end,dx=u-x,dy=v-y;
    const hot=(b===at+1&&(!deck.sample||at!==0))||(deck.sample&&at===5&&a===6);
    const path=document.createElementNS(svg.namespaceURI,'path');
    const ratio=Math.min(123/Math.abs(dx),62/Math.abs(dy));
    let d='M'+(x+ratio*dx)+' '+(y+ratio*dy)+'L'+(u-ratio*dx)+' '+(v-ratio*dy);
    if(!dy&&Math.abs(dx)>400){
     const outer=y<180?5:355,sy=y<180?-55:55;
     d='M'+x+' '+(y+sy)+'V'+outer+'H'+u+'V'+(v+sy);
    }
    path.setAttribute('d',d);path.setAttribute('marker-end','url(#officeTip'+Number(hot)+')');
    if(hot)path.classList.add('lit');svg.append(path);
   }
   shown.forEach((p,i)=>{
    const b=el('button',p.label.length>22?p.label.slice(0,21)+'…':p.label);
    b.title=p.label;b.style.left=coords[i][0]/9+'%';b.style.top=coords[i][1]/3.6+'%';
    b.setAttribute('aria-current',String(offset+i===at));
    if(p.subtitle)b.append(el('small',p.subtitle));
    b.onclick=()=>go(offset+i);chart.append(b);
   });
  }
  say(part.note);point();controls();
 }
 function cancelAudio(){
  ++run;playing=false;analyser?.disconnect();analyser=null;
  if(source){source.onended=null;source.stop();source.disconnect();source=null}
  if(phase==='browser')window.speechSynthesis?.cancel();
  phase='paused';localPose('idle');
 }
 function pause(){
  cancelAudio();voice.interrupt();controls();
 }
 function getAudio(i){
  const text=parts[i].note;
  if(!cache.has(text)){
   if(cache.size>=4)cache.delete(cache.keys().next().value);
   const job=fetch('/work/narrate',{method:'POST',headers:{'Content-Type':'application/json','X-Office-Token':window.officeProtocol},
     body:JSON.stringify({text,male}),signal:request.signal})
    .then(r=>{if(!r.ok)throw Error();return r.arrayBuffer()}).then(buf=>ctx.decodeAudioData(buf)).catch(()=>null);
   cache.set(text,job);
  }
  return cache.get(text);
 }
 function exitQuestion(){
  asking=false;form.hidden=true;voice.context('');
  if(voice.microphone&&openedMic){voice.stop();openedMic=false}else voice.interrupt();
 }
 function go(i){
  if(dialog.dataset.preparing||i<0||i>=parts.length)return;
  const resume=playing;cancelAudio();exitQuestion();at=i;phase='idle';draw();
  if(resume)play();
 }
 async function play(){
  cancelAudio();exitQuestion();
  const ticket=run;
  if(!ctx)ctx=new AudioContext();
  ctx.resume().catch(()=>{});
  playing=true;phase='loading';localPose('think');controls();
  say(parts[at].note);$('readSlide').textContent=officeText('准备中 · 暂停');
  const buffer=await getAudio(at);
  if(ticket!==run||!active)return;
  const done=()=>{
   if(ticket!==run||!active)return;
   analyser=null;source=null;playing=false;localPose('idle');
   if(at+1<parts.length){at++;draw();play()}
   else{phase='end';controls()}
  };
  phase='reading';localPose('talk');point();controls();
  if(buffer){
   source=ctx.createBufferSource();source.buffer=buffer;
   analyser=ctx.createAnalyser();analyser.fftSize=1024;analyser.smoothingTimeConstant=.32;
   source.connect(analyser);analyser.connect(ctx.destination);
   source.onended=()=>{analyser.disconnect();done()};source.start();
   if(at+1<parts.length)getAudio(at+1);
  }else{
   const unavailable=()=>{if(ticket===run){cancelAudio();controls();say(officeText('本机没有可用的讲解音色，请检查系统语音或直接阅读大屏。'),officeText('提示'))}};
   if(!window.speechSynthesis){unavailable();return}
   phase='browser';const line=new SpeechSynthesisUtterance(parts[at].note);
   line.lang=document.documentElement.lang;line.onend=done;line.onerror=unavailable;window.speechSynthesis.speak(line);
  }
 }
 $('readSlide').onclick=()=>{if(playing)pause();else{if(phase==='end'){at=0;draw()}play()}};
 $('priorSlide').onclick=()=>go(at-1);$('nextSlide').onclick=()=>go(at+1);$('rewindSlide').onclick=()=>go(0);
 $('askSlide').onclick=()=>{
  if(asking){exitQuestion();say(parts[at].note);controls();return}
  pause();asking=true;controls();input.focus();say(officeText('可以打字或开麦提问。继续讲解会从当前节点开始。'),officeText('追问'));
 };
 form.onsubmit=e=>{e.preventDefault();const q=input.value.trim();if(!q)return;
  voice.ask(q,context());input.value='';controls()};
 $('talkSlide').onclick=()=>{if(voice.microphone)voice.stop();else{openedMic=true;voice.ask('',context())}controls()};
 function open(item,steps,flowLine){
  active=true;deck=item;request=new AbortController();at=0;phase='idle';asking=false;
  if(item.preparing){
   $('presenter').append(actor);input.value='';parts=[];links=[];
   materials=prepareMaterials({board,dialog,nav,brief:item.preparing,signal:request.signal,
    pause(){cancelAudio();exitQuestion();controls()},
    project(doc){
     deck=doc;parts=[];links=[];at=0;phase='idle';
     for(const page of doc.pages){
      if(page.kind==='flow'){
       const offset=parts.length;
       links.push(...page.edges.map(([a,b])=>[a+offset,b+offset]));
       page.nodes.forEach((label,idx)=>parts.push({page,label,idx,note:page.explanations[idx]}));
      }else parts.push({page,label:page.title,note:page.note,article:true});
     }
     draw();
    }});
   return;
  }
  parts=steps.map((label,i)=>({label,subtitle:item.subtitles?.[i],
   note:item.notes?.[i]||(officeText('第{0}步，{1}',i+1,label.slice(0,380)))}));
  links=(item.links||[]).map(s=>s.match(/^\s*(\d+)\s*(?:->|→|>)\s*(\d+)\s*$/)).filter(Boolean)
   .map(m=>[+m[1],+m[2]]).filter(([a,b])=>a!==b&&a>0&&b>0&&a<=steps.length&&b<=steps.length);
  if(!links.length&&!item.project)links=steps.slice(1).map((_,i)=>[i+1,i+2]);
  const detail=(item.detail||item.speech_text||item.action||'').replace(flowLine||'','').trim();
  if(!parts.length||detail&&!item.sample){
   let text=detail||item.title;
   while(text){
    let len=Math.min(175,text.length);
    if(text.length>len){const end=text.slice(0,len).search(/[。！？；\n][^。！？；\n]*$/);if(end>=70)len=end+1}
    parts.push({label:item.title,note:text.slice(0,len),article:true});text=text.slice(len);
   }
  }
  $('presenter').append(actor);input.value='';draw();
  if(voice.audible&&!item.chat)voice.interrupt();
  if(window.speechSynthesis?.speaking)$('quiet')?.click();
  if(item.project)play();
 }
 function close(){
  if(!active)return;
  active=false;cancelAudio();request.abort();cache.clear();voice.context('');
  if(openedMic&&voice.microphone)voice.stop();else if(voice.active)voice.interrupt();
  openedMic=false;
  home.insertBefore(actor,anchor);board.replaceChildren();form.hidden=true;
  if(ctx){ctx.close().catch(()=>{});ctx=null}
  materials=null;deck=null;parts=[];asking=false;
 }
 return {example,open,close,jump:delta=>go(at+delta),
  get active(){return active},get cue(){return cue},get analyser(){return analyser},
  get fallback(){return phase==='browser'&&playing},
  caption(text,who){if(active&&!playing)say(text,who)},
  status(mode){if(active){dialog.dataset.pose=mode;controls()}},
  update(team){
   const working=team.filter(a=>a.status==='running');
   const pending=team.filter(a=>a.status==='waiting_approval');
   workStatus.textContent=[working.length?officeText('后台执行中')+' · '+working.length:'',pending.length?officeText('待审批')+' · '+pending.length:''].filter(Boolean).join('　');
   workStatus.title=working.concat(pending).map(a=>a.name).join(officeText('、'));
  },
  interrupt(){if(active&&playing){cancelAudio();asking=true;controls()}}
 };
};
