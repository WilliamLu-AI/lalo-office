// The room consumes lalo.presentation/1. Jobs survive closing the room.
window.prepareMaterials=({board,dialog,nav,brief,signal,project,pause})=>{
 const call=officeGame.materials;
 const storage='meeting:'+brief.actor+':'+brief.target;
 const last=sessionStorage[storage],pending=sessionStorage[storage+':pending'];
 let version=0,job,url;
 const button=(name,fn)=>{
  const b=document.createElement('button');b.type='button';b.textContent=name;b.onclick=fn;return b;
 };
 const menu=button(officeText('会议材料'),()=>panel(officeText('选择要投屏的内容')));
 menu.id='materialMenu';nav.append(menu);
 function panel(message){
  ++version;pause();dialog.dataset.preparing='true';
  board.innerHTML=`<div class="materials"><small>${officeText('会议室')}　 /　 ${officeText('材料 Agent')}</small><h2>${officeText('准备汇报材料')}</h2><p role="status"></p><div></div><form><input maxlength="1000" aria-label="${officeText('演示主题或流程')}" placeholder="${officeText('输入汇报内容，或输入 客户端 → 网关 → 服务')}"><button>${officeText('生成')}</button></form><section></section></div>`;
  const body=board.firstChild;
  body.querySelector('p').textContent=message;
  body.querySelector('div').append(
   button(officeText('工作汇报'),()=>start('work')),
   button(officeText('任务图片'),()=>start('images')),
   button(officeText('架构与流程'),()=>start('flow',body.querySelector('input').value.trim())),
   button(officeText('十一幅原画'),()=>start('gallery')));
  const form=body.querySelector('form');
  form.onsubmit=e=>{
   e.preventDefault();const text=form.querySelector('input').value.trim();
   if(text){if(/架构图|流程图|→|->|=>/.test(text))start('flow',text);else start('work',text,text)}
  };
  const section=body.querySelector('section');
  const previous=last;
  if(job)section.append(button(officeText('继续投屏'),()=>show(job)),button(officeText('保存演示文档'),download));
  if(previous&&previous!==job?.id)section.append(button(officeText('上次材料'),()=>start('', '', '',previous)));
  if(pending&&pending!==previous&&pending!==job?.id)section.append(button(officeText('查看之前的备稿'),()=>start('', '', '',pending)));
  section.append(button(officeText('示例 · 备稿流程'),()=>start('flow',officeText('员工汇报 → 材料 Agent → 演示文档 → 会议室投屏 → 逐页讲解'))));
 }
 function download(){
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([JSON.stringify(job.document,null,2)],{type:'application/json'}));
  a.download='lalo-presentation.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
 }
 function show(result){
  if(result.document.protocol!=='lalo.presentation/1')throw Error(officeText('当前版本无法展示此文档。'));
  job=result;sessionStorage[storage]=job.id;
  delete dialog.dataset.preparing;project(job.document);
 }
 async function start(mode,topic='',evidence='',previous=''){
  panel(officeText('正在收集资料…'));
  const id=version,stale=()=>signal.aborted||id!==version;
  try{
   let result=previous?await call('materials/'+previous):await call('materials',{...brief,topic,mode,evidence});
   if(!previous&&!stale())sessionStorage[storage+':pending']=result.id;
   while(!stale()){
    if(['ready','failed'].includes(result.status)&&sessionStorage[storage+':pending']===result.id)sessionStorage.removeItem(storage+':pending');
    if(result.status==='ready')return show(result);
    if(result.status==='failed')throw Error(result.error);
    board.querySelector('[role=status]').textContent=result.status==='writing'?officeText('正在编排画面，撰写逐页讲稿…'):officeText('正在收集资料…');
    await new Promise(r=>setTimeout(r,400));
    if(!stale())result=await call('materials/'+result.id);
   }
  }catch(e){if(!stale())panel(e.message)}
 }
 async function image(page){
  const img=document.createElement('img');img.className='projectedImage';img.alt=page.title;
  board.append(img);
  img.onclick=()=>{if(img.requestFullscreen)img.requestFullscreen().catch(()=>{})};
  try{
   const r=await fetch('/work/materials/'+job.id+'/assets/'+page.asset,{headers:{'X-Office-Token':officeProtocol},signal});
   if(!r.ok)throw Error();
   const blob=await r.blob();if(!img.isConnected)return;
   URL.revokeObjectURL(url);url=URL.createObjectURL(blob);img.src=url;await img.decode();
  }catch{if(img.isConnected)img.replaceWith(officeText('图片不可用，请检查素材后重新备稿。'))}
 }
 signal.addEventListener('abort',()=>{menu.remove();delete dialog.dataset.preparing;URL.revokeObjectURL(url)},{once:true});
 start('auto',brief.topic,brief.evidence);
 return {image};
};
