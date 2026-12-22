import { contextBridge, ipcRenderer } from "electron";

const portArg = process.argv.find((a) => a.startsWith("--api-port="));
const apiPort = portArg ? portArg.slice("--api-port=".length).trim() : "8765";

contextBridge.exposeInMainWorld("worshipElectron", {
  platform: process.platform,
  apiBaseUrl: `http://127.0.0.1:${apiPort || "8765"}`,
  selectExportFolder: () => ipcRenderer.invoke("select-export-folder") as Promise<string | null>,
  openFolder: (dirPath: string) => ipcRenderer.invoke("open-folder", dirPath) as Promise<boolean>,
});
