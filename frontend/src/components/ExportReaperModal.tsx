import React, { useState } from "react";
import {
  X,
  ExternalLink,
  Download,
  CheckCircle2,
  Music,
  FileText,
  FolderOutput,
  AlertTriangle,
  Loader2,
  FolderOpen,
} from "lucide-react";
import { api } from "../api/client";
import type { VSProject } from "../types/worshipvs";

interface Props {
  open: boolean;
  project: VSProject;
  onClose: () => void;
}

type ExportTask =
  | null
  | "reaper"
  | "zip"
  | "mp3_instruments"
  | "mp3_vocals"
  | "pdf"
  | "all";

interface ElectronBridge {
  selectExportFolder?: () => Promise<string | null>;
  openFolder?: (dirPath: string) => Promise<boolean>;
}

export const ExportReaperModal: React.FC<Props> = ({ open, project, onClose }) => {
  const [busyTask, setBusyTask] = useState<ExportTask>(null);
  const [onlyBackings, setOnlyBackings] = useState(false);
  const [resultPath, setResultPath] = useState<string | null>(
    project.reaper_project_path ?? null
  );
  const [exportDir, setExportDir] = useState<string | null>(null);
  const [exportedFiles, setExportedFiles] = useState<string[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [warningMsg, setWarningMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  if (!open) return null;

  const electronApi = (window as unknown as { worshipElectron?: ElectronBridge })
    ?.worshipElectron;
  const safeName = project.name.replace(/[^\w\- ]+/g, "_").trim() || project.id;

  const handleExportReaper = async (openInReaper: boolean) => {
    setBusyTask("reaper");
    setErr(null);
    setWarningMsg(null);
    setStatusMsg(null);
    try {
      const res = await api.exportReaper(project.id, openInReaper);
      setResultPath(res.rpp_path);
      if (res.warning) {
        setWarningMsg(res.warning);
      } else {
        setStatusMsg(
          res.reaper_opened
            ? "Projeto .RPP gerado e aberto no REAPER!"
            : "Projeto .RPP gerado com sucesso!"
        );
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Erro ao gerar projeto REAPER");
    } finally {
      setBusyTask(null);
    }
  };

  const handleDownload = async (
    task: Exclude<ExportTask, null | "reaper" | "all">,
    url: string,
    fallbackName: string,
    successLabel: string
  ) => {
    setBusyTask(task);
    setErr(null);
    setWarningMsg(null);
    setStatusMsg(null);
    try {
      await api.downloadExportFile(url, fallbackName);
      setStatusMsg(successLabel);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Falha ao exportar arquivo");
    } finally {
      setBusyTask(null);
    }
  };

  const handleExportAllToFolder = async () => {
    setErr(null);
    setWarningMsg(null);
    setStatusMsg(null);

    let chosenDir: string | null = null;
    if (electronApi?.selectExportFolder) {
      chosenDir = await electronApi.selectExportFolder();
      if (!chosenDir) return; // usuário cancelou o seletor
    }

    setBusyTask("all");
    try {
      const res = await api.exportAll(project.id, {
        target_dir: chosenDir,
        include_backings: onlyBackings,
        include_zip: true,
      });
      setExportDir(res.target_dir);
      setExportedFiles(res.files);
      setStatusMsg(`${res.files.length} arquivos exportados com sucesso!`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Erro ao exportar pacote completo");
    } finally {
      setBusyTask(null);
    }
  };

  const isBusy = busyTask !== null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-2xl border border-stage-border bg-stage-panel p-6 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-bold text-white">Exportar VS (REAPER, MP3 L/R e PDF)</h2>
          <button
            onClick={onClose}
            disabled={isBusy}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white disabled:opacity-40"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <p className="mb-4 text-xs leading-relaxed text-slate-300">
          O projeto <strong className="text-white">{project.name}</strong> ({project.analysis.musical_key} •{" "}
          {project.analysis.bpm_mean.toFixed(1)} BPM • {project.analysis.time_signature}) está pronto
          para exportação multipista no REAPER, mixes MP3 Split L/R (320 kbps) e PDF da banda.
        </p>

        <div className="space-y-2.5">
          <button
            type="button"
            onClick={() => void handleExportAllToFolder()}
            disabled={isBusy}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-emerald-500 px-4 py-3 text-sm font-extrabold text-slate-950 shadow-lg transition hover:brightness-110 disabled:opacity-50"
          >
            {busyTask === "all" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FolderOutput className="h-4 w-4" />
            )}
            {busyTask === "all"
              ? "Gerando MP3s, PDF, RPP e ZIP na pasta..."
              : electronApi?.selectExportFolder
              ? "Exportar Tudo para Pasta Escolhida..."
              : "Exportar Pacote Completo (MP3s + PDF + RPP + ZIP)"}
          </button>

          <button
            type="button"
            onClick={() => void handleExportReaper(true)}
            disabled={isBusy}
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-emerald-500/50 bg-emerald-500/15 px-4 py-2.5 text-sm font-bold text-emerald-300 transition hover:bg-emerald-500/25 disabled:opacity-50"
          >
            {busyTask === "reaper" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <ExternalLink className="h-4 w-4" />
            )}
            {busyTask === "reaper" ? "Gerando .RPP..." : "Gerar e Abrir Direto no REAPER"}
          </button>

          <button
            type="button"
            disabled={isBusy}
            onClick={() =>
              void handleDownload(
                "zip",
                api.getPortableZipUrl(project.id),
                `${safeName}_Notebook_REAPER.zip`,
                "Pacote Portátil (.ZIP) baixado com sucesso!"
              )
            }
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-cyan-500/50 bg-cyan-500/10 px-4 py-2.5 text-sm font-bold text-cyan-300 transition hover:bg-cyan-500/20 disabled:opacity-50"
          >
            {busyTask === "zip" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Download className="h-4 w-4" />
            )}
            {busyTask === "zip"
              ? "Compactando Pacote Portátil (.ZIP)..."
              : "Baixar Pacote Portátil para Notebook (.ZIP + Scripts Lua)"}
          </button>

          <div className="space-y-2 rounded-xl border border-stage-border bg-stage-bg/70 p-3">
            <div className="text-[11px] font-bold uppercase tracking-wide text-slate-400">
              Downloads Individuais: MP3 320 kbps (Split L/R) &amp; PDF Banda
            </div>

            <button
              type="button"
              disabled={isBusy}
              onClick={() =>
                void handleDownload(
                  "mp3_instruments",
                  api.getExportMp3Url(project.id, "instruments"),
                  `${safeName}_VS_Instrumentos_LR.mp3`,
                  "MP3 Instrumentos (L/R) exportado com sucesso!"
                )
              }
              className="flex w-full items-center justify-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs font-bold text-amber-300 hover:bg-amber-500/20 disabled:opacity-50"
            >
              {busyTask === "mp3_instruments" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Music className="h-3.5 w-3.5" />
              )}
              {busyTask === "mp3_instruments"
                ? "Codificando MP3 Instrumentos..."
                : "Baixar MP3 Instrumentos (L: Click+Guia | R: Banda sem Vozes)"}
            </button>

            <div className="space-y-1.5">
              <button
                type="button"
                disabled={isBusy}
                onClick={() => {
                  const mode = onlyBackings ? "backings" : "vocals";
                  const suffix = onlyBackings ? "VS_Backings_LR" : "VS_Vozes_LR";
                  void handleDownload(
                    "mp3_vocals",
                    api.getExportMp3Url(project.id, mode),
                    `${safeName}_${suffix}.mp3`,
                    `MP3 ${onlyBackings ? "Backings" : "Vozes"} (L/R) exportado com sucesso!`
                  );
                }}
                className="flex w-full items-center justify-center gap-2 rounded-lg border border-pink-500/40 bg-pink-500/10 px-3 py-2 text-xs font-bold text-pink-300 hover:bg-pink-500/20 disabled:opacity-50"
              >
                {busyTask === "mp3_vocals" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Music className="h-3.5 w-3.5" />
                )}
                {busyTask === "mp3_vocals"
                  ? "Codificando MP3 Vozes..."
                  : onlyBackings
                  ? "Baixar MP3 Backings (L: Click+Guia | R: Apenas Backings)"
                  : "Baixar MP3 Vozes (L: Click+Guia | R: Voz Principal + Backings)"}
              </button>
              <label className="flex cursor-pointer items-center gap-2 px-1 text-[11px] text-slate-400">
                <input
                  type="checkbox"
                  checked={onlyBackings}
                  onChange={(e) => setOnlyBackings(e.target.checked)}
                  className="accent-pink-400"
                />
                Exportar apenas Backings no canal R (excluir Voz Principal)
              </label>
            </div>

            <button
              type="button"
              disabled={isBusy}
              onClick={() =>
                void handleDownload(
                  "pdf",
                  api.getExportPdfUrl(project.id),
                  `${safeName}_Mapa_e_Letra.pdf`,
                  "PDF da Banda exportado com sucesso!"
                )
              }
              className="flex w-full items-center justify-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs font-bold text-emerald-300 hover:bg-emerald-500/20 disabled:opacity-50"
            >
              {busyTask === "pdf" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <FileText className="h-3.5 w-3.5" />
              )}
              {busyTask === "pdf"
                ? "Gerando PDF da Banda..."
                : "Baixar PDF Completo da Banda (Mapa + Tom + Letra)"}
            </button>
          </div>
        </div>

        {statusMsg && (
          <div className="mt-4 rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3 text-xs text-emerald-200">
            <div className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
              <div className="min-w-0 flex-1">
                <div className="font-bold">{statusMsg}</div>
                {exportDir && (
                  <div className="mt-1 space-y-1">
                    <div className="break-all text-[11px] text-emerald-300/90">{exportDir}</div>
                    {exportedFiles.length > 0 && (
                      <ul className="list-inside list-disc text-[11px] text-slate-300">
                        {exportedFiles.map((f) => (
                          <li key={f} className="truncate">
                            {f}
                          </li>
                        ))}
                      </ul>
                    )}
                    {electronApi?.openFolder && (
                      <button
                        type="button"
                        onClick={() => void electronApi.openFolder?.(exportDir)}
                        className="mt-1.5 inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:bg-emerald-400"
                      >
                        <FolderOpen className="h-3.5 w-3.5" />
                        Abrir Pasta no Explorer
                      </button>
                    )}
                  </div>
                )}
                {!exportDir && resultPath && (
                  <div className="mt-0.5 break-all text-[11px] text-emerald-300/80">
                    {resultPath}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {warningMsg && (
          <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <div>{warningMsg}</div>
          </div>
        )}

        {err && (
          <div className="mt-3 rounded-lg border border-red-500/40 bg-red-500/10 p-2.5 text-xs text-red-300">
            <strong>Erro na exportação:</strong> {err}
          </div>
        )}
      </div>
    </div>
  );
};
