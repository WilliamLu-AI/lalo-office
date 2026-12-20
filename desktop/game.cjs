const {app,BrowserWindow,dialog,session,ipcMain}=require('electron');
const {spawn}=require('node:child_process');
const path=require('node:path');
const readline=require('node:readline');
const root=path.resolve(__dirname,'..');
app.setPath('userData',process.env.LALO_HOME?path.resolve(process.env.LALO_HOME,'office-electron'):path.join(app.getPath('appData'),'Lalo Office'));
process.env.LALO_HOME ||= path.join(app.getPath('userData'),'data');
let win,child,closing=false;
if(!app.requestSingleInstanceLock())app.quit();
else {
 app.on('second-instance',()=>{win?.restore();win?.focus()});
 app.on('window-all-closed',()=>app.quit());
 app.on('before-quit',()=>{closing=true;child?.stdin.end()});
 app.whenReady().then(async()=>{
  const language=(process.env.LALO_GAME_LANG||app.getSystemLocale()).toLowerCase().split(/[-_]/)[0];
  const messages=JSON.parse(require('node:fs').readFileSync(
   path.join(root,'game/messages.json'),'utf8').replace(/^\uFEFF/,''));
  const t=key=>messages[key]?.[language]??key;
  win=new BrowserWindow({width:1440,height:930,minWidth:1080,minHeight:720,title:'Lalo Office',
   autoHideMenuBar:true,backgroundColor:'#261d19',webPreferences:{preload:path.join(__dirname,'game-preload.cjs'),sandbox:true,contextIsolation:true,nodeIntegration:false}});
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}));
  await win.loadURL('data:text/html;charset=utf-8,'+encodeURIComponent('<body style="background:#261d19;color:#ffdfad;display:grid;place-items:center;font:22px Georgia">Lalo Office · '+t('正在连接指挥台…')+'</body>'));
  const python=process.env.LALO_PYTHON||path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
  child=spawn(python,['-X','utf8','game/office.py','--game','--child'],{
   cwd:root,windowsHide:true,env:{...process.env,LALO_GAME_LANG:language,LALO_DESKTOP_VIEW:'command'},stdio:['pipe','pipe','inherit']});
  function fail(){
   if(closing)return;
   dialog.showErrorBox('Lalo Office',t('游戏服务未能连接。请检查 Python 环境和指挥台启动日志。'));app.quit();
  }
  child.on('error',fail);child.on('exit',fail);
  readline.createInterface({input:child.stdout}).on('line',async line=>{
   const port=/^GAME_PORT=(\d+)$/.exec(line)?.[1];if(!port)return;
   const origin='http://127.0.0.1:'+port;
   ipcMain.handle('office:choose-folder',async event=>{
    if(event.sender!==win.webContents||event.senderFrame!==win.webContents.mainFrame||
       new URL(event.senderFrame.url).origin!==origin)return '';
    const choice=await dialog.showOpenDialog(win,{title:t('选择员工工作的项目文件夹'),properties:['openDirectory']});
    return choice.canceled?'':choice.filePaths[0]||'';
   });
   win.webContents.on('will-navigate',(event,url)=>{if(new URL(url).origin!==origin)event.preventDefault()});
   session.defaultSession.setPermissionRequestHandler((contents,permission,cb,details)=>{
    cb(contents===win.webContents&&new URL(contents.getURL()).origin===origin&&permission==='media'&&details.mediaTypes?.join()==='audio');
   });
   for(let i=0;i<80&&!closing;i++){
    try{
     if((await fetch(origin+'/media/game.css',{signal:AbortSignal.timeout(700)})).ok){
      await win.loadURL(origin+'/?actor=lalo');return;
     }
    }catch{}
    await new Promise(resolve=>setTimeout(resolve,125));
   }
   fail();
  });
 });
}
