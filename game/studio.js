import * as T from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import {installLive} from './live.js';
const $=s=>document.getElementById(s), {min,max,sin,cos,exp,sqrt}=Math;
const renderer=new T.WebGLRenderer({canvas:$('stage'),alpha:true,antialias:true});
const scene=new T.Scene(),cam=new T.PerspectiveCamera(31,1,.01,20);
function resize(){cam.aspect=innerWidth/innerHeight;cam.updateProjectionMatrix();renderer.setPixelRatio(min(devicePixelRatio,1.5));renderer.setSize(innerWidth,innerHeight)}
onresize=resize;resize();
new ResizeObserver(()=>{
 const canvas=$('stage');
 if(canvas.clientHeight){
  cam.aspect=canvas.clientWidth/canvas.clientHeight;
  cam.updateProjectionMatrix();
 }
}).observe($('stage'));
const actor=new T.Group();scene.add(actor);
const vec=()=>new T.Vector3();
function light(color,power,x,y,z){
 const l=new T.DirectionalLight(color,power);l.position.set(x,y,z);scene.add(l)
}
scene.add(new T.HemisphereLight(0xfff5eb,0xd6b9ad,.92));
light(0xffeee2,2.17,-3,3,4);light(0xffbe77,3.75,-3,1,-2);light(0xcadfff,.54,4,1,3);light(0xffe3c6,1.1,3,3,-3);
let chair,point=0;
let mixer,rig,head,eyeL,eyeR,faces=[],height=1.63,depth=.08,actions={},current,ready=false;
const neutral=new T.Quaternion(),tmpQ=new T.Quaternion(),gaze=new T.Quaternion(),offset=new T.Euler();
const bone=name=>rig.getObjectByName('mixamorig'+name);
async function prepare(){
 const data=await new GLTFLoader().loadAsync(window.modelURL);
 rig=data.scene;actor.add(rig);
 rig.traverse(o=>{
  if(!o.isMesh)return;
  o.visible=['Body','Hair','Outfit_original','Skin_original','Shoes'].includes(o.name);
  if(o.visible&&o.morphTargetDictionary?.jawOpen!==undefined)faces.push(o);
  o.frustumCulled=false;
  if(o.name==='Hair'){o.material=new T.MeshBasicMaterial({map:o.material.map,color:0xddd6d1,alphaTest:.015,transparent:true,depthWrite:false,side:T.DoubleSide})}
 });
 mixer=new T.AnimationMixer(rig);
 for(const clip of data.animations)actions[clip.name]=mixer.clipAction(clip);
 current=actions.Idle;current.play();mixer.update(.1);rig.updateMatrixWorld(true);
 head=bone('Head');eyeL=bone('LeftEye');eyeR=bone('RightEye');
 head.getWorldQuaternion(neutral);
 const eyes=eyeL.getWorldPosition(vec()).lerp(eyeR.getWorldPosition(vec()),.5);

 height=eyes.y;depth=eyes.z;
 chair=new T.Mesh(new RoundedBoxGeometry(.61,.69,.14,6,.068),new T.MeshStandardMaterial({color:0x233c38,roughness:.78}));chair.position.set(0,height-.39,depth-.36);scene.add(chair);
 ready=true;document.body.classList.add('loaded')
}
function shape(key,value){
 for(const o of faces){const i=o.morphTargetDictionary[key];if(i!==undefined)o.morphTargetInfluences[i]=value}
}
function pair(name,value){shape(name+'Left',value);shape(name+'Right',value)}
// Aim the upper arm and forearm from their animated pose, in world space.
const armPose=new Map();
function aim(part,child,direction,weight){
 const a=bone(part),b=bone(child);
 if(!a||!b)return;
 armPose.set(a,a.quaternion.clone());
 const axis=b.getWorldPosition(vec()).sub(a.getWorldPosition(vec())).normalize();
 const rotation=new T.Quaternion().setFromUnitVectors(axis,direction.normalize());
 const target=a.parent.getWorldQuaternion(new T.Quaternion()).invert()
  .multiply(rotation).multiply(a.getWorldQuaternion(new T.Quaternion()));
 a.quaternion.slerp(target,weight);a.updateMatrixWorld(true);
}
function animate(dt,t,open,round,blink,eye,look,att,age){
 if(!ready)return;
 const slides=window.officeSlides;
 const presenting=!!slides?.active;
 chair.visible=!presenting&&!window.officeTeam;
 for(const [bone,pose] of armPose)bone.quaternion.copy(pose);
 armPose.clear();
 const cue=presenting?Math.max(0,1-(performance.now()-slides.cue)/2300):0;
 point+=(Math.min(1,cue*2.5)-point)*(1-exp(-6*dt));
 const wanted=actions[mode==='talk'?'Talk':mode==='think'?'Think':'Idle'];
 if(wanted!==current){current.fadeOut(.52);wanted.reset().fadeIn(.52).play();current=wanted}
 for(const part of [head,eyeL,eyeR]){
  if(part.userData.original)part.quaternion.copy(part.userData.original)
 }
 mixer.update(dt);
 for(const part of [head,eyeL,eyeR]){
  part.userData.original??=new T.Quaternion();
  part.userData.original.copy(part.quaternion);
 }
 // Stabilize mocap towards the visitor, leaving some conversational glances.
 rig.updateMatrixWorld(true);
 const nod=att*.066*exp(-age*.82)*sin(age*6.8);
 if(point>.001){
  aim('LeftArm','LeftForeArm',new T.Vector3(.53,-.79,.29),point);
  aim('LeftForeArm','LeftHand',new T.Vector3(.40,.72+.1*sin(t*3),.68),point);
 }
 const yaw=point*.47+mx*.125+look*.15+.017*sin(t*1.42);
 offset.set(my*.075+nod-.064*look+.012*sin(t*1.8),yaw,att*.053-.075*look+.015*cos(t*.85),'YXZ');
 gaze.setFromEuler(offset).multiply(neutral);
 head.parent.getWorldQuaternion(tmpQ).invert();
 head.quaternion.slerp(tmpQ.multiply(gaze),.73-.22*look);
 head.updateMatrixWorld(true);
 for(const [i,ball] of [eyeL,eyeR].entries()){
  const q=ball.getWorldQuaternion(new T.Quaternion());
  offset.set(my*.048-.065*look,.014*sin(2*t)+eye*.003+mx*.057+(i?1:-1)*.016,0);
  ball.parent.getWorldQuaternion(tmpQ).invert();
  ball.quaternion.copy(tmpQ.multiply(gaze.setFromEuler(offset)).multiply(q));
 }
 pair('eyeBlink',blink);pair('eyeSquint',.05+.1*att);
 pair('mouthSmile',.32+.09*att-.27*look-.13*open);
 shape('jawOpen',open*.55);shape('mouthPucker',round*.45);
 shape('mouthFunnel',round*.22);pair('mouthLowerDown',open*.19);pair('mouthUpperUp',open*.13);
 pair('mouthStretch',open*(1-round)*.18);shape('browInnerUp',att*.12+open*.11);
 pair('browDown',look*.28);pair('browOuterUp',.08+open*.13);
 const distance=(presenting?(window.officeTeam?2.95:2.42):1.27-.49*zoom)*max(1,.8/cam.aspect);
 cam.position.set(0,height+.012,depth+distance);
 cam.lookAt(0,height-(presenting ? .429 : .138-.084*zoom),depth);
}
prepare().catch(e=>{$('line').textContent=officeText('模型加载失败，请刷新页面。');console.error(e.message)});
const lines=[officeText('老板，上午好！我来汇报一下进度。'),officeText('语音消息的顺序已经修好了。'),officeText('十九项测试，全部通过。'),officeText('要不要我现在演示一下？')];
let started=0,ctx,analyser,source,buffers,seq=0,mode='idle',began=0,zoom=0,near=false,drag=false,angle=0,mx=0,my=0,previousX=0;
const freq=new Uint8Array(512);
function state(m){
 seq++;if(source){source.onended=null;source.stop();source=null}
 mode=m;began=performance.now()/1000;
 $('play').lastElementChild.textContent=m==='talk'?officeText('打断汇报'):officeText('开始汇报');
 $('icon').setAttribute('d',m==='talk'?'M6 5H18V19H6Z':'M6 4L20 12L6 20Z');
 $('state').textContent={talk:officeText('汇报中'),think:officeText('思考中'),listen:officeText('倾听中'),idle:officeText('待命中')}[m];
 $('line').textContent={talk:lines[0],think:officeText('让我想一想…'),listen:officeText('我在听。'),idle:officeText('老板，准备好听今天的汇报了吗？')}[m];
 for(let id of ['think','listen'])$(id).setAttribute('aria-pressed',m===id)
}
async function play(){
 if(mode==='talk'){state('listen');return}
 state('talk');let ticket=seq;
 try{
 if(!ctx){ctx=new AudioContext();analyser=ctx.createAnalyser();analyser.fftSize=1024;analyser.smoothingTimeConstant=.42;analyser.connect(ctx.destination)}
 await ctx.resume();
 buffers??=Promise.all(lines.map(async(_,i)=>ctx.decodeAudioData(await (await fetch(window.clips[i])).arrayBuffer())));
 const clips=await buffers;
 function next(i){if(ticket!==seq)return;if(i===clips.length){state('idle');$('line').textContent=officeText('等你拍板。');return}
 $('line').textContent=lines[i];source=ctx.createBufferSource();source.buffer=clips[i];source.connect(analyser);source.onended=()=>{source=null;setTimeout(()=>next(i+1),120)};started=ctx.currentTime;source.start()}
 next(0)
 }catch(e){state('idle');$('line').textContent=officeText('声音加载失败，请重新打开页面。');console.error(e)}
}
$('play').onclick=play;for(let id of ['listen','think'])$(id).onclick=()=>state(mode===id?'idle':id);
$('zoom').onclick=()=>{near=!near;$('zoom').setAttribute('aria-pressed',near)};
const canvas=$('stage');canvas.onpointerdown=e=>{drag=true;previousX=e.clientX;canvas.setPointerCapture(e.pointerId)};
canvas.onpointermove=e=>{mx=e.clientX/innerWidth*2-1;my=e.clientY/innerHeight*2-1;if(drag){angle=max(-.75,min(.75,angle+(e.clientX-previousX)*.006));previousX=e.clientX}};
canvas.onlostpointercapture=()=>drag=false;canvas.onpointerleave=()=>{mx=my=0};
const liveLevel=window.officeProtocol?installLive(m=>{
 if(mode!==m){mode=m;began=performance.now()/1000}
}):null;
let last=0,open=0,round=0,look=0,att=0,eye=0,nextBlink=1.6,blinkAt=-3,smile=.7,prevPaint=-1;
function tick(ms){
 requestAnimationFrame(tick);const t=ms*.001,dt=min(.08,t-last),age=t-began;last=t;
 const smooth=(a,b,s=6)=>a+(b-a)*(1-exp(-s*dt));
 zoom=smooth(zoom,+near);if(!drag)angle=smooth(angle,0,2.8);
 actor.rotation.y=window.officeSlides?.active ? .12+point*.1 : angle;
 let power=0,vowel=0;
 if(mode==='talk'&&source){analyser.getByteFrequencyData(freq);
 const clip=source.buffer,pcm=clip.getChannelData(0),offset=Math.floor((ctx.currentTime-started)*clip.sampleRate);
 for(let i=0;i<1024;i++)power+=(pcm[offset+i-256]||0)**2;power=min(1,sqrt(power/1024)*6.8);
 }
 if(liveLevel)power=liveLevel(freq);
 if(power>0){
 let low=0,high=0;for(let i=3;i<39;i++){if(i<13)low+=freq[i];else high+=freq[i]}
 vowel=min(1,max(0,(low/(high+.1)-.35)*1.6))}
 open=smooth(open,power,power>open?35:24);round=smooth(round,vowel*min(1,open*4),22);
 look=smooth(look,+(mode==='think'));att=smooth(att,+(mode==='listen'));smile=smooth(smile,.74-.64*look+.18*att);
 if(t>nextBlink){blinkAt=t;nextBlink=t+2.1+Math.random()*3}
 let blink=max(0,1-Math.abs(t-blinkAt-.093)/.093);
 eye=smooth(eye,(sin(t*2.7)>.89?4:0)+look*12+mx*9,17);
 animate(dt,t,open,round,blink,eye,look,att,age);
 renderer.render(scene,cam)
}
requestAnimationFrame(tick);
