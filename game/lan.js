const actor=window.officeActor;
import {installLive} from './live.js';
const $=id=>document.getElementById(id);
document.body.classList.add('lan');
document.body.dataset.actor=actor;
document.body.style.setProperty('--scene','url(/media/'+actor+'.png)');
document.body.style.setProperty('--expression','url(/media/'+actor+'-expression.png)');
$('stage').remove();
$('room').innerHTML='<div id="portrait"><div id="eyes"></div><div id="lips"><div id="rounded"></div></div></div>';
$('chip').childNodes[1].textContent=actor==='lalo'?'Lalo · '+officeText('秘书')+' ':window.portraitName+' ';
const volume=installLive(speak);
$('line').textContent=actor==='lalo'?officeText('老板，先听团队进展，还是安排新任务？'):officeText('老板，今天的进展整理好了。要听我汇报吗？');
$('zoom').onclick=()=>{const close=$('room').classList.toggle('close');$('zoom').setAttribute('aria-pressed',String(close))};
const freq=new Uint8Array(512), spectrum={}, lips=$('lips'), round=$('rounded');
round.style.backgroundImage='url(/media/'+actor+'-round.png)';
const clamp=x=>Math.max(0,Math.min(1,x));
function peak(from,to){
 let value=0;
 for(let i=Math.ceil(from/spectrum.binHz);i*spectrum.binHz<to;i++)value=Math.max(value,freq[i]);
 return value;
}
let aperture=0,rounding=0,last=performance.now();
function tick(now){
 const dt=Math.min(80,now-last);last=now;
 const level=volume(freq,spectrum);
 let target=0, vowel=0;
 if(level>.045){
  // Voiced energy opens the jaw. Sibilants call for a narrower aperture.
  const low=peak(170,850),mid=peak(1050,2600),high=peak(3500,7200);
  target=.93*clamp((level-.045)/.82)**.72*(1-.62*clamp((high-low+10)/65));
  vowel=.75*clamp((low-mid-22)/55);
 }
 aperture+=(target-aperture)*(1-Math.exp(-dt/(target>aperture?37:53)));
 rounding+=(vowel-rounding)*(1-Math.exp(-dt/72));
 if(aperture<.008)aperture=0;
 lips.style.opacity=aperture.toFixed(3);
 round.style.opacity=rounding.toFixed(3);
 if(aperture || document.body.dataset.mode==='talk')requestAnimationFrame(tick);
 else running=false;
}
let running=false;
function speak(mode){
 document.body.dataset.mode=mode;
 if(mode==='talk'&&!running){running=true;last=performance.now();requestAnimationFrame(tick)}
}
function blink(){
 $('eyes').animate([{opacity:0},{opacity:1,offset:.28},{opacity:1,offset:.6},{opacity:0}],{duration:158});
 setTimeout(blink,2700+Math.random()*3600);
}
setTimeout(blink,2400);