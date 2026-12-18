"""
Aplica as novas correções de preenchimento de click e supressão de cues
sobre o projeto Vencer ou Vencer (c37034c91c) e valida a continuidade do áudio.
"""
import sys
import shutil
from pathlib import Path
import numpy as np
import soundfile as sf

backend_dir = Path(r"d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS\backend")
sys.path.insert(0, str(backend_dir))

from app.services.project_manager import ProjectManager
from app.services.grid_aligner import prepend_count_in_to_audio_files
from app.services.music_analysis import analyze_song_structure
from app.services.click_generator import generate_click_track
from app.services.guide_tts import render_guide_track_and_cues
from app.services.lyrics_and_pdf import generate_band_pdf, correct_ptbr_lyrics
from app.services.mp3_exporter import export_split_lr_mp3
from app.services.reaper_exporter import export_to_reaper
from app.config import SAMPLE_RATE

def main():
    pm = ProjectManager()
    proj = pm.load_project("c37034c91c")
    pdir = pm.project_dir(proj.id)

    print(f"=== RE-RENDERIZANDO PROJETO {proj.name} ({proj.id}) COM AS CORREÇÕES ===")

    # 1. Recupera o áudio de trabalho alinhado original (antes de adicionar pré-contagem)
    # No projeto já processado, temos aligned_wav com count-in.
    # Vamos recalcular as seções usando os stems já existentes e voz_principal para promover Verso:
    aligned_wav = pdir / "work" / "aligned.wav"
    stems_dir = pdir / "stems"

    # Atualiza análise estrutural promovendo Intro com voz para Verso
    new_analysis, new_sections = analyze_song_structure(
        aligned_wav,
        proj.analysis,
        profile=proj.processing_profile,
        stems_dir=stems_dir,
    )
    proj.analysis = new_analysis
    proj.sections = new_sections

    # Garante que o grid de beats não tenha buracos após a pré-contagem:
    count_in_sec = proj.analysis.count_in_sec
    beats = list(proj.analysis.beats)
    downbeats = list(proj.analysis.downbeats)
    beat_dur = 60.0 / max(proj.analysis.bpm_mean, 40.0)

    # Verifica gap entre pré-contagem e primeiros beats da música
    ci_beats = [b for b in beats if b <= count_in_sec]
    song_beats = [b for b in beats if b > count_in_sec]
    if ci_beats and song_beats and (song_beats[0] - ci_beats[-1] > beat_dur * 1.35):
        bridge = []
        cur = ci_beats[-1] + beat_dur
        while cur < song_beats[0] - (beat_dur * 0.4):
            bridge.append(round(cur, 4))
            cur += beat_dur
        print(f"✔ Preenchendo {len(bridge)} beats ponte para garantir click contínuo no início: {bridge}")
        beats = ci_beats + bridge + song_beats
        proj.analysis.beats = sorted(list(set(beats)))

    # Regera o Click Track completo
    click_path = pdir / "audio" / "click.wav"
    total_samples = int(sf.info(str(aligned_wav)).frames)
    generate_click_track(
        proj.analysis,
        proj.click_config,
        click_path,
        total_samples=total_samples,
    )
    print("✔ Click Track regerado com sucesso!")

    # Regera a Voz Guia com supressão de repetição de Introdução
    guia_path = pdir / "audio" / "voz_guia.wav"
    cues_dir = pdir / "audio" / "cues"
    proj.sections = render_guide_track_and_cues(
        proj.analysis,
        proj.sections,
        proj.guide_config,
        cues_dir,
        guia_path,
        total_samples=total_samples,
        count_in_bars=proj.click_config.count_in_bars,
    )
    print("✔ Voz Guia regerada com sucesso!")

    # Corrige letra com ortografia
    if proj.lyrics_text:
        proj.lyrics_text = correct_ptbr_lyrics(proj.lyrics_text)

    # Salva projeto atualizado
    pm.save_project(proj)

    # Regera projeto REAPER
    rpp_path = export_to_reaper(proj, pdir, open_in_reaper=False)
    proj.reaper_project_path = str(rpp_path)
    pm.save_project(proj)
    print("✔ Projeto REAPER atualizado!")

    # Regera exportações na pasta de entrega
    out_dir = Path(r"d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS\projetos_teste_saida\Vencer_ou_Vencer_Validation")
    out_dir.mkdir(parents=True, exist_ok=True)

    mp3_inst = out_dir / "Vencer_ou_Vencer_VS_Instrumentos_LR.mp3"
    export_split_lr_mp3(proj, pdir, "instruments", mp3_inst)
    print(f"✔ MP3 Instrumentos L/R atualizado: {mp3_inst.stat().st_size / (1024*1024):.2f} MB")

    mp3_vox = out_dir / "Vencer_ou_Vencer_VS_Vozes_LR.mp3"
    export_split_lr_mp3(proj, pdir, "vocals", mp3_vox)
    print(f"✔ MP3 Vozes L/R atualizado: {mp3_vox.stat().st_size / (1024*1024):.2f} MB")

    pdf_out = out_dir / "Vencer_ou_Vencer_Mapa_e_Letra.pdf"
    generate_band_pdf(proj, pdf_out)
    print(f"✔ PDF Banda atualizado: {pdf_out.stat().st_size / 1024:.2f} KB")

    shutil.copy(rpp_path, out_dir / "Vencer_ou_Vencer.rpp")

    # Verifica continuidade do click de 0s a 10s
    c_data, c_sr = sf.read(str(click_path), dtype="float32")
    g_data, _ = sf.read(str(guia_path), dtype="float32")
    print("\n--- TESTE DE CONTINUIDADE DO CLICK E GUIA (0.0s a 10.0s) ---")
    for t in np.arange(0.0, 10.0, 0.5):
        i0, i1 = int(t*c_sr), int((t+0.5)*c_sr)
        cp = float(np.max(np.abs(c_data[i0:i1])))
        gp = float(np.max(np.abs(g_data[i0:i1])))
        print(f"  {t:4.1f}s - {t+0.5:4.1f}s | Click Peak: {cp:.3f} | Guia Peak: {gp:.3f}")

    print("\n--- SEÇÕES ATUALIZADAS DO PROJETO ---")
    for i, s in enumerate(proj.sections, 1):
        print(f"  {i:02d}. {s.name:<16} [{s.start_bar:02d}-{s.end_bar:02d}] {s.start_sec:6.2f}s - {s.end_sec:6.2f}s | Cue: '{s.cue_text}'")

if __name__ == "__main__":
    main()
