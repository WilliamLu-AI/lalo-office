import {openMicrophone,sendMicrophoneFrame} from '../web/microphone.js';
const $=id=>document.getElementById(id);
// Static keys only. Insert names and task content as text after translation.
window.officeText=(key,...args)=>{
 const value=Object.hasOwn(window.officeMessages||{},key)?window.officeMessages[key]:key;
 return args.length?value.replace(/\{(\d+)\}/g,(_,i)=>args[i]):value;
};
export function installLive(pose){
 const nav=document.querySelector('nav'), label=document.querySelector('#caption b');
 $('play').hidden=$('listen').hidden=$('think').hidden=true;
 nav.insertAdjacentHTML('afterbegin',`
 <button id="call"><svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/></svg><span>${officeText('开始对话')}</span></button>
 <button id="type">${officeText('打字')}</button>`);
 nav.insertAdjacentHTML('beforebegin',`<form id="compose" hidden><input maxlength="1000" id="text" autocomplete="off" placeholder="${officeText('和 Codex 说点什么…')}" aria-label="${officeText('发给数字员工')}"><button>${officeText('发送')}</button></form>`);
 nav.insertAdjacentHTML('afterend',`<small id="note">${officeText('开启后语音或文字将发送至阿里云百炼 · 可能产生费用')}</small>`);
 const style=document.createElement('style');
 style.textContent=`
 [hidden]{display:none!important}footer{bottom:2.5%;gap:12px}
 #caption{max-width:min(760px,90vw);padding:8px 16px;line-height:1.55;background:#1e171166;border-radius:16px;backdrop-filter:blur(10px)}
 #line{overflow-wrap:anywhere}#note{font-size:12px;text-shadow:0 1px 4px black;color:#fff8e9}
 #compose{display:flex;pointer-events:auto;background:#231e1bed;border:1px solid #fff6;border-radius:24px;padding:3px}
 #text{background:none;color:white;font:inherit;border:0;outline:0;padding:0 16px;width:min(55vw,320px);user-select:text}
 #text::placeholder{color:#ddd}#call,#compose button{background:#ffdfac;color:#412818;font-weight:bold}
 #call.active{background:#9f4035;color:white}button:disabled{opacity:.45;cursor:default}
 #chip[data-on=yes] i{background:#95ffba;box-shadow:0 0 12px #70ffb1}
 @media(max-width:540px){#note{max-width:90vw;text-align:center}#caption{font-size:15px}}`;
 document.head.append(style);
 let live=null;
 const name=window.portraitName||'Codex';
 $('text').placeholder=officeText('和{0}说点什么…',name);
 const show=(text,who=window.portraitName||name)=>{window.officeSlides?.caption(text,who);label.textContent=who;$('line').textContent=text.length>85?'…'+text.slice(-84):text};
 const status=(s,text)=>{window.officeSlides?.status(s);pose(s);$('state').textContent=text};
 function silence(r){
  r.skip=true;
  for(const n of r.nodes){n.onended=null;n.stop();n.disconnect()}
  r.nodes.clear();r.until=0;
 }
 function end(reason=officeText('对话已结束，随时可以再聊。')){
  const r=live;live=null;
  if(r){clearTimeout(r.timer);clearTimeout(r.pause);r.mic?.stop();silence(r);r.ws?.close();r.ctx.close().catch(()=>{})}
  status('idle',officeText('待命中'));show(reason);
  $('call').classList.remove('active');$('call').querySelector('span').textContent=officeText('开始对话');
  $('chip').dataset.on='no';$('note').textContent=officeText('开启后语音或文字将发送至阿里云百炼 · 可能产生费用');
 }
 function listen(r){
   status('listen',r.voice?officeText('倾听中'):officeText('等待输入'));
 }
 function chunk(r,e){
  const raw=Uint8Array.from(atob(e.pcm),c=>c.charCodeAt(0)),pcm=new Int16Array(raw.buffer);
  const b=r.ctx.createBuffer(1,pcm.length,e.rate),ch=b.getChannelData(0);
  for(let i=0;i<pcm.length;i++)ch[i]=pcm[i]/32768;
  const node=r.ctx.createBufferSource();node.buffer=b;node.connect(r.analyser);
  const time=Math.max(r.ctx.currentTime+.02,r.until);r.until=time+b.duration;r.nodes.add(node);
  node.onended=()=>{r.nodes.delete(node);node.disconnect();if(live===r&&!r.nodes.size&&r.done)listen(r)};
  node.start(time);if(r.nodes.size===1)status('talk',officeText('说话中'));
 }
 function sendText(r,text){
  if(!r.ready){r.pending=text;return}
  silence(r);r.ws.send(JSON.stringify({type:'cancel'}));r.ws.send(JSON.stringify({type:'text',text}));
  show(text,officeText('你'));status('think',officeText('思考中'));
 }
 function receive(r,e){
  switch(e.type){
   case 'control':
    r.handled=e.turn;silence(r);listen(r);window.officeGame.control(e.command,e.turn);break;
   case 'inspection':window.officeGame?.inspection(e);break;
   case 'enter_meeting':window.officeGame?.enter();break;
   case 'summon':window.officeGame?.visit(e.actor,true);break;
   case 'scene':window.dispatchEvent(new CustomEvent('office-scene',{detail:{...e,chat:true}}));break;
   case 'draft':case 'brief':window.dispatchEvent(new CustomEvent('office-work',{detail:e}));break;
   case 'ready':
    clearTimeout(r.timer);r.ready=true;syncBoard();$('chip').dataset.on='yes';listen(r);
    show(r.voice?officeText('我在听，直接说就好。'):officeText('打字发给我，我会用语音回答。'));
    if(r.pending)sendText(r,r.pending);break;
   case 'interrupted':
    window.officeSlides?.interrupt();
    window.officeGame?.stopReading();
    clearTimeout(r.pause);r.answer='';silence(r);listen(r);show(officeText('正在听…'),officeText('你'));break;
   case 'thinking':
    status('think',officeText('思考中'));clearTimeout(r.pause);
    r.pause=setTimeout(()=>{if(live===r&&r.skip){listen(r);show(officeText('我在听，你可以继续说。'))}},6500);
    break;
   case 'transcript':if(!(r.handled&&r.handled===e.turn)&&!r.answer)show(e.text,officeText('你'));break;
   case 'turn_started':if(r.handled&&e.turn===r.handled)break;clearTimeout(r.pause);r.skip=false;r.done=false;r.answer='';break;
   case 'answer_partial':case 'answer':if(!r.skip){r.answer=e.text;show(e.text)}break;
   case 'audio':if(!r.skip)chunk(r,e);break;
   case 'audio_end':r.done=true;if(!r.nodes.size&&!r.skip)listen(r);break;
   case 'error':end(e.message);break;
  }
 }
 async function start(voice,text){
  const r={ctx:new AudioContext(),voice,nodes:new Set(),until:0,skip:true,pending:text};
  live=r;r.analyser=r.ctx.createAnalyser();r.analyser.fftSize=1024;r.analyser.smoothingTimeConstant=.35;r.analyser.connect(r.ctx.destination);
  $('call').classList.add('active');$('call').querySelector('span').textContent=officeText('结束对话');
  status('listen',officeText('连接中'));show(voice?officeText('请允许麦克风访问，准备好后就能说话。'):officeText('正在连接…'));
  try{
   await r.ctx.resume();if(live!==r)return;
   if(voice){
    const mic=await openMicrophone(r.ctx,{channelCount:1,isCurrent:()=>live===r,
      onFrame:data=>{if(live===r&&r.ready)sendMicrophoneFrame(r.ws,data,()=>end(officeText('网络积压，请重新连接。')))},
      onEnded:()=>{if(live===r)end(officeText('麦克风已断开。'))}});
    if(live!==r){mic?.stop();return}r.mic=mic;
   }
   $('note').textContent=voice?officeText('麦克风已开启 · 可以随时插话 · 点击结束对话关闭麦克风'):officeText('文字对话中 · 麦克风已关闭');
   show(officeText('正在连接百炼…'));
   r.timer=setTimeout(()=>{if(live===r)end(officeText('连接超时，请重新开始。'))},18000);
   r.ws=new WebSocket('ws://'+location.host+'/talk?actor='+encodeURIComponent(window.officeActor||'studio'),window.officeProtocol);
   r.ws.onmessage=m=>{if(live===r)receive(r,JSON.parse(m.data))};
   r.ws.onclose=()=>{if(live===r)end(officeText('连接已结束，请重新开始对话。'))};
  }catch(e){if(live===r)end(r.voice&&!r.mic?officeText('无法打开麦克风，请检查权限，或点“打字”聊天。'):officeText('连接失败，请重试。'))}
 }
 let boardContext='';
 function syncBoard(){
  if(live?.ready)live.ws.send(JSON.stringify({type:'presentation_context',text:boardContext}));
 }
 window.officeVoice={
  pose,
  get active(){return !!live},
  get microphone(){return !!live?.voice},
  get audible(){return !!live?.nodes.size},
  context(text){if(text!==boardContext){boardContext=text;syncBoard()}},
  ask(text,context){
   this.context(context);
   if(text){if(live)sendText(live,text);else start(false,text)}
   else if(!live?.voice){if(live)end();start(true)}
  },
  interrupt(){
   const r=live;
   if(!r?.ready||r.skip||(r.done&&!r.nodes.size))return;
   silence(r);r.ws.send(JSON.stringify({type:'cancel'}));listen(r);show(officeText('你接着说。'));
  },
  stop(){if(live)end()}
 };
 $('call').onclick=()=>live?end():start(true);
 $('type').onclick=()=>{const f=$('compose');f.hidden=!f.hidden;if(!f.hidden)$('text').focus()};
 $('compose').onsubmit=e=>{e.preventDefault();const text=$('text').value.trim();if(!text)return;
 if(live&&!live.ready&&live.pending)return;
 $('text').value='';if(live)sendText(live,text);else start(false,text)};
 window.addEventListener('office-reply',e=>{
  if(live?.ready)sendText(live,officeText('我的方案选择是：')+e.detail);
 });
 window.addEventListener('pagehide',()=>end());
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&live)end()});
 show(officeText('老板，今天想聊点什么？'));
 const pcm=new Float32Array(1024);
 return (freq,spectrum)=>{
  if(window.officeSlides?.fallback||window.officeGame?.speaking){
   const t=performance.now()/1000;
   if(spectrum)spectrum.binHz=24;
   freq.fill(0);freq[15]=170;freq[60]=140;
   return .38+.26*Math.sin(28*t)+.11*Math.sin(17*t);
  }
  const speech=window.officeSlides?.analyser;
  if(!speech&&(!live||live.skip||!live.nodes.size))return 0;
  const analyser=speech||live.analyser;
  analyser.getFloatTimeDomainData(pcm);analyser.getByteFrequencyData(freq);
  if(spectrum)spectrum.binHz=analyser.context.sampleRate/analyser.fftSize;
  let sum=0;for(const x of pcm)sum+=x*x;
  return Math.min(1,Math.sqrt(sum/pcm.length)*7.8);
 };
}