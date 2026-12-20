window.installOfficeScenes=({call,refresh})=>{
 const $=id=>document.getElementById(id);
 const actor=window.officeActor;
 const name=window.portraitName||'Codex';
 const dialog=document.createElement('dialog');
 dialog.id='scene';
 dialog.setAttribute('aria-label',officeText('员工汇报'));
 dialog.innerHTML=`<div class="set"><div id="display"></div></div>
 <div id="sceneLabel" tabindex="-1" autofocus></div><button id="leaveScene">${officeText('返回办公室')}</button>
 <section id="question"><div class="headline"><b id="speaker"></b><strong id="prompt"></strong><button id="diagram">${officeText('看流程图 ↗')}</button></div>
 <div id="impact"></div><div id="answers"></div><div id="sceneError" role="alert"></div></section>
 <div id="slideNav"><button aria-label="${officeText('上一页')}">‹</button><span></span><button aria-label="${officeText('下一页')}">›</button></div>
 <button id="stopSpeech">${officeText('结束对话')}</button>`;
 document.body.append(dialog);
 // An older Office server may still be serving the shared scripts.
 if(!window.installPresentation){
  dialog.remove();
  return {add(){},update(){}};
 }
 const slides=window.officeSlides=window.installPresentation(dialog);
 const sample={sample:true,title:officeText('请求超时后，怎么处理？'),steps:[officeText('客户端'),officeText('网关'),officeText('服务')],options:[{key:'A',label:officeText('自动重试')},{key:'B',label:officeText('直接报错')}]};
 const make=(tag,txt)=>{const el=document.createElement(tag);el.textContent=txt;return el};
 const button=(txt,fn)=>{const el=make('button',txt);el.onclick=fn;return el};
 const notice=make('div','');notice.id='sceneNotice';notice.setAttribute('role','status');document.body.append(notice);
 let timer,current=null,room=false,sending=false,reports=[],agents=[],waiting=[];
 const seen=new Set();
 const pending=i=>i.kind==='permission'&&i.status==='pending';
 const options=i=>(i.options||[]).filter(o=>!(o.key==='D'&&o.label.includes('详情')));
 const lineFlow=i=>[i.title,i.detail,i.speech_text].filter(Boolean).join('\n').split('\n').find(l=>/→|->|=>/.test(l));
 function steps(i){
  if(i.steps?.length)return i.steps;
  const line=lineFlow(i);
  return line?line.replace(/^.{0,16}[：:]/,'').split(/→|->|=>/).map(x=>x.trim()).filter(Boolean):[];
 }
 function toast(text){
  clearTimeout(timer);notice.textContent=text;
  timer=setTimeout(()=>notice.textContent='',4500);
 }
 function leave(){
  if(sending)return;
  if(room)slides.close();
  if(room&&current.options?.length&&current.fromDecision){show(current,false);return}
  if(pending(current))window.officeGame?.deferDecision(current);
  if(current.chat&&current.options?.length){deferred=current;resume.hidden=false}
  if(current.sample&&current.fromDecision)toast(officeText('示例已暂缓，可从「决策示例」重新打开。'));
  current=null;dialog.close();next();
 }
 function next(){
  if(current||document.hidden||document.querySelector('dialog[open]'))return;
  const item=waiting.shift();if(item)show(item,!item.options?.length);
 }
 function finish(text){
  if(room)slides.close();
  current=null;dialog.close();toast(text);next();
 }
 async function decide(item,o){
  if(sending||item!==current)return;
  if(item.sample){finish(officeText('示例选择')+' · '+o.label+officeText('，未提交真实任务。'));return}
  if(item.chat){
   if(!$('call').classList.contains('active')){$('sceneError').textContent=officeText('对话已断开，请重新连接。');return}
   window.dispatchEvent(new CustomEvent('office-reply',{detail:o.label}));
   finish(officeText('已回复')+' · '+o.label);return;
  }
  if(!confirm([$('speaker').textContent,item.title,item.detail,o.key+' · '+o.label,o.desc,officeText('确认提交这项决定？')].filter(Boolean).join('\n')))return;
  sending=true;
  try{
   await call('decision',{item:item.id,key:o.key,actor:window.officeActor,target:item.soldier_id});
   window.officeGame?.decisionDone(item,o);
   finish(officeText('已提交')+' · '+o.label);
  }catch(e){$('sceneError').textContent=e.message}
  finally{sending=false;await refresh()}
 }
 function show(item,meeting){
  if(sending)return;
  if(!meeting)item={...item,fromDecision:true};
  current=item;room=meeting;
  waiting=waiting.filter(x=>x!==item&&(!item.id||x.id!==item.id));
  dialog.dataset.view=meeting?'meeting':'decision';
  dialog.querySelector('.set').style.backgroundImage=meeting?'':'url("/media/'+actor+'-decision.png")';
  const source=agents.find(a=>a.id===item.soldier_id)?.name;
  $('sceneLabel').textContent=(meeting?officeText('会议室'):officeText('等待批示'))+(item.sample?' · '+officeText('示例'):source?' · '+source:'');
  $('leaveScene').hidden=!!item.sample&&!meeting;
  $('leaveScene').textContent=meeting?officeText('返回办公室'):officeText('稍后决定');
  $('stopSpeech').hidden=!$('call').classList.contains('active');
  $('sceneError').textContent='';
  if(meeting)slides.open(item,steps(item),lineFlow(item));
  else{
   $('speaker').textContent=source||window.portraitName||name;
   $('prompt').textContent=item.title;
   $('impact').textContent=item.detail||'';
   $('diagram').textContent=steps(item).length?officeText('看流程图 ↗'):officeText('看详情 ↗');
   $('answers').replaceChildren();
   for(const o of options(item)){
    const b=button(o.key+'　'+o.label,()=>decide(item,o));
    if(o.desc)b.append(make('small',o.desc));
    $('answers').append(b);
   }
   if(item.sample)$('answers').append(button('C\u3000'+officeText('稍后决定'),leave));
  }
  if(!dialog.open)dialog.showModal();
  if(!meeting&&pending(item))window.officeGame?.announce(item,options(item));
 }
 $('diagram').onclick=()=>show(current,true);
 $('leaveScene').onclick=leave;
 $('stopSpeech').onclick=()=>{$('call').click();$('stopSpeech').hidden=true;if(current.chat)finish(officeText('对话已结束'))};
 document.addEventListener('visibilitychange',next);
 dialog.oncancel=e=>{e.preventDefault();leave()};
 document.addEventListener('keydown',e=>{
  if(!dialog.open)return;
  if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();leave()}
  if(room&&!e.target.matches('input,textarea')&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();slides.jump(e.key==='ArrowLeft'?-1:1)}
 },true);
 let deferred=null;
 const resume=button(officeText('继续决策'),()=>{show(deferred,false);resume.hidden=true;deferred=null});
 resume.hidden=true;
 const quick=make('div','');quick.id='sceneActions';
 const demo=button(officeText('决策示例'),()=>show(sample,false));demo.id='demoDecision';
 const meeting=button(officeText('会议室'),()=>show(reports.find(i=>i.soldier_id===$('worker').value&&i.kind!=='permission')||slides.example,true));
 meeting.id='enterMeeting';if(window.officeTeam)quick.append(resume);else quick.append(demo,meeting,button(officeText('架构演示'),()=>show(slides.example,true)),resume);
 $('desk').querySelector('.row').after(quick);
 const query=new URLSearchParams(location.search).get('scene');
 if(['decision','meeting'].includes(query)){
  const url=new URL(location.href);url.searchParams.delete('scene');history.replaceState(null,'',url);
  show(query==='meeting'?slides.example:{...sample},query==='meeting');
 }
 window.addEventListener('office-scene',({detail:i})=>{
  if(window.officeGame&&!i.accepted&&!i.options?.length&&!room)return window.officeGame.invite(i);
  if(room&&current&&i.chat&&!i.options?.length&&!current.fromDecision){slides.close();show(i,true);return}
  if(current||document.hidden||document.querySelector('dialog[open]'))waiting.push(i);else show(i,!i.options?.length);
 });
 let initialized=false;
 return {
  approval(item){
   if(current||document.hidden||document.querySelector('dialog[open]'))return false;
   show(item,false);return true;
  },
  choose(key){
   if(!current||room||!pending(current)||sending)return false;
   const option=options(current).find(o=>o.key===key);
   if(option)decide(current,option);
   else $('sceneError').textContent=officeText('请按屏幕上的选项选择。');
   return true;
  },
  update(items,team){
   agents=team;slides.update(team);reports=[...items].sort((a,b)=>b.created_at-a.created_at);
   const valid=i=>!i.id||reports.some(r=>r.id===i.id&&(!pending(i)||pending(r)));
   waiting=waiting.filter(valid);
   if(current&&pending(current)&&!valid(current)&&!sending){if(room)slides.close();window.officeGame?.stopReading();current=null;dialog.close();toast(officeText('这项审批已不再待处理'))}
   for(const i of reports){
    if(seen.has(i.id))continue;
    seen.add(i.id);
    if(window.officeTeam)continue;
    if(pending(i))waiting.unshift(i);
    else if(initialized&&i.kind!=='permission'&&(/^(?:【演示】|\[演示\]|演示[：:]|流程图[：:])/.test(i.title)||lineFlow(i)))waiting.push(i);
   }
   initialized=true;next();
  },
  add(box,i){
   if(pending(i)){
    box.append(button(officeText('等待批示'),()=>window.officeGame?officeGame.byTarget(i.soldier_id):show(i,false)));
    if(window.officeGame)return;
   }
   box.append(button(officeText('会议室演示 ↗'),()=>window.officeGame?officeGame.enter('',i):show(i,true)));
  }
 };
};