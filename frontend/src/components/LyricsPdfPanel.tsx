import React, { useState } from "react";
import { FileText, Sparkles, Save, Download, Globe } from "lucide-react";
import { api } from "../api/client";
import type { VSProject } from "../types/worshipvs";

interface Props {
  project: VSProject;
  onProjectUpdated: (proj: VSProject) => void;
}

export const LyricsPdfPanel: React.FC<Props> = React.memo(({ project, onProjectUpdated }) => {
  const [musicalKey, setMusicalKey] = useState(project.analysis.musical_key || "C");
  const [lyricsText, setLyricsText] = useState(project.lyrics_text || "");
  const [bandNotes, setBandNotes] = useState(project.band_notes || "");
  const [artist, setArtist] = useState("");
  const [transcribing, setTranscribing] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [saving, setSaving] = useState(false);
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  React.useEffect(() => {
    setMusicalKey(project.analysis.musical_key || "C");
    setLyricsText(project.lyrics_text || "");
    setBandNotes(project.band_notes || "");
  }, [project.id, project.analysis.musical_key, project.lyrics_text, project.band_notes]);

  const handleTranscribe = async () => {
    setTranscribing(true);
    setStatusMsg(null);
    try {
      const updated = await api.transcribeLyrics(project.id);
      onProjectUpdated(updated);
      setStatusMsg("Letra transcrita (Whisper Medium + Corretor PT-BR)!");
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Erro ao transcrever letra");
    } finally {
      setTranscribing(false);
    }
  };

  const handleFetchOnline = async () => {
    setFetching(true);
    setStatusMsg(null);
    try {
      const updated = await api.fetchLyricsOnline(project.id, artist);
      onProjectUpdated(updated);
      setStatusMsg("Letra oficial importada do LRCLIB!");
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Letra não encontrada online");
    } finally {
      setFetching(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setStatusMsg(null);
    try {
      const updated = await api.updateLyrics(project.id, lyricsText, musicalKey, bandNotes);
      onProjectUpdated(updated);
      setStatusMsg("Letra e notas salvas no projeto.");
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : "Erro ao salvar letra");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-2xl border border-stage-border bg-stage-panel p-4 shadow-lg">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FileText className="h-5 w-5 text-emerald-400" />
          <h3 className="text-sm font-bold text-white">Letra da Música &amp; PDF para a Banda</h3>
          {statusMsg && (
            <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-300">
              {statusMsg}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-lg border border-stage-border bg-stage-bg px-2.5 py-1">
            <span className="text-[11px] text-slate-400">Tom:</span>
            <input
              value={musicalKey}
              onChange={(e) => setMusicalKey(e.target.value)}
              className="w-12 bg-transparent text-xs font-bold text-cyan-300 focus:outline-none"
              placeholder="G"
            />
          </div>

          <input
            value={artist}
            onChange={(e) => setArtist(e.target.value)}
            placeholder="Artista (opcional p/ busca)"
            className="w-36 rounded-lg border border-stage-border bg-stage-bg px-2.5 py-1 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
          />

          <button
            type="button"
            onClick={() => void handleFetchOnline()}
            disabled={fetching}
            className="flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-3 py-1.5 text-xs font-semibold text-indigo-300 hover:bg-indigo-500/20 disabled:opacity-50"
          >
            <Globe className="h-3.5 w-3.5" />
            {fetching ? "Buscando..." : "Buscar Letra Oficial"}
          </button>

          <button
            type="button"
            onClick={() => void handleTranscribe()}
            disabled={transcribing}
            className="flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-300 hover:bg-cyan-500/20 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {transcribing ? "Transcrevendo..." : "Transcrever (IA)"}
          </button>

          <button
            type="button"
            onClick={() => void handleSave()}
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? "Salvando..." : "Salvar"}
          </button>

          <button
            type="button"
            disabled={downloadingPdf}
            onClick={async () => {
              setDownloadingPdf(true);
              setStatusMsg(null);
              try {
                const safeName = project.name.replace(/[^\w\- ]+/g, "_").trim() || project.id;
                await api.downloadExportFile(
                  api.getExportPdfUrl(project.id),
                  `${safeName}_Mapa_e_Letra.pdf`
                );
                setStatusMsg("PDF da Banda baixado com sucesso!");
              } catch (e) {
                setStatusMsg(e instanceof Error ? e.message : "Erro ao gerar PDF");
              } finally {
                setDownloadingPdf(false);
              }
            }}
            className="flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-bold text-slate-950 hover:bg-emerald-400 disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5" />
            {downloadingPdf ? "Gerando PDF..." : "Baixar PDF da Banda"}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        <textarea
          value={lyricsText}
          onChange={(e) => setLyricsText(e.target.value)}
          rows={7}
          placeholder="A letra transcrita ou buscada online aparecerá aqui organizada por seção ([VERSO], [REFRÃO], etc.). Você também pode colar ou editar manualmente antes de gerar o PDF."
          className="rounded-xl border border-stage-border bg-stage-bg p-3 font-mono text-xs leading-relaxed text-slate-100 focus:border-emerald-500 focus:outline-none lg:col-span-2"
        />
        <textarea
          value={bandNotes}
          onChange={(e) => setBandNotes(e.target.value)}
          rows={7}
          placeholder="Observações de ensaio para a banda (ex: Entrar com dinâmica baixa no Verso 1, repetir a Ponte 2x, Guitarra faz solo na volta...)."
          className="rounded-xl border border-stage-border bg-stage-bg p-3 text-xs leading-relaxed text-slate-200 focus:border-emerald-500 focus:outline-none"
        />
      </div>
    </div>
  );
});
