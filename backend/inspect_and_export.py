"""
Inspeciona projeto c37034c91c já processado, gera exportações e valida sincronismo e qualidade.
"""
import sys
import shutil
from pathlib import Path
import numpy as np
import soundfile as sf

backend_dir = Path(r"d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS\backend")
sys.path.insert(0, str(backend_dir))

from app.services.project_manager import ProjectManager
from app.services.mp3_exporter import export_split_lr_mp3
from app.services.lyrics_and_pdf import generate_band_pdf

def main():
    pm = ProjectManager()
    proj = pm.load_project("c37034c91c")
    pdir = pm.project_dir(proj.id)

    print("=== RESUMO DO PROJETO PROCESSADO ===")
    print(f"ID: {proj.id}")
    print(f"Nome: {proj.name}")
    print(f"Engine de Análise: {proj.analysis.analysis_engine}")
    print(f"BPM Médio: {proj.analysis.bpm_mean:.2f} (Min: {proj.analysis.bpm_min:.2f}, Max: {proj.analysis.bpm_max:.2f})")
    print(f"Variação de Tempo: {proj.analysis.has_tempo_variation}")
    print(f"Tom Musical: {proj.analysis.musical_key}")
    print(f"Compasso: {proj.analysis.time_signature}")
    print(f"Duração Total (c/ Pré-contagem): {proj.analysis.duration_sec:.2f}s")
    print(f"Count-in (Pré-contagem): {proj.analysis.count_in_sec:.3f}s")
    print(f"Total Beats: {len(proj.analysis.beats)} | Total Downbeats: {len(proj.analysis.downbeats)}")
    if proj.analysis.downbeats:
        print(f"Primeiros 5 Downbeats (sec): {[round(d, 3) for d in proj.analysis.downbeats[:5]]}")

    print(f"\n=== SEÇÕES MAPEADAS ({len(proj.sections)}) ===")
    for i, sec in enumerate(proj.sections, 1):
        cue_name = Path(sec.cue_file).name if sec.cue_file else "Nenhum"
        print(f"  {i:02d}. {sec.name:<15} | Compassos: {sec.start_bar:02d}-{sec.end_bar:02d} ({sec.end_bar - sec.start_bar} comp.) | Tempo: {sec.start_sec:6.2f}s - {sec.end_sec:6.2f}s | Cue: '{sec.cue_text}' ({cue_name})")

    print(f"\n=== LETRA TRANSCRITA ({len(proj.lyrics_lines)} linhas) ===")
    print(proj.lyrics_text)

    print("\n=== VALIDAÇÃO DE ARQUIVOS DE ÁUDIO ===")
    audio_files = [
        ("Click", pdir / "audio" / "click.wav"),
        ("Voz Guia", pdir / "audio" / "voz_guia.wav"),
    ]
    for ch in proj.channels:
        if ch.file_path and ch.id not in ("click", "voz_guia"):
            audio_files.append((ch.name, pdir / ch.file_path))

    for label, fpath in audio_files:
        if fpath.exists():
            info = sf.info(str(fpath))
            data, _ = sf.read(str(fpath), dtype="float32")
            peak = float(np.max(np.abs(data)))
            rms = float(np.sqrt(np.mean(data ** 2)))
            print(f"  ✔ {label:<18}: {info.duration:.2f}s | {info.samplerate}Hz | {info.channels}ch | Peak={peak:.3f} | RMS={rms:.4f}")
        else:
            print(f"  ✘ {label:<18}: AUSENTE ({fpath})")

    # Verifica especificamente o count-in na voz guia (0 a count_in_sec)
    guia_path = pdir / "audio" / "voz_guia.wav"
    if guia_path.exists():
        g_data, g_sr = sf.read(str(guia_path), dtype="float32")
        ci_samples = int(proj.analysis.count_in_sec * g_sr)
        ci_peak = float(np.max(np.abs(g_data[:ci_samples]))) if ci_samples > 0 else 0.0
        print(f"  ✔ Voz Guia na Pré-contagem (0 a {proj.analysis.count_in_sec:.2f}s): Peak={ci_peak:.3f}")

    # Verifica cues individuais gerados
    cues_dir = pdir / "audio" / "cues"
    if cues_dir.exists():
        cue_files = list(cues_dir.glob("*.wav"))
        print(f"  ✔ Arquivos de cue gerados em audio/cues/: {len(cue_files)} ({[f.name for f in cue_files[:6]]}...)")

    print("\n=== EXPORTANDO ARQUIVOS FINAIS ===")
    out_dir = Path(r"d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS\projetos_teste_saida\Vencer_ou_Vencer_Validation")
    out_dir.mkdir(parents=True, exist_ok=True)

    mp3_inst = out_dir / "Vencer_ou_Vencer_VS_Instrumentos_LR.mp3"
    export_split_lr_mp3(proj, pdir, "instruments", mp3_inst)
    print(f"✔ MP3 Instrumentos L/R: {mp3_inst.name} ({mp3_inst.stat().st_size / (1024*1024):.2f} MB)")

    mp3_vox = out_dir / "Vencer_ou_Vencer_VS_Vozes_LR.mp3"
    export_split_lr_mp3(proj, pdir, "vocals", mp3_vox)
    print(f"✔ MP3 Vozes L/R: {mp3_vox.name} ({mp3_vox.stat().st_size / (1024*1024):.2f} MB)")

    pdf_out = out_dir / "Vencer_ou_Vencer_Mapa_e_Letra.pdf"
    generate_band_pdf(proj, pdf_out)
    print(f"✔ PDF Banda: {pdf_out.name} ({pdf_out.stat().st_size / 1024:.2f} KB)")

    if proj.reaper_project_path and Path(proj.reaper_project_path).exists():
        rpp_dst = out_dir / "Vencer_ou_Vencer.rpp"
        shutil.copy(proj.reaper_project_path, rpp_dst)
        print(f"✔ Projeto REAPER: {rpp_dst.name} ({rpp_dst.stat().st_size / 1024:.2f} KB)")

if __name__ == "__main__":
    main()
