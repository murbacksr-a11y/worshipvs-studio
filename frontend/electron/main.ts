import { app, BrowserWindow, dialog, ipcMain, shell } from "electron";
import { ChildProcess, exec, spawn } from "child_process";
import * as fs from "fs";
import * as http from "http";
import * as path from "path";

let mainWindow: BrowserWindow | null = null;
let splashWindow: BrowserWindow | null = null;
let backendProc: ChildProcess | null = null;

const BACKEND_PORT = process.env.WORSHIPVS_PORT || (app.isPackaged ? "8766" : "8765");
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}/api/health`;
const IS_PLAYER_ONLY = process.argv.includes("--player-only");

function checkBackendAlive(): Promise<boolean> {
  return new Promise((resolve) => {
    const req = http.get(BACKEND_URL, (res) => {
      if (res.statusCode !== 200) {
        res.resume();
        resolve(false);
        return;
      }
      let raw = "";
      res.on("data", (chunk) => {
        raw += chunk.toString();
      });
      res.on("end", () => {
        try {
          const data = JSON.parse(raw) as { status?: string; is_frozen?: boolean };
          if (data?.status !== "ok") {
            resolve(false);
            return;
          }
          // No modo empacotado, nunca reaproveita servidor dev/.bat (is_frozen !== true)
          if (app.isPackaged && data.is_frozen !== true) {
            resolve(false);
            return;
          }
          resolve(true);
        } catch {
          resolve(false);
        }
      });
    });
    req.on("error", () => resolve(false));
    req.setTimeout(1000, () => {
      req.destroy();
      resolve(false);
    });
  });
}

function createSplash(): void {
  splashWindow = new BrowserWindow({
    width: 460,
    height: 230,
    frame: false,
    transparent: false,
    resizable: false,
    center: true,
    backgroundColor: "#090D16",
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  const html = `<!doctype html><html><body style="margin:0;background:#090D16;color:#f1f5f9;font-family:'Segoe UI',sans-serif;display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh;border:1px solid #253147;box-sizing:border-box;">
    <div style="font-size:20px;font-weight:800;color:#22d3ee;margin-bottom:8px;">WorshipVS Studio</div>
    <div style="font-size:13px;color:#94a3b8;margin-bottom:18px;">Iniciando motor de áudio, IA e integração REAPER...</div>
    <div style="width:240px;height:4px;background:#1e293b;border-radius:4px;overflow:hidden;">
      <div style="width:65%;height:100%;background:linear-gradient(90deg,#06b6d4,#10b981);"></div>
    </div>
  </body></html>`;
  splashWindow.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(html));
}

async function startPythonBackend(): Promise<void> {
  if (await checkBackendAlive()) {
    return;
  }

  const logDir = app.getPath("userData");
  fs.mkdirSync(logDir, { recursive: true });
  const logFile = path.join(logDir, "backend.log");
  const logStream = fs.createWriteStream(logFile, { flags: "w" });
  const writeLog = (prefix: string, chunk: Buffer | string) => {
    const line = `[${new Date().toISOString()}] ${prefix} ${chunk.toString()}`;
    logStream.write(line);
    console.log(line.trimEnd());
  };

  let exitedEarly = false;
  let exitCode: number | null = null;

  if (app.isPackaged) {
    const backendDir = path.join(process.resourcesPath, "backend");
    const backendExe = path.join(backendDir, "worshipvs-backend.exe");
    if (!fs.existsSync(backendExe)) {
      dialog.showErrorBox(
        "Erro ao iniciar WorshipVS Studio",
        `Executável do motor de áudio não encontrado:\n${backendExe}`
      );
      return;
    }
    backendProc = spawn(backendExe, IS_PLAYER_ONLY ? ["--player-only"] : [], {
      cwd: backendDir,
      env: {
        ...process.env,
        WORSHIPVS_PORT: BACKEND_PORT,
        WORSHIPVS_RESOURCES_DIR: process.resourcesPath,
        ...(IS_PLAYER_ONLY ? { WORSHIPVS_PLAYER_ONLY: "1" } : {}),
      },
      stdio: "pipe",
      windowsHide: true,
    });
  } else {
    const rootDir = path.resolve(__dirname, "..", "..");
    const backendDir = path.join(rootDir, "backend");
    const venvPython = path.join(backendDir, ".venv", "Scripts", "python.exe");
    const pythonExe = fs.existsSync(venvPython) ? venvPython : "python";
    backendProc = spawn(pythonExe, IS_PLAYER_ONLY ? ["run_backend.py", "--player-only"] : ["run_backend.py"], {
      cwd: backendDir,
      env: {
        ...process.env,
        WORSHIPVS_PORT: BACKEND_PORT,
        ...(IS_PLAYER_ONLY ? { WORSHIPVS_PLAYER_ONLY: "1" } : {}),
      },
      stdio: "pipe",
      windowsHide: true,
    });
  }

  backendProc.stdout?.on("data", (d) => writeLog("[STDOUT]", d));
  backendProc.stderr?.on("data", (d) => writeLog("[STDERR]", d));
  backendProc.on("exit", (code) => {
    exitedEarly = true;
    exitCode = code;
    writeLog("[EXIT]", `Backend encerrou com código ${code}\n`);
  });

  // Aguarda até 60 segundos para o PyTorch/ONNX inicializar em notebooks mais antigos
  for (let i = 0; i < 150; i++) {
    if (await checkBackendAlive()) return;
    if (exitedEarly) break;
    await new Promise((r) => setTimeout(r, 400));
  }

  if (!(await checkBackendAlive())) {
    dialog.showErrorBox(
      "Motor de Áudio não respondeu",
      `O backend do WorshipVS Studio não iniciou a tempo (código: ${exitCode ?? "timeout"}).\nVerifique o log em:\n${logFile}`
    );
  }
}

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 880,
    minWidth: 1120,
    minHeight: 720,
    show: false,
    backgroundColor: "#090D16",
    title: "WorshipVS Studio — Criador Profissional de VS & Separador com IA",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      additionalArguments: [`--api-port=${BACKEND_PORT}`],
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  if (!app.isPackaged) {
    mainWindow.loadURL(`http://localhost:5173${IS_PLAYER_ONLY ? "?mode=player" : ""}`);
  } else {
    mainWindow.loadFile(path.join(__dirname, "..", "dist", "index.html"), {
      query: IS_PLAYER_ONLY ? { mode: "player" } : undefined,
    });
  }

  mainWindow.once("ready-to-show", () => {
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.close();
      splashWindow = null;
    }
    mainWindow?.show();
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

app.whenReady().then(async () => {
  ipcMain.handle("select-export-folder", async () => {
    const opts = {
      title: "Escolha a pasta para exportar os arquivos do VS",
      properties: ["openDirectory", "createDirectory"] as ("openDirectory" | "createDirectory")[],
    };
    const res = mainWindow
      ? await dialog.showOpenDialog(mainWindow, opts)
      : await dialog.showOpenDialog(opts);
    if (res.canceled || res.filePaths.length === 0) return null;
    return res.filePaths[0];
  });

  ipcMain.handle("open-folder", async (_evt, dirPath: string) => {
    if (!dirPath) return false;
    const err = await shell.openPath(dirPath);
    return !err;
  });

  createSplash();
  await startPythonBackend();
  createWindow();
});

app.on("window-all-closed", () => {
  if (backendProc && backendProc.pid && !backendProc.killed) {
    if (process.platform === "win32") {
      exec(`taskkill /pid ${backendProc.pid} /T /F`);
    } else {
      backendProc.kill();
    }
  }
  if (process.platform !== "darwin") {
    app.quit();
  }
});
