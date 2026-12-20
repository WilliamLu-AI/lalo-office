(()=>{
 const $=id=>document.getElementById(id);
 const game=window.officeGame;
 document.body.insertAdjacentHTML('beforeend',`
 <button id="deskToggle" aria-expanded="true">${officeText('工作台')}</button>
 <aside id="desk" aria-label="${officeText('工作台')}">
 <div class="row"><strong>${officeText('工作台')}</strong><small id="connection">${officeText('正在连接')}</small><button id="hideDesk" aria-label="${officeText('收起工作台')}">×</button></div>
 <div class="row"><button id="catchUp">${officeText('听复盘')}</button><button id="allWork">${officeText('全部进展')}</button><button id="quiet" hidden>${officeText('停播')}</button></div>
 <section id="briefing" hidden><p></p><div></div></section>
 <div class="row"><label for="worker">${game?officeText('交给谁处理'):officeText('执行 Agent')}</label><button id="addWorker">＋ ${officeText('接入')}</button></div>
 <form id="enroll" hidden>
 <select aria-label="${officeText('接入方式')}" id="engine"><option value="codex">Codex · ${officeText('新会话')}</option><option value="agy">Agy CLI · ${officeText('新会话')}</option><option value="antigravity">Antigravity · ${officeText('已接 MCP 的会话')}</option></select>
 <input id="repo" placeholder="${officeText('项目目录绝对路径')}" required><input hidden id="session" placeholder="Antigravity ${officeText('会话 ID')}">
 <small id="hint">${officeText('标准权限，直接在所填目录工作。')}</small><button>${officeText('确认接入')}</button></form>
 <select id="worker"></select><small id="where"></small>
 <details id="workSettings" hidden><summary>${officeText('更多工作设置')}</summary><input id="workModel" hidden placeholder="${officeText('使用 Codex 默认模型')}" aria-label="${officeText('Codex 模型')}" maxlength="100" value="gpt-6.3-astra"></details>
 <textarea id="task" maxlength="4000" placeholder="${officeText('输入任务，或在对话中请我起草…')}" aria-label="${officeText('任务指令')}"></textarea>
 <div class="row"><button id="halt" hidden>${officeText('停止任务')}</button><button id="dispatch" disabled>${officeText('确认派发')}</button></div>
 <p id="receipt" role="status"></p><section id="reports"></section>
 </aside>`);
 const panel=$('desk'),worker=$('worker'),task=$('task'),receipt=$('receipt');
 let agents=[],reports=[],sending=false,connected=false,refreshing=false,last='',requested='';
 function open(yes=true){panel.hidden=!yes;$('deskToggle').hidden=yes;$('deskToggle').setAttribute('aria-expanded',String(yes))}
 $('hideDesk').onclick=()=>open(false);$('deskToggle').onclick=()=>open();open(innerWidth>=940);
 async function call(path,body){
  const r=await fetch('/work/'+path,{method:body?'POST':'GET',headers:{'X-Office-Token':window.officeProtocol,'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data=await r.json();
  if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:officeText('操作失败，请检查参数或后端。'));
  return data;
 }
 const scenes=window.installOfficeScenes({call,refresh});
 game?.mount({call,refresh,open,review,scenes,agents:()=>agents});
 const selected=()=>agents.find(a=>a.id===worker.value);
 const label=a=>a.harness==='antigravity'?(a.cli?'Agy CLI':'Agy MCP'):a.harness;
 function render(){
  const a=selected(),busy=['running','waiting_approval'].includes(a?.status);
  $('dispatch').disabled=!connected||sending||!a||busy||!task.value.trim()||!!(requested&&a.harness!==requested);
  $('halt').hidden=!busy;
  $('workSettings').hidden=$('workModel').hidden=a?.harness!=='codex';
  const state=game?.states||{idle:officeText('空闲'),running:officeText('执行中'),waiting_approval:officeText('等待审批'),report_ready:officeText('有汇报')};
  const permission={standard:officeText('标准审批'),readonly:officeText('只读审查'),bypass:officeText('自主放行')};
  const project=game?.projectName(a);
  const pickup=a?.harness==='antigravity'&&!a.cli;
  $('where').textContent=a?[state[a.status]||officeText('状态待确认'),project?officeText('项目：')+project:'',permission[a.permission_mode],
   pickup?officeText('请在原对话领取任务'):''].filter(Boolean).join(' · '):officeText('选择负责这项工作的员工。');
  if(!game&&a){
   $('where').textContent=[state[a.status]||a.status,a.permission_mode,a.worktree_path||a.repo_path,a.external_session_id,
    pickup?'仅投递，由对方通过 lalo_inbox 取件 · '+a.id:''].filter(Boolean).join(' · ');
  }
  const items=reports.filter(i=>i.soldier_id===a?.id).sort((x,y)=>y.created_at-x.created_at);
  $('deskToggle').textContent=officeText('工作台')+(reports.some(i=>i.kind==='permission'&&i.status==='pending')?' · '+officeText('待审批'):'');
  const key=JSON.stringify([worker.value,items]);if(last===key)return;last=key;
  $('reports').replaceChildren();
  for(const i of items){
   const box=document.createElement('details'),title=document.createElement('summary'),body=document.createElement('p');
   title.textContent=new Date(i.created_at*1000).toLocaleTimeString()+' · '+i.title;
   body.textContent=[i.action,i.detail||i.speech_text].filter(Boolean).join('\n');
   box.append(title,body);scenes.add(box,i);box.open=i===items[0];
   if(!game&&i.kind==='permission'&&i.status==='pending'){
    box.open=true;
    for(const o of i.options){
     if(o.key==='D'&&o.label.includes('详情'))continue;
     const b=document.createElement('button');b.textContent=[o.label,o.desc].filter(Boolean).join(' · ');
     b.onclick=async()=>{if(confirm(i.title+'\n'+b.textContent+officeText('？')))try{await call('decision',{item:i.id,key:o.key});await refresh()}catch(e){receipt.textContent=e.message}};
     box.append(b);
    }
   }
   $('reports').append(box);
  }
 }
 async function refresh(id){
  if(refreshing&&!id)return;const ticket=refreshing=Symbol();
  try{
   const data=await call('state');if(ticket!==refreshing)return;
   connected=true;agents=game?game.update(data):data.agents;
   reports=game?data.reports.filter(i=>agents.some(a=>a.id===i.soldier_id)):data.reports;
   scenes.update(reports,agents);
   $('connection').textContent=officeText('已连接')+' · '+agents.length+' '+officeText('个会话');
   $('engine').querySelector('[value=agy]').disabled=!data.agy;
   const chosen=game?game.choose(id||worker.value):id||worker.value||localStorage.officeWorker;
   const options=agents.map(a=>new Option(game?[a.name,game.projectName(a)].filter(Boolean).join(' · '):label(a)+' / '+a.name+' · '+a.id.slice(-4),a.id));
   if(worker.dataset.options!==JSON.stringify(options.map(o=>[o.text,o.value]))){
    worker.dataset.options=JSON.stringify(options.map(o=>[o.text,o.value]));
    worker.replaceChildren(new Option(game?officeText('选择员工'):officeText('选择执行会话'),''),...options);
   }
   if(chosen&&agents.some(a=>a.id===chosen))worker.value=chosen;
   if(game)game.ready();else if(id)localStorage.officeWorker=id;
  }catch(e){connected=false;$('connection').textContent=officeText('后端离线');receipt.textContent=e.message}
  finally{if(ticket===refreshing)refreshing=false;render()}
 }
 worker.onchange=()=>{if(game)game.syncModel();else localStorage.officeWorker=worker.value;receipt.textContent='';render()};
 task.oninput=()=>{requested='';render()};
 $('addWorker').onclick=()=>{$('enroll').hidden=!$('enroll').hidden};
 $('engine').onchange=()=>{
  const m=$('engine').value==='antigravity';
  $('repo').hidden=m;$('repo').required=!m;$('session').hidden=!m;$('session').required=m;
  $('hint').textContent=m?officeText('需要对方主动领取，不能自动唤醒。'):officeText('标准权限，直接在所填目录工作。');
 };
 $('enroll').onsubmit=async e=>{
  e.preventDefault();const b=e.submitter;b.disabled=true;
  try{
   const r=await call('enroll',{harness:$('engine').value,repo:$('repo').hidden?'':$('repo').value,session:$('session').value});
   $('enroll').hidden=true;await refresh(r.id);receipt.textContent=officeText('已接入，请核对目标和目录。');
  }catch(err){receipt.textContent=err.message}finally{b.disabled=false}
 };
 $('dispatch').onclick=async()=>{
  const a=selected(),instruction=task.value;if(!a||sending)return;
  sending=true;render();receipt.textContent=officeText('正在提交…');
  try{
   const r=await call('dispatch',{actor:a.actor,turn:game?.submitting(a),target:a.id,instruction,model:a.harness==='codex'?$('workModel').value.trim():''});
   if(task.value===instruction){task.value='';requested='';game?.submitted()}
   receipt.textContent=a.name+(r.status==='native_queued'?' · '+officeText('已在 Codex 原窗口排队，等待执行。'):r.status==='queued_in_mcp_inbox'?' · '+officeText('已送达，请在原对话领取'):' · '+officeText('后端已接收，请查看执行状态和汇报。'));
   await refresh();game?.sent(a,r.status);
  }catch(e){receipt.textContent=e.message;game?.failed(e.message)}finally{sending=false;render()}
 };
 $('halt').onclick=async()=>{
  if(confirm(officeText('停止 {0} 的当前任务？',selected().name)))try{receipt.textContent=(await call('stop?target='+worker.value,{})).message;await refresh()}catch(e){receipt.textContent=e.message}
 };
 function brief(data){
  open();const box=$('briefing');box.hidden=false;box.querySelector('p').textContent=data.speech_text;
  const list=box.querySelector('div');list.replaceChildren();
  for(const [key,items] of Object.entries(data.sections)){
   for(const i of items){
    const b=document.createElement('button');b.textContent=({decisions:officeText('待审批'),failed:officeText('异常'),completed:officeText('汇报'),running:officeText('进行中')})[key]+' · '+i.name+' · '+i.title;
    b.onclick=()=>{if(game)return game.byTarget(i.soldier_id);worker.value=i.soldier_id;worker.onchange();$('reports').scrollIntoView()};list.append(b);
   }
  }
 }
 $('quiet').onclick=()=>{window.speechSynthesis?.cancel();$('quiet').hidden=true};
 async function review(all){
  if(game&&all)return game.project();
  $('catchUp').disabled=$('allWork').disabled=true;
  try{
   const data=await call('catch-up?scope='+(all?'all':'since_last_seen'),{});
   brief(data);$('quiet').click();
   if(!all&&window.speechSynthesis&&!$('call')?.classList.contains('active')){
    const line=new SpeechSynthesisUtterance(data.speech_text);line.lang=document.documentElement.lang;$('quiet').hidden=false;
    line.onend=line.onerror=()=>{$('quiet').hidden=true};speechSynthesis.speak(line);
   }
  }catch(e){receipt.textContent=e.message}finally{$('catchUp').disabled=$('allWork').disabled=false}
 }
 $('catchUp').onclick=()=>review(false);$('allWork').onclick=()=>review(true);
 // Explicit text commands can reach the local hub even when Realtime is offline.
 $('compose')?.addEventListener('submit',event=>{
  const text=$('text').value.trim();
  if(game&&text)game.logText(text);
  if(game?.route(text)){event.preventDefault();event.stopImmediatePropagation();$('text').value='';return}
  const recap=game&&window.officeMessages&&['听复盘','完整复盘'].find(k=>officeText(k).toLowerCase()===text.toLowerCase());
  const brief=recap||/^(?:ca(?:tch|che)\s*me\s*up|听复盘|完整复盘|我错过了什么|全部汇报)[。！？?!]*$/i.test(text);
  const match=text.match(/^(?:请)?(?:让|叫|交给|派给|安排|@)\s*(codex|agy|antigravity|claude|cc)\s*[，,:：]?\s*(.+)$/i);
  if(!match&&!brief)return;
  event.preventDefault();event.stopImmediatePropagation();$('text').value='';open();
  if(brief){review(recap==='完整复盘'||/完整|全部/.test(text));return}
  const target=({agy:'antigravity',cc:'claude'})[match[1].toLowerCase()]||match[1].toLowerCase();
  window.dispatchEvent(new CustomEvent('office-work',{detail:{type:'draft',target,instruction:match[2]}}));
 },true);
 if($('text'))$('text').placeholder='让 Codex 检查项目 / 听复盘 / 聊天';
 window.addEventListener('office-work',({detail:e})=>{
  if(e.type==='brief')return game?game.project():brief(e.brief);
  if(game)return game.draft(e);
  open();if(task.value&&!confirm(officeText('用新草稿替换当前任务？')))return;
  task.value=e.instruction;requested=e.target==='selected'?'':e.target;
  if(requested&&selected()?.harness!==requested){
   const matches=agents.filter(a=>a.harness===requested);worker.value=matches.length===1?matches[0].id:'';
  }
  $('where').scrollIntoView({block:'nearest'});
  receipt.textContent='前台草稿 · 请核对 '+(requested||'当前')+' 会话和任务，尚未派发。';render();
 });
 if($('note'))$('note').textContent='聊天和语音复盘摘要会发往百炼，可能产生费用 · 任务确认后派发';
 if(game)game.start();
 refresh();setInterval(()=>{if(!document.hidden)refresh()},3000);
})();
