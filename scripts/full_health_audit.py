"""
Auditoria Geral 1-Clique do WorshipVS Studio (economia máxima de tokens).
Uso:
  backend\\.venv\\Scripts\\python.exe scripts\\full_health_audit.py --quick
  backend\\.venv\\Scripts\\python.exe scripts\\full_health_audit.py --full
  backend\\.venv\\Scripts\\python.exe scripts\\full_health_audit.py --certify
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
LOGS_DIR = ROOT_DIR / "logs"


def _check_assets() -> tuple[bool, list[str]]:
    issues: list[str] = []
    required_paths = [
        ROOT_DIR / "resources" / "bin" / "ffmpeg.exe",
        ROOT_DIR / "resources" / "models" / "beat_this_final0.onnx",
        ROOT_DIR / "models" / "piper" / "pt_BR-faber-medium.onnx",
        ROOT_DIR / "models" / "kokoro" / "kokoro-v1.0.onnx",
        BACKEND_DIR / "worshipvs-backend.spec",
        FRONTEND_DIR / "electron" / "main.ts",
    ]
    for p in required_paths:
        if not p.exists():
            issues.append(f"Ausente: {p.relative_to(ROOT_DIR)}")

    guides_dir = ROOT_DIR / "resources" / "samples" / "Portugese Guides"
    if not guides_dir.exists():
        guides_dir = ROOT_DIR / "Click_and_Guide_Samples" / "Click and Guide Samples" / "Portugese Guides"
    guide_wavs = list(guides_dir.rglob("*.wav")) if guides_dir.exists() else []
    if len(guide_wavs) < 20:
        issues.append(f"Poucos samples em Portugese Guides: {len(guide_wavs)}")

    clicks_dir = ROOT_DIR / "resources" / "samples" / "Click Tracks"
    if not clicks_dir.exists():
        clicks_dir = ROOT_DIR / "Click_and_Guide_Samples" / "Click and Guide Samples" / "Click Tracks"
    click_wavs = list(clicks_dir.rglob("*.wav")) if clicks_dir.exists() else []
    if len(click_wavs) < 10:
        issues.append(f"Poucos samples em Click Tracks: {len(click_wavs)}")

    spec_txt = (BACKEND_DIR / "worshipvs-backend.spec").read_text(encoding="utf-8")
    for mod in ("piper_tts", "spellchecker", "soxr.libs", "faster_whisper", "allin1_infer"):
        if mod not in spec_txt:
            issues.append(f"Spec PyInstaller sem '{mod}'")

    return len(issues) == 0, issues


def _check_api_and_cli() -> tuple[bool, str]:
    sys.path.insert(0, str(BACKEND_DIR))
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    r_health = client.get("/api/health")
    if r_health.status_code != 200:
        return False, f"/api/health retornou {r_health.status_code}"
    r_dev = client.get("/api/audio-devices")
    if r_dev.status_code != 200:
        return False, f"/api/audio-devices retornou {r_dev.status_code}"
    r_prev = client.post(
        "/api/guide/preview",
        json={"text": "Refrão", "voice_id": "multitracks_ptbr", "speed": 1.05},
    )
    if r_prev.status_code != 200 or len(r_prev.content) < 4000:
        return False, f"/api/guide/preview falhou ({r_prev.status_code})"
    r_pads = client.get("/api/pads/catalog")
    if r_pads.status_code != 200 or len(r_pads.json().get("models", [])) < 5:
        return False, f"/api/pads/catalog falhou ({r_pads.status_code})"
    r_remote = client.get("/api/remote/info")
    if r_remote.status_code != 200 or "/remote" not in r_remote.json().get("url", ""):
        return False, f"/api/remote/info falhou ({r_remote.status_code})"
    r_midi = client.get("/api/midi-out/ports")
    if r_midi.status_code != 200:
        return False, f"/api/midi-out/ports falhou ({r_midi.status_code})"
    h = r_health.json()
    return True, f"RAM livre={h['ram_available_gb']}GB | FFmpeg={h['ffmpeg_ok']} | Kokoro={h['kokoro_ready']} | Pads={len(r_pads.json()['models'])} | Remote OK"


def _run_pytest() -> tuple[bool, str]:
    py = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
    cmd = [str(py), "-m", "pytest", str(BACKEND_DIR / "tests" / "test_core_pipeline.py"), "-q"]
    proc = subprocess.run(cmd, cwd=str(BACKEND_DIR), capture_output=True, text=True, check=False)
    tail = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()][-2:]
    if proc.returncode != 0:
        err_tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-12:]
        return False, " | ".join(err_tail)
    return True, " | ".join(tail)


def _run_frontend_build() -> tuple[bool, str]:
    cmd = ["cmd", "/c", "npm", "run", "build"]
    proc = subprocess.run(cmd, cwd=str(FRONTEND_DIR), capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        err_lines = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-10:]
        return False, " | ".join(err_lines)
    return True, "Vite + Electron TypeScript compilados sem erros"


def main() -> int:
    parser = argparse.ArgumentParser(description="Auditoria Geral WorshipVS Studio")
    parser.add_argument("--quick", action="store_true", help="Pula build frontend para resposta rápida")
    parser.add_argument("--full", action="store_true", help="Executa todas as camadas incluindo build frontend")
    parser.add_argument("--certify", action="store_true", help="Executa a bateria completa de certificação 7 estágios")
    args = parser.parse_args()
    if args.certify:
        sys.path.insert(0, str(ROOT_DIR))
        from scripts.certify_battery import run_certification

        return run_certification()
    run_full = args.full or not args.quick

    t0 = time.time()
    report: dict[str, dict[str, object]] = {}

    ok_assets, asset_issues = _check_assets()
    report["assets_e_spec"] = {
        "ok": ok_assets,
        "detalhes": "Todos os recursos e dependências PyInstaller OK" if ok_assets else "; ".join(asset_issues),
    }

    ok_api, api_info = _check_api_and_cli()
    report["api_fastapi"] = {"ok": ok_api, "detalhes": api_info}

    ok_pytest, pytest_info = _run_pytest()
    report["pytest_core"] = {"ok": ok_pytest, "detalhes": pytest_info}

    if run_full:
        ok_fe, fe_info = _run_frontend_build()
        report["frontend_build"] = {"ok": ok_fe, "detalhes": fe_info}

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    total_sec = round(time.time() - t0, 2)
    all_ok = all(bool(item["ok"]) for item in report.values())
    out_payload = {"ok": all_ok, "duration_sec": total_sec, "checks": report}
    (LOGS_DIR / "last_audit.json").write_text(
        json.dumps(out_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"\n=== AUDITORIA WORSHIPVS STUDIO ({total_sec:.1f}s) ===")
    for name, data in report.items():
        tag = "PASSOU" if data["ok"] else "FALHOU"
        print(f"  [{tag}] {name:<18} -> {data['detalhes']}")
    print(f"Resumo salvo em: {LOGS_DIR / 'last_audit.json'}\n")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
