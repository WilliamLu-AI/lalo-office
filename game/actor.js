import {installLive} from './live.js';
import * as T from 'three';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
const $=id=>document.getElementById(id),pi=Math.PI,{sin,cos,sqrt,exp,max,min}=Math,V=(...a)=>new T.Vector3(...a);
const renderer=new T.WebGLRenderer({canvas:$('stage'),alpha:true,antialias:true});
const scene=new T.Scene(),cam=new T.PerspectiveCamera(31,1,.05,35);
function resize(){cam.aspect=innerWidth/innerHeight;cam.updateProjectionMatrix();renderer.setPixelRatio(min(devicePixelRatio,1.6));renderer.setSize(innerWidth,innerHeight)}
onresize=resize;resize();
new ResizeObserver(()=>{
 const canvas=$('stage');
 if(canvas.clientHeight){
  cam.aspect=canvas.clientWidth/canvas.clientHeight;
  cam.updateProjectionMatrix();
 }
}).observe($('stage'));
const group=(parent,x=0,y=0,z=0)=>{let g=new T.Group();parent.add(g);g.position.set(x,y,z);return g};
function mat(color,roughness=.68,metalness=0){return new T.MeshStandardMaterial({color,roughness,metalness,side:T.DoubleSide})}
function put(p,g,m,x=0,y=0,z=0){let o=new T.Mesh(g,m);o.position.set(x,y,z);p.add(o);return o}
const orb=(p,m,x,y,z,a,b,c)=>{let o=put(p,new T.SphereGeometry(1,40,28),m,x,y,z);o.scale.set(a,b,c);return o};
const box=(p,m,x,y,z,a,b,c,r)=>put(p,new RoundedBoxGeometry(a,b,c,4,r),m,x,y,z);
function tube(p,m,points,r){let curve=new T.CatmullRomCurve3(points.map(a=>V(...a)));return put(p,new T.TubeGeometry(curve,28,r,10,false),m)}
function surface(n,k,fn){
 const pos=[],uv=[],idx=[];for(let j=0;j<=k;j++)for(let i=0;i<=n;i++){
 const u=i/n,v=j/k;pos.push(...fn(u,v));uv.push(u,v);
 if(i<n&&j<k){let a=j*(n+1)+i,b=a+n+1;idx.push(a,a+1,b,b,a+1,b+1)}}
 const g=new T.BufferGeometry();g.setAttribute('position',new T.Float32BufferAttribute(pos,3));g.setAttribute('uv',new T.Float32BufferAttribute(uv,2));g.setIndex(idx);g.computeVertexNormals();return g
}
function light(col,intensity,x,y,z){let l=new T.DirectionalLight(col,intensity);scene.add(l);l.position.set(x,y,z)}
scene.add(new T.HemisphereLight(0xffefe5,0xffc0a4,1.15));
light(0xffe2bc,2.03,-5,5,4);light(0xffb256,3.4,-5,3,-3);light(0xb9d5ff,.75,4,1,3);light(0xffcb87,1.9,4,3,-4);
const actor=group(scene),body=group(actor,0,-1.85),neck=group(body,0,1.9),head=group(neck,0,.645,.02);
const green=mat(0x2c6466),deep=mat(0x1e4b4f),lightTeal=mat(0x467879),cream=mat(0xe4c5a3),trim=mat(0xb39577),skin=mat(0xeaa580),pink=mat(0xc77660),hair=mat(0x201e29,.48),hair2=mat(0x302733,.5),hair3=mat(0x3a3037,.54),wire=mat(0x33262a,.3,.58),gold=mat(0xe4ae5b,.3,.65);
box(actor,mat(0x153d36),0,-.94,-.81,3.62,2.86,.63,.31);
box(actor,mat(0x295048),0,-.96,-.61,3.48,2.78,.46,.22);
orb(body,skin,0,1.6,0,.335,.61,.34);
orb(body,green,0,.41,-.03,1.23,1.28,.59);
for(const s of [-1,1]){
 const arm=orb(body,cream,s*1.045,.42,-.04,.4,1.07,.46);arm.rotation.z=s*.32;
 let jacket=orb(body,cream,s*.83,.38,.115,.43,1.13,.46);jacket.rotation.z=s*.175;
 tube(body,trim,[[s*.44,1.4,.37],[s*.49,1.13,.566],[s*.46,.58,.611],[s*.42,-.3,.53]],.016);
 const lapel=box(body,cream,s*.64,.92,.49,.31,.9,.11,.05);lapel.rotation.z=s*.25;lapel.rotation.x=-.19;
 let hood=orb(body,deep,s*.42,1.33,0,.57,.35,.55);hood.rotation.z=s*.34;
 tube(body,green,[[s*.8,1.44,.11],[s*.65,1.41,.36],[s*.48,1.25,.49],[s*.18,1.12,.53],[0,1.1,.52]],.123);
 tube(body,lightTeal,[[s*.7,1.52,.34],[s*.47,1.37,.54],[s*.21,1.23,.595],[s*.03,1.185,.593]],.013);
 orb(body,gold,s*.229,1.114,.657,.055,.051,.022);
 let len=s>0?.48:.32;
 tube(body,mat(0xf0e0c3),[[s*.23,1.115,.667],[s*.23,.97,.68],[s*.19,.75,.663],[s*.205,len,.665]],.019);
 box(body,gold,s*.205,len,.665,.044,.129,.047,.015);
}
const tag=group(body,.746,.85,.625);tag.rotation.z=.095;
box(tag,gold,0,0,0,.36,.245,.06,.04);box(tag,deep,0,0,.026,.334,.219,.039,.029);
tube(tag,gold,[[-.111,.052,.05],[-.047,0,.05],[-.111,-.05,.05]],.014);tube(tag,gold,[[.006,-.045,.05],[.096,-.045,.05]],.013);
const rad=y=>sqrt(max(.000001,1-y*y))*(.853+.064*y+.024*exp(-((y+.3)**2)/.045));
const front=(x,y)=>.793*sqrt(max(.00001,1-y*y)) *sqrt(max(0,1-(x/rad(y))**2))-.019*y;
const faceGeo=surface(112,84,(u,v)=>{let a=(u-.5)*2*pi,y=sin(pi*(v-.5));return [sin(a)*rad(y),y,.793*cos(a)*cos(pi*(v-.5))-.019*y]});
let cols=[];const pos=faceGeo.attributes.position;
for(let i=0;i<pos.count;i++){let x=Math.abs(pos.getX(i)),y=pos.getY(i),z=pos.getZ(i);let c=new T.Color(0xefaf8a);
if(z>0)c.lerp(new T.Color(0xe37266),.63*exp(-((x-.48)**2/.05+(y+.215)**2/.019))).lerp(new T.Color(0xa45037),.34*exp(-((x-.34)**2/.06+(y-.104)**2/.027))).lerp(new T.Color(0xb76b51),.34*max(0,min(1,(y-.29)*4)));
cols.push(c.r,c.g,c.b)}
faceGeo.setAttribute('color',new T.Float32BufferAttribute(cols,3));const fm=mat(0xffffff);fm.vertexColors=true;const skull=put(head,faceGeo,fm);
for(let s of [-1,1]){
 orb(head,skin,s*.835,-.147,-.025,.164,.235,.118).rotation.z=s*-.23;
 orb(head,pink,s*.879,-.15,.066,.078,.137,.029).rotation.z=s*-.33;
 orb(head,skin,s*.856,-.197,.092,.05,.069,.03);
}
orb(head,skin,0,-.146,.752,.093,.164,.074);
orb(head,mat(0xe9a07a),0,-.224,.791,.122,.082,.09);
for(let s of [-1,1])orb(head,mat(0x955045),s*.059,-.263,.85,.021,.009,.011);
function patch(w,h,x,y,z,pixels){
 const can=document.createElement('canvas');can.width=pixels;can.height=Math.round(pixels*h/w);
 const tex=new T.CanvasTexture(can);tex.colorSpace=T.SRGBColorSpace;tex.generateMipmaps=false;tex.minFilter=T.LinearFilter;
 const m=new T.MeshBasicMaterial({map:tex,transparent:true,depthWrite:false});
 const obj=put(head,surface(48,26,(u,v)=>{let a=x+(u-.5)*w,b=y+(v-.5)*h;return [a,b,front(a,b)+z]}),m);
 obj.renderOrder=1;
 return f=>{const g=can.getContext('2d');g.clearRect(0,0,can.width,can.height);g.save();g.scale(can.width/400,can.height/200);f(g);g.restore();tex.needsUpdate=true}
}
const eyes=patch(1.39,.697,0,.061,.009,1024),mouth=patch(.79,.394,0,-.526,.01,512);
function paintEyes(blink,dx,dy,brow,smile){eyes(g=>{
 for(let s of [-1,1]){
 g.save();g.translate(200+s*93,116);g.scale(s,1);
 let y=-66-brow*10+(s>0?brow*16:0);
 g.fillStyle='#382128';g.beginPath();g.moveTo(-48,y+5);g.bezierCurveTo(-19,y-9,32,y-13,55,y+5);g.bezierCurveTo(36,y+1,8,y-1,-39,y+16);g.quadraticCurveTo(-51,y+18,-48,y+5);g.fill();
 let o=1-blink;
 g.translate(0,7*blink);g.beginPath();g.moveTo(-46,4);g.bezierCurveTo(-41,-40*o+4,20,-55*o+7,49,-3);g.bezierCurveTo(40,37*o-3-smile*5,-25,41*o+6,-46,4);g.closePath();
 g.save();g.clip();let grad=g.createLinearGradient(0,-28,0,25);grad.addColorStop(0,'#b69b93');grad.addColorStop(.48,'#fff5e8');grad.addColorStop(1,'#ffede1');g.fillStyle=grad;g.fillRect(-52,-49,110,111);
 g.translate(-5+s*dx,dy-2);
 function dot(x,y,r,c){g.fillStyle=c;g.beginPath();g.arc(x,y,r,0,pi*2);g.fill()}
 dot(0,0,31,'#281a21');let iris=g.createLinearGradient(0,-25,0,30);iris.addColorStop(0,'#201822');iris.addColorStop(.65,'#64362a');iris.addColorStop(1,'#bd7430');dot(0,0,27,iris);dot(0,0,18,'#170f17');dot(-s*9,-11,7,'#fff9ed');dot(s*12,11,3,'#ffdf9f');g.restore();
 g.strokeStyle='#3c2529';g.lineWidth=5;g.lineCap='round';g.beginPath();g.moveTo(-46,4);g.bezierCurveTo(-41,-40*o+4,20,-55*o+7,49,-3);g.stroke();g.restore()
 }
})}
function paintMouth(open,round,smile){mouth(g=>{
 g.translate(200,74);g.scale(1-.39*round,1);let w=92+smile*19-open*9,h=open*94,corner=-smile*23;
 g.beginPath();g.moveTo(-w,corner);g.bezierCurveTo(-w*.56,10-open*31,w*.52,10-open*31,w,corner);g.bezierCurveTo(w*.62,19+h,-w*.55,19+h,-w,corner);g.closePath();
 g.fillStyle='#491b22';g.fill();g.strokeStyle='#9a493b';g.lineWidth=4;g.stroke();
 g.save();g.clip();if(open>.12){g.fillStyle='#fff5df';g.beginPath();g.moveTo(-w,-52);g.lineTo(w,-52);g.lineTo(w,corner);g.quadraticCurveTo(0,20+8*open,-w,corner);g.fill();
 g.fillStyle='#df766d';g.beginPath();g.ellipse(0,25+h*.72,70,h*.29,0,0,pi*2);g.fill()}
 g.restore();g.strokeStyle='#d38971';g.lineCap='round';g.lineWidth=6;g.beginPath();g.moveTo(-25,25+h*.73);g.quadraticCurveTo(0,30+h*.73,25,25+h*.73);g.stroke()
})}
for(let s of [-1,1]){
 let rim=group(head,s*.345,-.057,.769);rim.rotation.y=s*.29;
 const ring=put(rim,new T.TorusGeometry(.302,.014,10,80),wire);ring.scale.y=.904;
 orb(rim,gold,s*.305,.05,.003,.029,.027,.02);
 tube(head,wire,[[s*.643,0,.677],[s*.774,.01,.302],[s*.866,.018,-.028],[s*.86,-.089,-.138]],.015);
 tube(rim,mat(0xd09c68),[[-.256,.139,.008],[-.21,.199,.01],[-.133,.244,.01]],.005);
}
tube(head,wire,[[-.067,-.027,.854],[0,.008,.879],[.067,-.027,.854]],.015);
orb(head,hair,0,.426,-.19,.937,.84,.87);
function lock(points,w,d,m=hair){
 let spline=new T.CatmullRomCurve3(points.map(a=>V(...a)));
 let geo=surface(14,24,(u,v)=>{
 let p=spline.getPoint(v),t=spline.getTangent(v),a=u*2*pi;
 let b=V(-t.y,t.x,0).normalize(),n=t.clone().cross(b).normalize();
 let r=(.02+.98*sin(pi*(.12+.88*v))**.72)*(1.15-.43*v);
 return p.addScaledVector(b,cos(a)*w*r).addScaledVector(n,sin(a)*d*r).toArray()
 });return put(head,geo,m)
}
for(let s of [-1,1]){
 lock([[s*.55,.84,.03],[s*.842,.536,.012],[s*.87,.204,.033],[s*.79,-.186,.126]],.186,.285);
 lock([[s*.48,.942,.224],[s*.78,.695,.311],[s*.811,.414,.32],[s*.972,.249,.172]],.202,.172,hair2);
 lock([[s*.62,.857,.252],[s*.754,.523,.445],[s*.72,.24,.401],[s*.773,.065,.324]],.126,.138);
}
const locks=[
 [[.23,.98,.12],[-.13,1.13,.252],[-.631,1.01,.271],[-1.01,.62,.12]],
 [[.31,.925,.27],[-.03,1.077,.495],[-.45,.809,.58],[-.954,.518,.284]],
 [[.24,.886,.38],[-.108,.84,.68],[-.482,.557,.692],[-.844,.45,.425]],
 [[.22,.888,.427],[-.128,.682,.781],[-.34,.419,.801],[-.601,.326,.623]],
 [[.195,.866,.523],[.088,.657,.801],[.089,.414,.845],[-.009,.218,.824]],
 [[.18,.916,.402],[.41,1.003,.438],[.735,.785,.462],[1.01,.582,.09]],
 [[.196,.86,.443],[.39,.785,.719],[.607,.482,.621],[.876,.367,.361]],
 [[.237,.827,.553],[.298,.612,.79],[.423,.389,.783],[.568,.295,.655]]];
