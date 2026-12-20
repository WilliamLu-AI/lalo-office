const {contextBridge,ipcRenderer}=require('electron');

contextBridge.exposeInMainWorld('officeDesktop',{
 chooseFolder:()=>ipcRenderer.invoke('office:choose-folder')
});
