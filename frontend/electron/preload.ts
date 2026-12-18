import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("worshipElectron", {
  platform: process.platform,
  apiBaseUrl: "http://127.0.0.1:8765",
  selectExportFolder: () => ipcRenderer.invoke("select-export-folder") as Promise<string | null>,
  openFolder: (dirPath: string) => ipcRenderer.invoke("open-folder", dirPath) as Promise<boolean>,
});
