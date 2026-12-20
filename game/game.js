(()=>{
 const $=id=>document.getElementById(id);
 document.body.classList.add('game');
 document.body.style.setProperty('--meeting-person','url(/media/'+officeActor+'-meeting.png)');
 const active=officeActor,manager=active==='lalo',team=officeTeam,members=Object.values(team);
 let title=manager?'Lalo':team[active]?.name||officeText('未绑定');
 const states={idle:officeText('待命'),running:officeText('工作中'),waiting_approval:officeText('待审批'),report_ready:officeText('有汇报'),completed:officeText('已完成'),failed:officeText('执行异常'),queued:officeText('排队中'),unknown:officeText('待核实'),offline:officeText('未连接')};
 const cast=officeCast.filter(([id])=>id!=='lalo').sort(([a],[b])=>Number(b==='studio')-Number(a==='studio'));
 const folderName=path=>(path||'').split(/[\\/]/).filter(Boolean).pop()||'';
 const projectName=a=>folderName(a?.repo_path||a?.worktree_path);
 const toolName=id=>({codex:'Codex',claude:'Claude Code',antigravity:'Antigravity',agy:'Antigravity'}[id]||'');
 function windowName(a){
  if(a?.title)return a.title;
  const generated=a?.external_session_id?.slice(0,8);
  if(a?.name&&(!generated||!a.name.endsWith(' · '+generated)))return a.name;
  return officeText('未命名对话');
 }
 const byId=id=>members.find(m=>m.target===id);
 const find=name=>members.find(m=>m.name.toLowerCase()===name?.toLowerCase());
 const button=(text,click)=>{const b=document.createElement('button');b.type='button';b.textContent=text;b.onclick=click;return b};
 let approvals=[],deferredId='',projectBusy=false;
 let api,all=[],candidates=[],first=true,latest,invitation,lastScan=0,previous='',reading=0;
 const params=new URLSearchParams(location.search);
 function renderIdentity(){
  window.portraitName=title;
  document.title='Lalo Office · '+title;
  $('chip').childNodes[1].textContent=title+(manager?' · '+officeText('项目经理')+' ':' ');
  document.querySelector('#caption b').textContent=title;
 }
 renderIdentity();
 $('line').textContent=manager?officeText('老板，今天想听谁汇报？'): officeText('老板，我来了。');
 document.body.insertAdjacentHTML('beforeend',String.raw`
 <aside id="team"><div><strong>${officeText('我的团队')}</strong><button id="manage">${officeText('管理')}</button></div><section></section><button id="materialRoom">${officeText('会议室 · 准备材料 ↗')}</button><button id="projectReview">${officeText('项目进度 · 去会议室 ↗')}</button></aside>
 <aside id="invite" hidden><strong></strong><p></p><div><button id="accept">${officeText('前往会议室 ↗')}</button><button id="later">${officeText('稍后')}</button></div></aside>
 <dialog id="binding" aria-label="${officeText('绑定工作窗口')}">
 <div class="bar"><span>LALO &nbsp; / &nbsp; OFFICE</span><button id="dismiss" aria-label="${officeText('关闭')}">×</button></div>
 <h1>${officeText('组建你的团队')}</h1><p>${officeText('选择员工负责的工作对话。角色形象只影响外观。')}</p>
 <form id="bindingForm">
 <div class="columns"><div class="preview"><img id="face" alt=""><select id="appearance" aria-label="${officeText('角色形象')}"></select></div>
 <div class="fields">
 <label>${officeText('员工名字')}<input id="alias" required maxlength="24" placeholder="${officeText('例如 阿远')}" pattern="[\p{L}\p{N}_· \-]+"></label>
 <label>${officeText('工作对话')}<select id="source"><option value="existing">${officeText('从已连接的对话中选择')}</option><option value="scan">${officeText('查找电脑上的其他对话')}</option><option value="new">${officeText('在项目文件夹中新建对话')}</option><option value="manual">${officeText('用编号连接已有对话')}</option></select></label>
 <div id="filters"><select id="tool" aria-label="${officeText('开发工具')}"></select><input type="search" id="query" maxlength="200" aria-label="${officeText('搜索工作对话')}" placeholder="${officeText('搜索对话名称或项目')}"></div>
 <div id="picker"><small id="windowCount" aria-live="polite"></small><div id="windows" role="radiogroup" aria-label="${officeText('选择工作对话')}"></div></div><small id="windowHint"></small><details id="windowDetails" hidden><summary>${officeText('区分同名对话')}</summary><small id="path"></small></details>
 <div id="dirLabel"><label>${officeText('项目文件夹')}<input id="directory" placeholder="${officeText('输入项目文件夹的完整位置')}"></label><button type="button" id="chooseFolder" hidden>${officeText('选择项目文件夹')}</button><span id="folderName"></span></div>
 <label id="extLabel">${officeText('已有对话的编号')}<input id="ext"></label>
 <div class="pair"><label id="roleLabel">${officeText('职责')}<input id="role" value="${officeText('通用开发')}" maxlength="80"></label>
 <label>${officeText('权限')}<select id="permission"><option value="standard">${officeText('标准审批')}</option><option value="readonly">${officeText('只读审查')}</option><option value="bypass">${officeText('自主放行')}</option></select></label></div>
 <details id="extraSettings"><summary>${officeText('更多工作设置')}</summary><label id="modelLabel">${officeText('指定 Codex 模型')}<input id="model" maxlength="100" placeholder="${officeText('使用指挥台默认模型')}" pattern="[a-zA-Z0-9._\-]*"></label>
 <label id="isolation"><input type="checkbox" id="isolate">${officeText('在独立的项目副本中工作')}</label></details>
 </div></div><p id="warning" role="alert"></p>
 <div class="bar"><button type="button" id="unbind">${officeText('解除绑定')}</button><button id="save">${officeText('保存')}</button></div>
 </form></dialog>`);
 for(const [id,name,style] of cast)$('appearance').add(new Option(officeText(name)+' · '+officeText(style),id));
 let trace=()=>{},armed=null,taskTurn='';
 const draftKey=()=>manager?'officeDraft:lalo':'officeDraft:'+active+':'+(team[active]?.target||'');
 function saveDraft(){
  armed=null;
  const text=$('task').value;
  if(!text.trim()){sessionStorage.removeItem(draftKey());taskTurn='';return}
  sessionStorage.setItem(draftKey(),JSON.stringify({text,target:$('worker').value,turn:taskTurn}));
 }
 function feedback(text){
  $('receipt').textContent=text;say(text);trace('桌面回执',text,taskTurn,$('worker').value);
  if(officeVoice.microphone){
   speechSynthesis.cancel();const line=new SpeechSynthesisUtterance(text);
   line.lang=document.documentElement.lang;line.onstart=()=>{officeGame.speaking=true;officeVoice.pose('talk')};
   line.onend=line.onerror=()=>{officeGame.speaking=false;officeVoice.pose('listen')};
   speechSynthesis.speak(line);
  }
 }
 function control(c,turn){
  if(c.action==='project')return project();
  if(c.action==='choice'){
   if(!api.scenes.choose(c.key))say(officeText('请先召见待审批的员工，查看具体选项。'));
   return;
  }
  if(c.action==='draft')return draft({...c,turn});
  if(c.action==='visit')return visit(c.actor,true);
  if(c.action==='meeting'){armed=null;return enter(c.topic)}
  if(c.action==='office'){if(officeSlides.active)$('leaveScene').click();return}
  if(c.action==='hold'){armed=null;trace('暂停派发',officeText('保持未发送'),turn);feedback(officeText('好的，不派发。'));return}
  if(c.action!=='confirm')return;
  const a=armed;
  armed=null;
  if(!a||turn===a.turn||Date.now()>a.expires||a.target!==$('worker').value||
     a.text!==$('task').value||a.model!==$('workModel').value||$('dispatch').disabled||
     $('binding').open||officeSlides.active||$('desk').hidden){
   api.open();trace('确认未生效',officeText('无有效草稿，已变更、过期或当前不可派发'),turn);
   feedback(officeText('没有可语音确认的草稿，请在工作台核对后手动派发。'));return;
  }
  trace('语音确认',officeText('确认派发'),a.turn,a.target);
  $('dispatch').click();
 }
 function say(text){$('line').textContent=text;document.querySelector('#caption b').textContent=title}
 function visit(actor,voice=false){
  if(actor===active&&!manager){report();return}
  if(actor===active&&voice){trace('已在场',title);say(officeText('老板，我就在这里。'));return}
  if(actor!=='lalo'&&!team[actor])return configure(actor);
  if(voice&&officeVoice.microphone)sessionStorage.resumeVoice=actor;
  else delete sessionStorage.resumeVoice;
  trace('切换角色',actor==='lalo'?'Lalo':team[actor]?.name);
  stopReading();officeVoice.stop();
  location.assign('/?actor='+actor+(actor!=='lalo'?'&report=1':''));
 }
 function configure(id){
  $('appearance').value=id||(!manager?active:byId($('worker').value)?.actor||members[0]?.actor||'studio');
  $('extraSettings').open=false;$('windowDetails').open=false;
  $('binding').showModal();loadActor();
 }
 function loadActor(){
  const id=$('appearance').value,m=team[id],row=cast.find(c=>c[0]===id);
  $('face').src='/media/'+(row[4]||id+'.png');
  $('binding').querySelector('h1').textContent=m?officeText('编辑员工')+' · '+m.name:officeText('添加员工');
  $('folderName').textContent='';
  $('alias').value=m?.name||'';$('model').value=m?.model||'';
  $('unbind').hidden=!m;$('source').value=m||all.some(a=>!byId(a.id))?'existing':'scan';
  $('directory').value=$('ext').value=$('query').value=$('warning').textContent='';
  $('permission').value='standard';$('isolate').checked=false;loadSource();
 }
 const source=()=>$('source').value;
 const manualSource=()=>['new','manual'].includes(source());
 const selectedWindow=()=>candidates[$('windows').querySelector(':checked')?.value];
 function loadSource(){
  clearTimeout(timer);
  const manual=manualSource(),existing=source()==='existing';
  $('warning').textContent='';$('query').value='';
  $('filters').hidden=false;$('query').hidden=manual;$('picker').hidden=manual;
  $('dirLabel').hidden=!manual;$('extLabel').hidden=source()!=='manual';$('roleLabel').hidden=existing;
  $('isolation').hidden=!manual;$('permission').value='standard';
  $('tool').replaceChildren(...(manual?[]:[new Option(officeText('全部工具'),'')]),new Option('Codex','codex'),new Option('Claude Code','claude'),
   ...(source()==='new'?[new Option('Antigravity · '+officeText('自动执行'),'agy')]:[new Option('Antigravity','antigravity')]));
  $('tool').querySelector('[value=agy]')?.toggleAttribute('disabled',!window.officeGame.agy);
  scan();
 }
 $('chooseFolder').hidden=!window.officeDesktop?.chooseFolder;
 $('directory').hidden=!$('chooseFolder').hidden;
 $('chooseFolder').onclick=async()=>{
  const path=await window.officeDesktop.chooseFolder();
  if(path){$('directory').value=path;$('folderName').textContent=folderName(path)}
 };
 function describe(){
  const a=selectedWindow(),tool=manualSource()?$('tool').value:a?.harness;
  $('modelLabel').hidden=tool!=='codex';$('permission').disabled=tool==='agy';
  if(tool==='agy')$('permission').value='standard';
  if(source()==='existing'&&a)$('permission').value=a.permission_mode;
  $('extLabel').hidden=source()!=='manual';$('ext').required=source()==='manual';
  $('extraSettings').hidden=$('modelLabel').hidden&&$('isolation').hidden;
  $('ext').placeholder=officeText('填写要继续使用的对话编号');
  const pickup=tool==='antigravity'&&!a?.cli;
  $('windowHint').textContent=pickup?officeText('任务送达后，需要在原对话里领取。'):'';
  $('windowDetails').hidden=!a;
  $('path').textContent=[a?.worktree_path||a?.repo_path,a?.external_session_id||a?.id].filter(Boolean).join(' · ');
 }
 const stamp=new Intl.DateTimeFormat(document.documentElement.lang,{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
 async function windowList(){
  const harness=$('tool').value,q=$('query').value.trim(),existing=source()==='existing';
  const params=new URLSearchParams({harness,q,enrolled:existing});
  let rows;
  try{rows=await api.call('windows?'+params)}
  catch(error){
   if(!existing)throw error;
   rows=[];
  }
  if(!existing)return rows;
  const matches=new Map(rows.map(a=>[a.harness+':'+a.external_session_id,a]));
  return all.filter(a=>(!byId(a.id)||byId(a.id).actor===$('appearance').value)&&(!harness||a.harness===harness))
   .flatMap(a=>{
    const row=matches.get(a.harness+':'+a.external_session_id);
    if(!row&&q&&![a.name,a.repo_path,a.worktree_path,a.external_session_id,a.id].some(v=>v?.toLowerCase().includes(q.toLowerCase())))return [];
    return [{...a,title:row?.title,updated_at:row?.updated_at||a.updated_at}];
   });
 }
 function windowRow(a,i){
  const label=document.createElement('label'),radio=document.createElement('input');
  radio.type='radio';radio.name='session';radio.value=i;
  const text=document.createElement('span'),title=document.createElement('strong'),meta=document.createElement('small');
  title.textContent=windowName(a);
  title.title=title.textContent;
  meta.textContent=[projectName(a),toolName(a.harness)].filter(Boolean).join(' · ');
  text.append(title,meta);
  const time=document.createElement('time');
  time.textContent=a.updated_at?stamp.format(a.updated_at*1000):officeText('时间未知');
  label.append(radio,text,time);
  return label;
 }
 let timer;
 async function scan(){
  clearTimeout(timer);
  const n=++lastScan,manual=manualSource();
  candidates=[];$('windows').replaceChildren();$('windowCount').textContent=officeText('正在读取窗口…');
  $('save').disabled=true;$('warning').textContent='';$('path').textContent='';
  try{
   const list=manual?[]:await windowList();
   if(n!==lastScan)return;
   candidates=list.sort((a,b)=>(b.updated_at||0)-(a.updated_at||0));
   $('windows').replaceChildren(...candidates.map(windowRow));
   $('windowCount').textContent=list.length?officeText('最近更新优先')+' · '+list.length+' '+officeText('个会话'):$('query').value.trim()?officeText('没有找到匹配的对话'):officeText('没有可选的对话，请更换来源或筛选条件');
   const current=team[$('appearance').value];
   const index=current&&source()==='existing'?list.findIndex(a=>a.id===current.target):0;
   const radio=$('windows').querySelectorAll('input')[index];
   if(radio){radio.checked=true;$('windows').scrollTop=radio.closest('label').offsetTop}
   describe();$('save').disabled=!manual&&!radio;
  }catch(e){if(n===lastScan){$('windowCount').textContent=officeText('读取失败');$('warning').textContent=e.message}}
 }
 $('appearance').onchange=loadActor;$('source').onchange=loadSource;
 $('windows').onchange=()=>{describe();$('save').disabled=!selectedWindow()};
 $('tool').onchange=scan;
 $('query').oninput=()=>{
  clearTimeout(timer);lastScan++;$('save').disabled=true;candidates=[];$('windows').replaceChildren();
  $('windowCount').textContent=officeText('正在搜索…');$('path').textContent='';timer=setTimeout(scan,220);
 };
 $('query').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();scan()}};
 $('manage').onclick=()=>configure();
 $('dismiss').onclick=()=>$('binding').close();
 $('unbind').onclick=async()=>{
  const m=team[$('appearance').value];
  if(!confirm(officeText('解除 {0} 的绑定？会话和后台任务会保留。',m.name)))return;
  try{await api.call('unbind?'+new URLSearchParams({actor:m.actor,target:m.target}),{});visit('lalo')}
  catch(e){$('warning').textContent=e.message}
 };
 $('bindingForm').onsubmit=async e=>{
  e.preventDefault();
  if($('save').disabled)return;
  const actor=$('appearance').value,name=$('alias').value.trim(),a=selectedWindow(),mode=$('permission').value;
  if(!name||['lalo','项目经理','老板'].includes(name.toLowerCase())||members.some(m=>m.actor!==actor&&m.name.toLowerCase()===name.toLowerCase())){
   $('warning').textContent=officeText('请使用一个未占用的员工名字。');return
  }
  if(!manualSource()&&!a)return;
  if(mode==='bypass'&&a?.permission_mode!==mode&&!confirm(officeText('自主放行将跳过常规审批，确定应用到该工作窗口？')))return;
  $('save').disabled=true;
  try{
   let target=a?.id;
   if(!target){
    const manual=manualSource(),harness=manual?$('tool').value:a.harness;
    const r=await api.call('enroll',{harness,repo:manual?$('directory').value:a.repo_path,session:manual?(source()==='manual'?$('ext').value:''):a.external_session_id,
     name,role:$('role').value,permission:mode,isolate:manual&&$('isolate').checked});
    target=r.id;
   }else if(a.permission_mode!==mode){
    if(!confirm(officeText('同时修改指挥台中该会话的权限？')))return;
    await api.call('permission?'+new URLSearchParams({target,mode}),{});
   }
   const saved=await api.call('bind',{actor,target,name,model:$('modelLabel').hidden?'':$('model').value.trim()});
   if(saved[actor]?.target!==target)throw Error(officeText('保存结果与所选窗口不一致，请重试。'));
   const old=team[actor],changed=old?.target!==target;
   const current=actor===active,selected=old&&old.target===$('worker').value;
   const resetVoice=officeVoice.active&&(current||manager)&&(changed||old?.name!==name);
   const resumeMic=resetVoice&&officeVoice.microphone;
   if(resetVoice)officeVoice.stop();
   if(changed&&(current||selected)){
    stopReading();lookupId++;armed=null;taskTurn='';
    latest=invitation=null;
    for(const id of ['summary','invite','lookup','briefing'])$(id).hidden=true;
    $('task').value='';$('receipt').textContent='';
   }
   for(const key of Object.keys(team))if(!saved[key])delete team[key];
   Object.assign(team,saved);
   members.splice(0,members.length,...Object.values(team));
   if(current){title=name;renderIdentity()}
   $('binding').close();
   const chooseSaved=current||(manager&&(selected||!$('task').value.trim()));
   await api.refresh(chooseSaved?target:team[active]?.target||$('worker').value||target);
   if(chooseSaved)syncModel();
   if(changed&&current)restoreDraft();
   const windowInfo=all.find(row=>row.id===target);
   const project=projectName(a)||projectName(windowInfo);
   const description=[a?windowName(a):'',project].filter(Boolean).join(' · ');
   const receipt=name+' '+(description?officeText('已连接到「{0}」',description):officeText('已连接到所选工作对话'))+officeText('。');
   trace('保存绑定',receipt,'',target);say(receipt);
   if(resumeMic)$('call').click();
  }catch(err){$('warning').textContent=err.message}finally{$('save').disabled=false}
 };

 function update(data){
  all=data.agents;window.officeGame.agy=data.agy;
  approvals=data.reports.filter(i=>i.kind==='permission'&&i.status==='pending'&&i.soldier_id===team[active]?.target)
   .sort((a,b)=>a.created_at-b.created_at);
  $('tool').querySelector('[value=agy]')?.toggleAttribute('disabled',!data.agy);
  const visible=all.filter(a=>byId(a.id)).map(a=>({...a,...byId(a.id)}));
  const key=JSON.stringify([visible.map(a=>[a.id,a.status,a.name,a.external_session_id]),data.reports.map(i=>[i.id,i.status])]);
  if(previous!==key){
   const before=previous?JSON.parse(previous):[[],[]];
   for(const a of visible){
    if(before[0].find(([id])=>id===a.id)?.[1]!==a.status)
     trace('执行状态',a.name+' · '+(states[a.status]||a.status),sessionStorage['job:'+a.id]||'',a.id);
   }
   for(const item of data.reports){
    if(!byId(item.soldier_id)||!previous||before[1].some(([id,status])=>id===item.id&&status===item.status))continue;
    trace('后台回报',[item.kind,item.status,item.title,item.detail].filter(Boolean).join(' · '),sessionStorage['job:'+item.soldier_id]||'',item.soldier_id);
   }
   const section=document.querySelector('#team section');
   section.replaceChildren(button('Lalo · '+officeText('项目经理'),()=>visit('lalo')));
   section.firstChild.setAttribute('aria-pressed',manager);
   for(const m of members){
    const a=visible.find(a=>a.id===m.target);
    const b=button(m.name,()=>a?visit(m.actor):configure(m.actor));
    const badge=document.createElement('small');
    const pending=data.reports.some(i=>i.soldier_id===m.target&&i.kind==='permission'&&i.status==='pending');
    b.dataset.status=a?.status||'offline';
    badge.textContent=pending?officeText('待审批')+(a?.pending_count>1?' '+a.pending_count:''):a?states[a.status]||officeText('状态待确认'):officeText('重新绑定');
    b.title=a?.task||badge.textContent;
    if(projectName(a))badge.textContent+=' · '+projectName(a);
    b.append(badge);b.setAttribute('aria-pressed',m.actor===active);section.append(b);
   }
   if(previous){
    const news=data.reports.find(i=>byId(i.soldier_id)&&!JSON.parse(previous)[1].some(([id])=>id===i.id));
    if(news){
     const m=byId(news.soldier_id);
     const alert=news.kind==='permission'?' '+officeText('有待审批事项'):' '+officeText('有新汇报');
     if(!officeVoice.active)say(m.name+alert+officeText('，点击名字查看。'));
     if(m.actor===active&&!officeSlides.active){
      api.open();
      if(news.kind!=='permission'&&/→|->|架构图|流程图|演示/.test(news.title+news.detail))invite(news);
     }
    }
   }
   previous=key;
  }
  return manager?visible:visible.filter(a=>a.actor===active);
 }
 function syncModel(){$('workModel').value=byId($('worker').value)?.model||''}
 function focus(m){
  if(!m||!api.agents().some(a=>a.id===m.target))return false;
  $('worker').value=m.target;$('worker').onchange();return true;
 }
 function draft(e){
  if(officeSlides.active)$('leaveScene').click();
  let m=e.employee?find(e.employee):team[active];
  if(m&&e.target&&e.target!=='selected'&&api.agents().find(a=>a.id===m.target)?.harness!==e.target){
   say(officeText('指定的工具和员工绑定不一致，请核对工作窗口。'));return;
  }
  if(!m&&!e.employee&&e.target&&e.target!=='selected'){
   const matches=api.agents().filter(a=>a.harness===e.target);
   if(!matches.length){say(officeText('还没有员工使用这个工具，请到团队管理里选择工作对话。'));return}
   if(matches.length===1)m=matches[0];
  }
  if($('task').value===e.instruction&&m?.target===$('worker').value){api.open();return}
  if($('task').value&&!confirm(officeText('替换工作台中的未发送草稿？'))){armed=null;trace('保留旧草稿',officeText('新任务未派发'),e.turn);return}
  api.open();
  if((e.employee||m)&&!focus(m)){say(officeText('请回到 Lalo，核对员工和窗口。'));return}
  if(!m&&manager&&members.length===1&&!e.employee&&(!e.target||e.target==='selected')&&focus(members[0]))m=members[0];
  if(!m){$('worker').value='';$('worker').onchange()}
  taskTurn=e.turn||crypto.randomUUID();
  $('task').value=e.instruction;$('task').dispatchEvent(new Event('input'));
  trace('任务草稿',e.instruction,taskTurn,m?.target);
  if(m&&officeVoice.microphone&&e.turn){
   armed={target:m.target,text:e.instruction,model:$('workModel').value,turn:e.turn,expires:Date.now()+90000};
   feedback(officeText('已为{0}准备好任务，请核对工作台，再明确确认。',m.name));
   $('receipt').textContent=officeText('尚未发送 · 90 秒内单独说「确认派发」，或点击确认派发。');
  }else $('receipt').textContent=officeText('草稿尚未发送，请核对负责的员工、项目和任务。');
  $('task').focus();
 }
 function stopReading(){
  reading++;speechSynthesis.cancel();window.officeGame.speaking=false;$('quiet').hidden=true;
  if(!officeVoice.active)officeVoice.pose('idle');
 }
 function read(text,local=false){
  stopReading();const ticket=reading;
  if(!local&&officeVoice.microphone){
   officeVoice.ask(officeText('向老板口头汇报当前窗口的真实进展，请调用 progress。'),'');return;
  }
  const u=new SpeechSynthesisUtterance(text.slice(0,330));u.lang=document.documentElement.lang;
  u.onstart=()=>{if(reading===ticket){officeGame.speaking=true;officeVoice.pose('talk');$('quiet').hidden=false}};
  u.onend=u.onerror=()=>{if(reading===ticket)stopReading()};
  speechSynthesis.speak(u);
 }
 function showApproval(force=false){
  if(manager||!approvals.length)return false;
  const item=force?approvals[0]:approvals.find(i=>i.id!==deferredId);
  if(!item)return false;
  if($('scene').open)return true;
  return api.scenes.approval(item);
 }
 function announce(item,options){
  armed=null;officeVoice.interrupt();
  trace('展示审批',item.id,'',item.soldier_id);
  read(officeText('老板，请您审批。')+item.title.slice(0,95)+officeText('。')+(item.detail||'').slice(0,75)+officeText('。')+
   options.map(o=>o.key+officeText('，')+o.label).join(officeText('。')),true);
 }
 function decisionDone(item,o){
  stopReading();deferredId='';
  approvals=approvals.filter(i=>i.id!==item.id);
  say(officeText('已提交您的选择，')+o.label+officeText('。'));
 }
 function deferDecision(item){
  stopReading();deferredId=item.id;say(officeText('审批已暂缓，再叫我或点听汇报可以继续。'));
 }
 async function project(){
  if(projectBusy)return;
  if(!manager){
   if(officeVoice.microphone)sessionStorage.resumeVoice='lalo';
   stopReading();officeVoice.stop();location.assign('/?actor=lalo&project=1');return;
  }
  projectBusy=true;
  try{
   const {rows,stamp}=await api.call('project');
   if(!rows.length){say(officeText('还没有绑定员工，请先组建团队。'));return}
   stopReading();officeVoice.interrupt();
   const clock=new Date(stamp*1000).toLocaleTimeString(document.documentElement.lang,{hour:'2-digit',minute:'2-digit'});
   const summary=['waiting_approval','running','queued','completed','failed','idle','offline','unknown','report_ready']
     .map(s=>[states[s],rows.filter(r=>r.status===s).length]).filter(x=>x[1]).map(([s,n])=>n+(document.documentElement.lang==='zh-CN'?' 人':' ')+s).join(officeText('，'));
   const notes=[officeText('老板，我是 Lalo。截至{0}，团队共 {1} 人，{2}。下面逐一汇报。',clock,rows.length,summary)];
   for(const row of rows){
    row.state=states[row.status]||officeText('待核实');
    row.progress=row.pending.length?officeText('请审批：')+row.pending.join(officeText('、')):row.result||({
     unknown:officeText('尚未确认执行结果，请核对原窗口，避免重复派发。'),running:officeText('正在执行，尚无阶段回报。'),queued:officeText('已提交，等待原窗口领取。'),idle:officeText('当前没有在执行的任务。'),offline:officeText('无法连接工作窗口。')
    }[row.status]||officeText('还没有可核实的进展。'));
    notes.push(row.name+officeText('，')+row.state+officeText('。')+(row.task?officeText('任务是')+row.task.slice(0,100)+officeText('。'):'')+row.progress.slice(0,160));
   }
   trace('项目汇报',summary);
   if(officeSlides.active)$('leaveScene').click();
   window.dispatchEvent(new CustomEvent('office-scene',{detail:{accepted:true,project:rows,clock,summary,
    title:officeText('项目进度'),steps:[officeText('团队概览'),...rows.map(r=>r.name)],notes}}));
  }catch(e){say(officeText('项目进度读取失败。')+e.message)}finally{projectBusy=false}
 }
 async function report(){
  if(showApproval(true))return;
  if(manager)return api.review(true);
  api.open();$('summary').hidden=false;$('summaryText').textContent=officeText('正在读取当前窗口…');
  try{
   const result=await api.call('report?actor='+active);
   if(result.target!==team[active].target)throw Error(officeText('绑定已变化，请重新召见。'));
   const text=result.text;
   latest={title:title+' · '+officeText('工作汇报'),soldier_id:result.target,detail:text};
   $('summaryText').textContent=text;say(text.slice(0,75));$('showReport').hidden=false;
   if(/→|->|架构图|流程图|演示|展示方案/.test(text))invite(latest);
   read(text);
  }catch(e){$('summaryText').textContent=e.message}
 }
 function invite(item){
  invitation=item;$('invite').hidden=false;
  $('invite').querySelector('strong').textContent=title+' '+officeText('邀你去会议室');
  $('invite').querySelector('p').textContent=item.title;
 }
 function enter(topic='',item=invitation){
  if(officeSlides.active)return;
  $('invite').hidden=true;stopReading();officeVoice.interrupt();invitation=null;
  const member=members.find(m=>m.target===item?.soldier_id);
  const preparing={actor:member?.actor||active,target:member?.target||team[active]?.target||'',
   topic:typeof topic==='string'?topic.slice(0,1200):'',
   evidence:(item?.detail||item?.speech_text||'').slice(0,12000)};
  const detail=item?.steps?.length?{...item}:{title:item?.title||officeText('会议材料'),preparing};
  trace('进入会议室',detail.title);
  window.dispatchEvent(new CustomEvent('office-scene',{detail:{...detail,accepted:true}}));
 }
 $('accept').onclick=enter;$('later').onclick=()=>$('invite').hidden=true;
 let lookupId=0;
 function inspection(e){
  const box=$('lookup');
  api.open();
  box.hidden=false;
  box.querySelector('strong').textContent=(e.name||title)+' · '+({working:officeText('正在查询'),done:officeText('只读查询结果'),failed:officeText('查询失败'),cancelled:officeText('已取消查询')})[e.phase];
  $('lookupText').textContent=e.answer||(e.phase==='working'?officeText('我查一下，后台工作不受影响。'):'');
  $('lookupList').textContent=e.detail||'';
  $('lookupDetails').hidden=!e.detail;
  if(e.phase==='working')$('lookupDetails').open=false;
  if(!officeVoice.active)say($('lookupText').textContent.slice(0,85));
 }
 async function askLocal(m,kind,question){
  const id=++lookupId;
  stopReading();
  trace('只读查询',kind+' · '+question,'',m.target);inspection({name:m.name,phase:'working'});
  try{
   const result=await api.call('inquire',{actor:m.actor,target:m.target,kind,question});
   if(id!==lookupId)return;
   trace('查询结果',result.answer,'',m.target);
   inspection({name:m.name,phase:'done',...result});
   if(!officeVoice.active)read(result.answer);
  }catch(e){if(id===lookupId)inspection({name:m.name,phase:'failed',answer:e.message})}
 }
 function lookupKind(s){
  if(/^(?:帮我|请|看看|查看|查一下|现在|有|哪些|当前|项目|工作区|Git|\s)*(?:有哪些|哪些|有没有|还有)?未提交/i.test(s))return 'git';
  if(/帮我(?:改|做|写)|实现一个|添加|编写|创建|修复|修改|更改|新增|创建|实现一下|删除|移除|安装|卸载|更新|执行|提交|推送|重构|写入|部署|切换|启动|运行|派发|布置|请实现|开发一个|commit|push|reset|delete|install/i.test(s)
    &&!/^(?:有哪些|有什么|查看|看看|查一下|列出|查询).*(?:已安装的技能|最近的提交)$/.test(s))return '';
  if(/技能|skills?/i.test(s))return 'skills';
  if(/git\s*(?:status|状态|分支|改动|变更)|当前分支|哪些文件变了|工作区状态/i.test(s))return 'git';
  if(/(?:项目|仓库|工程|根目录).{0,8}(?:结构|目录|文件夹|有哪些文件)|目录结构/.test(s))return 'project';
  if(/(?:查|读|看|解释|分析|定位|梳理|介绍).*(?:源?代码|模块|接口|函数|调用链|逻辑|实现|文件)|(?:如何|怎么|在哪).{0,5}实现的|\.(?:py|js|tsx?|go|java)\b/i.test(s))return 'code';
  return '';
 }
 // Map only complete localized commands. Never rewrite task bodies or employee names.
 function localCommand(text){
  if(!window.officeMessages)return text;
  const input=text.trim().replace(/[.!?。！？]+$/,'').toLowerCase();
  const matches=(key,value)=>input===officeText(key,value).toLowerCase();
  for(const key of ['会议室','项目进度','团队进度','汇报','听汇报','回到 Lalo','技能']){
   if(matches(key))return key==='回到 Lalo'?'回到Lalo':key;
  }
  if(matches('检查项目'))return '项目目录结构';
  for(const key of 'ABC123')if(matches('选择{0}',key))return '选择'+key;
  for(const name of ['Lalo',...members.map(m=>m.name)]){
   if(matches('召见{0}',name))return '召见'+name;
  }
  return text;
 }
 function route(text){
  const s=localCommand(text).replace(/^(?:Lalo|拉洛)[，, ]*/i,'').replace(/[。！!？?]+$/,'').trim();
  if(/^(?:我选|我选择|选择|选)[ABCabc123一二三]$/.test(s)&&$('scene').open){
   api.scenes.choose('ABCABC'['123一二三'.indexOf(s.at(-1))]||s.at(-1).toUpperCase());return true;
  }
  const whoTask=members.find(m=>s.includes(m.name));
  if(/(?:我们要|我们需要|我要|希望|请|帮我|需要)支持|给你派个任务|派一个任务|布置任务|(?:请|帮我|你去|给我|需要)(?:开发|实现|增加|修复|新增)/.test(s)&&!/不要|不用|先别|不需要|如何实现|怎么实现/.test(s)){
   draft({instruction:text,employee:manager?whoTask?.name:undefined});return true;
  }
  const intent=s.replace(/[\s，。？！、,.!?：:]+/g,'');
  if(window.meetingIntent.test(intent)||/^(?:我们|请|现在|带我|帮我|一起)*(?:去|到|进入|在)会议室.*(?:讲解|展示|汇报|演示|架构图|流程图|图片)/.test(intent)&&!/不要|不用|先别|开发|实现/.test(intent)){enter(s);return true}
  if(/项目(?:管理)?进度|项目进展|项目汇报|团队(?:进度|进展|汇报)|(?:大家|每个员工|所有员工|全员|每个人|员工们).{0,14}(?:做什么|干嘛|干什么|忙什么|工作|任务|进度|进展)/.test(s)){project();return true}
  if(whoTask&&/(?:过来找我|来找我|过来汇报|过来见我)/.test(s)){visit(whoTask.actor);return true}
  if(/^(?:召唤|召见|叫|喊|找|返回|回到|请)?(?:lalo|拉洛|拉落|项目经理)(?:回来|过来)?$/i.test(text.trim())){visit('lalo');return true}
  if(whoTask&&/^(?:请|帮我)?(?:召唤|召见)/.test(s)){visit(whoTask.actor);return true}

  if(/^(?:回到?|找|叫)?(?:项目经理|Lalo|拉洛)(?:回来)?$/i.test(s)){visit('lalo');return true}
  const who=[...members].sort((a,b)=>b.name.length-a.name.length).find(m=>s.toLowerCase().includes(m.name.toLowerCase()));
  if(/喊过来|叫过来|叫来|召见|请来|喊来|过来汇报|来汇报|来一下|过来一下/.test(s)||who&&/汇报|进展|进度/.test(s)&&!/派给|安排|布置/.test(s)){
   if(who)visit(who.actor);else say(officeText('没有找到这位员工，请核对左侧名单。'));return true;
  }
  const kind=lookupKind(s);
  if(kind){
   const m=who||team[active]||(manager&&members.length===1?members[0]:null);
   if(!m||(!manager&&m.actor!==active)){say(officeText('请在 Lalo 这里指定要查询的员工。'));return true}
   if(officeVoice.active){officeVoice.ask(text,'');return true}
   askLocal(m,kind,window.officeMessages?text:s);return true;
  }
  if(/^(汇报工作|汇报|工作进展|进度怎么样|听汇报|最新进展|进展如何)$/.test(s)){report();return true}
  if(/^(?:去|前往|进入|带我去)?会议室$|^(演示一下|展示一下|投屏)$/.test(s)){
   if(invitation)enter();else if(latest)invite(latest);else say(officeText('先听员工汇报，或告诉我需要演示什么。'));return true;
  }
  if(/^(?:帮我|请)?(?:让|叫|交给|派给|安排|布置给|@|给)\s*(?:codex|agy|antigravity|claude|cc)\b/i.test(s)&&!who){
   const match=s.match(/(codex|agy|antigravity|claude|cc)\s*[，,:：]?\s*(.+)$/i);
   if(match){
    const harness=match[1].toLowerCase();
    draft({target:({agy:'antigravity',cc:'claude'})[harness]||harness,instruction:match[2]});return true;
   }
  }
  const cleaned=s.replace(/^(?:请)?(?:让|叫|交给|派给|安排|布置给|@|给)\s*/,'');
  if(who&&cleaned.startsWith(who.name)&&cleaned!==s){
   const instruction=cleaned.slice(who.name.length).replace(/^[，,：: ]+/,'');
   if(instruction)draft({employee:who.name,instruction});else visit(who.actor);return true;
  }
  if(!manager&&/^(?:请你|帮我|请帮我|任务[：:]|布置任务|你去|去实现|请实现|请检查|修复|开发|实现)/.test(s)){
   draft({instruction:s});return true;
  }
  return false;
 }
 function start(){
  $('materialRoom').onclick=()=>enter();
  $('projectReview').onclick=project;
  trace=window.installMonitor({call:api.call,actor:active});
  $('task').addEventListener('input',()=>{saveDraft();if(!$('task').value.trim())$('receipt').textContent=''});
  $('worker').addEventListener('change',saveDraft);
  $('workModel').addEventListener('input',()=>{armed=null});
  $('hideDesk').addEventListener('click',()=>{armed=null});
  $('leaveScene').addEventListener('click',()=>trace('返回办公室'));
  $('call').addEventListener('click',()=>{armed=null});
  $('traceToggle').addEventListener('click',()=>{armed=null});

  $('addWorker').textContent=manager?officeText('添加员工'):officeText('绑定窗口');
  $('addWorker').onclick=()=>configure(manager?cast.find(([id])=>!team[id])?.[0]:active);
  $('worker').disabled=!manager;
  $('quiet').onclick=stopReading;
  $('call').addEventListener('click',stopReading,true);
  $('catchUp').hidden=$('allWork').hidden=!manager;
  $('text').placeholder=manager?officeText('把阿远喊过来汇报工作 / 让阿远检查项目'):officeText('汇报工作 / 帮我检查项目 / 聊天');
  $('task').placeholder=officeText('写下工作要求，核对后确认派发');
  $('note').textContent=officeText('语音对话及查询摘要发往百炼 · 备稿使用已配置的文本模型 · 写任务需确认');
  const action=button(manager?officeText('召见员工'):officeText('听汇报'),report);
  action.id='report';$('type').after(action);
  if(manager)action.onclick=()=>{
   if(!members.length)return configure();
   if(members.length===1)return visit(members[0].actor);
   say(officeText('点击左侧员工名字，或说「把{0}喊过来汇报工作」。',members[0].name));
   document.querySelector('#team section button:nth-child(2)')?.focus();
  };
  else action.after(button(officeText('回到 Lalo'),()=>visit('lalo')));
  $('briefing').insertAdjacentHTML('beforebegin',`<section hidden id="summary"><strong>${officeText('本次汇报')}</strong><p id="summaryText"></p><button hidden id="showReport">${officeText('邀请去会议室 ↗')}</button></section>`);
  $('summary').insertAdjacentHTML('beforebegin',`<section id="lookup" hidden aria-live="polite"><strong></strong><p id="lookupText"></p><details id="lookupDetails" hidden><summary>${officeText('查看明细')}</summary><p id="lookupList"></p></details></section>`);
  $('showReport').onclick=()=>invite(latest);
  api.open(false);
  if(manager&&!members.length)say(officeText('会议室 · 准备材料 ↗')+'  ·  '+officeText('十一幅原画')+'   /   '+officeText('召见员工'));
 }
 function restoreDraft(){
  const legacyKey='officeDraft:'+active;
  const saved=JSON.parse(sessionStorage.getItem(draftKey())||sessionStorage.getItem(legacyKey)||'null');
  if(saved&&(manager||saved.target===team[active]?.target)&&api.agents().some(a=>a.id===saved.target)){
   if(!manager)sessionStorage.removeItem(legacyKey);
   $('worker').value=saved.target;$('worker').onchange();taskTurn=saved.turn;
   $('task').value=saved.text;$('task').dispatchEvent(new Event('input'));
   $('receipt').textContent=officeText('已恢复未发送草稿，请核对后点击派发。');api.open();
  }
 }
 function ready(){
  if(!first){showApproval();return}
  first=false;syncModel();restoreDraft();
  if(!manager&&!api.agents().length){configure(active);return}
  if(sessionStorage.resumeVoice===active){delete sessionStorage.resumeVoice;$('call').click()}
  if(manager&&params.has('project')){history.replaceState(null,'','/?actor=lalo');project();return}
  if(showApproval())return;
  if(!manager&&params.has('report'))report();
  if(manager&&members.length){
   const waiting=api.agents().filter(a=>a.status==='waiting_approval');
   say(waiting.length?officeText('老板，{0}在等您审批。可以叫员工过来，或去会议室听项目进度。',waiting.map(a=>a.name).join(officeText('、'))):officeText('老板，要叫{0}过来汇报吗？',members[0].name));
  }
  if(manager&&$('binding').open&&all.length&&source()==='scan'&&!$('query').value&&!$('alias').value){
   $('source').value='existing';loadSource();
  }
 }
 window.officeGame={materials:(path,body)=>api.call(path,body),projectName,states,project,announce,decisionDone,deferDecision,stopReading,mount:context=>api=context,start,update,control,
  logText(text){trace('老板打字',text)},
  submitting(a){
   armed=null;taskTurn||=crypto.randomUUID();
   saveDraft();sessionStorage['job:'+a.id]=taskTurn;
   return taskTurn;
  },
  submitted(){saveDraft()},
  failed(message){feedback(message)},ready,syncModel,visit,invite,enter,draft,route,inspection,
  choose:id=>manager?id:team[active]?.target,
  byTarget:id=>byId(id)?visit(byId(id).actor):say(officeText('这个会话还没有绑定员工。')),
  sent(a,status){
   if(status==='native_queued'){
    feedback(a.name+' '+officeText('的任务已在 Codex 原窗口排队，等待执行。'));return;
   }
   const queued=status==='queued_in_mcp_inbox';
   feedback(a.name+(queued?' '+officeText('的任务已送达，请在原对话领取。'):' '+officeText('的任务已交给后台。可以继续听汇报或回到 Lalo。')));
   if(!manager){$('summary').hidden=true;invitation=latest=null;$('invite').hidden=true}
  }};
})();