locks.forEach((p,i)=>lock(p,[.24,.205,.201,.131,.103,.236,.181,.105][i],.139,[hair,hair2,hair,hair2,hair,hair2,hair,hair2][i]));
lock([[-.14,1.09,.02],[-.082,1.308,.087],[.096,1.371,.137],[.227,1.332,.182]],.043,.05);
lock([[.05,1.017,.098],[.279,1.257,.093],[.458,1.292,.092],[.574,1.244,.101]],.051,.039,hair2);
for(let i of [1,2,3,6,7])lock(locks[i].map(([x,y,z],j)=>[x-.03,y+.04,z+(j===1?.135:.091)]),.022,.026,hair3);
const wood=document.createElement('canvas');wood.width=1024;wood.height=512;const wg=wood.getContext('2d');
for(let j=0;j<512;j++){for(let i=0;i<1024;i+=4){
const y=j+6*sin(i*.009+j*.032)+3*sin(i*.021+j*.06);
const c=sin(y*.65)*5+sin(y*.24)*5+sin(y*.06)*9+Math.random()*7+22*exp(-(((i-308)/83)**2));
wg.fillStyle='rgb('+(143+c)+','+(85+c*.8)+','+(52+c*.63)+')';wg.fillRect(i,j,4,1)}}
const woodMat=mat(0xffffff,.48);woodMat.map=new T.CanvasTexture(wood);woodMat.map.colorSpace=T.SRGBColorSpace;
const desk=box(scene,woodMat,0,-1.51,2.02,11,.18,2.4,.036);
function footprint(x,z,w,d){
 const cv=document.createElement('canvas');cv.width=cv.height=128;
 const c=cv.getContext('2d'),g=c.createRadialGradient(64,64,0,64,64,64);g.addColorStop(0,'#190908ef');g.addColorStop(.55,'#1e09089b');g.addColorStop(1,'#30180e00');c.fillStyle=g;c.fillRect(0,0,128,128);
 put(scene,new T.PlaneGeometry(w,d),new T.MeshBasicMaterial({map:new T.CanvasTexture(cv),transparent:true,depthWrite:false}),x,-1.418,z).rotation.x=-pi/2
}
footprint(1.88,1.59,1.76,1.42);footprint(-1.76,1.67,1.88,1.81);
const cup=group(scene,1.72,-1.42,1.55),ceramic=mat(0x18433e,.28);
function cyl(p,m,top,bottom,h,y){return put(p,new T.CylinderGeometry(top,bottom,h,64),m,0,y,0)}
cyl(cup,ceramic,.5,.43,.045,.023);put(cup,new T.TorusGeometry(.495,.008,8,64),gold,0,.046,0).rotation.x=pi/2;
cyl(cup,ceramic,.336,.232,.427,.265);put(cup,new T.TorusGeometry(.331,.01,8,64),gold,0,.485,0).rotation.x=pi/2;cyl(cup,mat(0x46261d),.31,.31,.006,.491);
put(cup,new T.TorusGeometry(.145,.035,12,40),ceramic,.34,.274,0);
const paper=group(scene,-1.86,-1.409,1.66);paper.rotation.y=.22;
box(paper,deep,0,0,0,1.09,.038,1.24,.016);box(paper,cream,0,.029,0,1.025,.03,1.16,.012);
for(let i=0;i<7;i++)box(paper,trim,-.041,.05,-.33+i*.099,.78-(i%3)*.075,.004,.017,.001);
orb(body,deep,0,1.21,.099,.665,.235,.48);
const ribbon=mat(0x15403e);tube(body,ribbon,[[-.45,1.31,.47],[0,1.038,.55],[.45,1.31,.47]],.084);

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
 const gesture=window.officeSlides?.active?max(0,1-(ms-window.officeSlides.cue)/1800):0;
 actor.rotation.y=angle+.28*gesture;
 cam.position.set(0,.077+zoom*.48,(8.55-zoom*2.42)*max(1,.74/cam.aspect));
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
 let breath=sin(t*1.91),nod=att*(exp(-age*.91)*sin(age*7)+.28*sin(t*3.9)),talk=+(mode==='talk');
 body.position.y=-1.85+.021*breath;body.rotation.x=.032+.027*att+.009*breath;body.rotation.z=.012*sin(t*1.2)-look*.038;
 neck.rotation.set(.024*sin(t*1.57)+nod*.12-look*.108+.053*talk*sin(t*3.7)+open*.038+my*.049,
 .044*sin(t*1.23)+mx*.146+look*.31+.047*talk*sin(t*2.1),.037*sin(t*.95)+.042+att*.11-look*.17+.02*talk*sin(t*3));
 skull.scale.y=1+open*.032;
 if(t>nextBlink){blinkAt=t;nextBlink=t+2.1+Math.random()*3}
 let blink=max(0,1-Math.abs(t-blinkAt-.093)/.093);
 eye=smooth(eye,(sin(t*2.7)>.89?4:0)+look*12+mx*9,17);
 if(t-prevPaint>.022||blink>0){paintEyes(blink,eye,my*5-look*8+1.6*sin(t*1.2),look*.9+open*.6+.2*sin(t*2),smile);paintMouth(open,round,smile);prevPaint=t}
 renderer.render(scene,cam)
}
requestAnimationFrame(tick);
