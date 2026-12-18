"""
Script de validação completa do WorshipVS para o áudio enviado (Vencer ou Vencer).
"""
import os
import sys
import time
import shutil
from pathlib import Path

# Adiciona backend ao PYTHONPATH
backend_dir = Path(r"d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS\backend")
sys.path.insert(0, str(backend_dir))

from app.services.project_manager import ProjectManager
from app.services.mp3_exporter import export_split_lr_mp3
from app.services.lyrics_and_pdf import generate_band_pdf
from app.models.project import GridMode, RoutingMode, ProcessingProfile

def main():
    audio_path = Path(r"C:\Users\Denis\.gemini\antigravity\brain\d268feeb-89d5-4a66-8a12-aabab8016732\.user_uploaded\uploaded_media_1797445597067.mp3")
    if not audio_path.exists():
        print(f"Erro: Arquivo {audio_path} não encontrado!")
        sys.exit(1)

    print(f"=== INICIANDO TESTE DO PIPELINE NO ÁUDIO: {audio_path.name} ===")
    print(f"Tamanho do arquivo: {audio_path.stat().st_size / (1024*1024):.2f} MB")

    pm = ProjectManager()
    
    # Notificação de progresso no console
    def progress_listener(payload):
        if payload.get("type") == "project_progress":
            print(f"[{payload['progress_pct']}%] STATUS: {payload['status']} | ETAPA: {payload['current_stage']}")

    pm.add_listener(progress_listener)

    raw_bytes = audio_path.read_bytes()
    t0 = time.time()

    project = pm.create_project_from_upload(
        filename="Vencer_ou_Vencer_Adriano.mp3",
        raw_bytes=raw_bytes,
        name="Vencer ou Vencer - Adriano Plena Unção",
        grid_mode=GridMode.TEMPO_MAP,
        routing_mode=RoutingMode.SPLIT_LR,
        processing_profile=ProcessingProfile.CPU_OTIMIZADO
    )

    print(f"\n[Projeto Criado] ID: {project.id}")
    
    # Executa o pipeline de forma síncrona
    pm._run_pipeline(project.id)

    # Recarrega o projeto processado
    proj = pm.load_project(project.id)
    pdir = pm.project_dir(proj.id)

    print(f"\n=== RESULTADOS DA ANÁLISE E PROCESSAMENTO ===")
    print(f"BPM Médio: {proj.analysis.bpm_mean:.2f} (Min: {proj.analysis.bpm_min:.1f}, Max: {proj.analysis.bpm_max:.1f})")
    print(f"Tom Musical: {proj.analysis.musical_key}")
    print(f"Fórmula de Compasso: {proj.analysis.time_signature}")
    print(f"Duração Total (com Pré-contagem): {proj.analysis.duration_sec:.2f}s")
    print(f"Beats Detectados: {len(proj.analysis.beats)}")
    print(f"Downbeats (Inícios de Compasso): {len(proj.analysis.downbeats)}")
    print(f"\n--- SEÇÕES MAPEADAS ({len(proj.sections)}) ---")
    for sec in proj.sections:
        print(f"  • {sec.name} [{sec.start_bar} - {sec.end_bar} bar | {sec.start_sec:.2f}s - {sec.end_sec:.2f}s] Cue: '{sec.cue_voice_text}' | File: {Path(sec.cue_wav_file).name if sec.cue_wav_file else 'Nenhum'}")

    print(f"\n--- LETRA TRANCCRITA ({len(proj.lyrics_lines)} linhas) ---")
    print(proj.lyrics_text[:500] if proj.lyrics_text else "Nenhuma letra transcrita")

    print("\n--- GERANDO EXPORTAÇÕES DE SAÍDA ---")
    out_dir = Path(r"d:\Denis\PROJETOS\CRIADOR DE VS E SEPRARADOR DE AUDIOS\projetos_teste_saida\Vencer_ou_Vencer_Validation")
    out_dir.mkdir(parents=True, exist_ok=True)

    # MP3 Split L/R Instrumentos
    mp3_inst = out_dir / "Vencer_ou_Vencer_VS_Instrumentos_LR.mp3"
    export_split_lr_mp3(proj, pdir, "instruments", mp3_inst)
    print(f"✔ MP3 Instrumentos L/R gerado: {mp3_inst} ({mp3_inst.stat().st_size / (1024*1024):.2f} MB)")

    # MP3 Split L/R Vozes
    mp3_vox = out_dir / "Vencer_ou_Vencer_VS_Vozes_LR.mp3"
    export_split_lr_mp3(proj, pdir, "vocals", mp3_vox)
    print(f"✔ MP3 Vozes L/R gerado: {mp3_vox} ({mp3_vox.stat().st_size / (1024*1024):.2f} MB)")

    # PDF Banda
    pdf_out = out_dir / "Vencer_ou_Vencer_Mapa_e_Letra.pdf"
    generate_band_pdf(proj, pdf_out)
    print(f"✔ PDF da Banda gerado: {pdf_out} ({pdf_out.stat().st_size / 1024:.2f} KB)")

    # Copia Reaper RPP
    rpp_src = Path(proj.reaper_project_path)
    if rpp_src.exists():
        rpp_dst = out_dir / "Vencer_ou_Vencer.rpp"
        shutil.copy(rpp_src, rpp_dst)
        print(f"✔ Projeto REAPER copiado: {rpp_dst}")

    t_total = time.time() - t0
    print(f"\n=== PIPELINE CONCLUÍDO COM SUCESSO EM {t_total:.1f} SEGUNDOS! ===")

if __name__ == "__main__":
    main()
