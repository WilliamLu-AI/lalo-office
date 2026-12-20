(()=>{
 const $=id=>document.getElementById(id);
 window.installMonitor=({call,actor})=>{
  const toggle=document.createElement('button');
  toggle.id='traceToggle';toggle.textContent=officeText('对话记录');
  $('team').append(toggle);
  document.body.insertAdjacentHTML('beforeend',`
   <dialog id="tracePanel" aria-label="${officeText('对话记录')}">
    <header><strong>${officeText('对话记录')}</strong><button id="traceClose">${officeText('关闭')}</button></header>
    <p>${officeText('只保存在本机，保留最近 2,000 条文字事件，不保存录音。清空记录不会停止任务。')}</p>
    <div class="traceTools"><label><input type="checkbox" id="logging">${officeText('记录对话与操作')}</label>
    <input type="search" id="traceFilter" aria-label="${officeText('搜索记录')}" placeholder="${officeText('搜索员工或对话内容')}">
    <label><input type="checkbox" id="traceDiagnostics">${officeText('显示诊断信息')}</label><button id="traceMore">${officeText('更早')}</button><button id="traceClear">${officeText('清空')}</button></div>
    <small id="traceInfo"></small><section id="traceRows"></section>
   </dialog>`);
  let rows=[],timer,revision=0;
  function draw(){
   const q=$('traceFilter').value.toLowerCase().trim(), root=$('traceRows'),fragment=document.createDocumentFragment();
   const diagnostics=$('traceDiagnostics').checked;
   for(const row of rows){
    const when=new Date(row.stamp*1000).toLocaleString(document.documentElement.lang,{hour12:false});
    const meta=diagnostics?[when,row.name,officeText(row.kind),row.target?.slice(-6),row.turn].filter(Boolean).join(' · '):
     when+' · '+(row.kind==='角色回答'?row.name:officeText('你')+' → '+row.name);
    if(q&&!(meta+' '+row.detail).toLowerCase().includes(q))continue;
    const box=document.createElement('article'),label=document.createElement('small'),body=document.createElement('div');
    label.textContent=meta;body.textContent=row.detail;
    box.dataset.kind=row.kind;box.append(label,body);fragment.append(box);
   }
   $('traceInfo').textContent=fragment.childElementCount?fragment.childElementCount+' '+officeText('条 · 最新在前'):q?officeText('没有找到匹配的记录'):officeText('当前没有对话记录');
   root.replaceChildren(fragment);
  }
  async function load(older=false){
   const ticket=++revision;
   try{
    const data=await call('trace?'+new URLSearchParams({before:older?rows.at(-1)?.id||0:0,dialogue:!$('traceDiagnostics').checked}));
    if(ticket!==revision)return;
    $('logging').checked=data.enabled;
    if(!older&&rows.length&&rows[0].id===data.rows[0]?.id)return;
    rows=older?rows.concat(data.rows):data.rows.concat(rows.filter(r=>r.id<(data.rows.at(-1)?.id||0))).slice(0,2000);
    $('traceMore').disabled=rows.length>=2000||data.rows.length<100;
    draw();
   }catch(e){$('traceInfo').textContent=e.message}
  }
  async function config(clear){
   if(clear&&!confirm(officeText('清空本机游戏端全部调试记录？')))return;
   try{
    await call('trace/config?enabled='+$('logging').checked+'&clear='+clear,{});
    if(clear){rows=[];draw()}
    await load();
   }catch(e){$('traceInfo').textContent=e.message}
  }
  function changeView(){
   rows=[];$('traceRows').replaceChildren();$('traceInfo').textContent=officeText('正在读取记录…');
   $('traceMore').disabled=true;load();
  }
  toggle.onclick=()=>{$('traceDiagnostics').checked=false;$('tracePanel').showModal();changeView();timer=setInterval(()=>load(),2000)};
  $('tracePanel').onclose=()=>clearInterval(timer);
  $('traceClose').onclick=()=>$('tracePanel').close();
  $('logging').onchange=()=>config(false);$('traceClear').onclick=()=>config(true);
  $('traceMore').onclick=()=>load(true);$('traceFilter').oninput=draw;$('traceDiagnostics').onchange=changeView;
  return (kind,detail='',turn='',target='')=>fetch('/work/trace',{method:'POST',keepalive:true,
   headers:{'Content-Type':'application/json','X-Office-Token':window.officeProtocol},
   body:JSON.stringify({actor,target,turn,kind,detail:String(detail).slice(0,4500)})}).catch(()=>{toggle.title=officeText('记录写入失败')});
 };
})();
