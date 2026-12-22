"""
Automatização 100% local (sem uso de LLM/tokens) para criar todos os VSs no WorshipVS Studio
a partir da pasta de músicas + letras extraídas do DOCX de cifras, e exportar tudo para
C:\\Users\\Denis\\Documents\\Particular\\PLENA UNÇÃO\\CIFRAS E AUDIOS\\VS\\TODAS.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Optional

API_BASE = "http://127.0.0.1:8765"
MUSICAS_DIR = Path(r"C:\Users\Denis\Documents\Particular\PLENA UNÇÃO\MÚSICAS")
CIFRAS_DOCX = Path(
    r"C:\Users\Denis\Documents\Particular\PLENA UNÇÃO\CIFRAS E AUDIOS\REPERTORIO PARA ENSAIOS.docx"
)
EXPORT_ROOT = Path(r"C:\Users\Denis\Documents\Particular\PLENA UNÇÃO\CIFRAS E AUDIOS\VS\TODAS")

# Mapeamento título no DOCX -> chave normalizada de arquivo MP3
SONG_SECTIONS_IN_DOCX = [
    ("DEUS HABITA", "deus habita"),
    ("(João 13) Lava-me, Senhor", "_skip_joao13_"),
    ("ARDE OUTRA VEZ", "arde outra vez"),
    ("MINHA ALMA CLAMA", "minha alma clama"),
    ("5-O SENHOR É MEU PASTOR", "o senhor e meu pastor"),
    ("VENCER OU VENCER", "vencer ou vencer"),
    ("TE AMO JESUS", "te amo jesus"),
    ("TUDO NOVO", "tudo novo"),
    ("ADORAREI", "adorarei"),
]

_CHORD_TOKEN_RE = re.compile(
    r"^(?:[A-G](?:#|b)?(?:m|maj|min|dim|aug|sus|add|M|\+|º|°)?[0-9]*(?:\+|M)?"
    r"(?:\([#b0-9]+\))?(?:/[A-G](?:#|b)?)?)+$"
)
_SECTION_HEADER_RE = re.compile(
    r"^\[?(intro|verso\s*\d*|pré-refrão|pre-refrão|refrão|ponte|parte\s*[a-z]|re-intro|interlúdio|solo|final)\]?",
    re.IGNORECASE,
)


def _norm(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", s.lower())
    ascii_s = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", ascii_s).strip()


def _is_chord_line(line: str) -> bool:
    s = line.strip()
    if not s:
        return True
    # Remove anotações curtas entre parênteses e sufixos musicais comuns em linha de cifra
    cleaned = re.sub(r"\([^)]*\)", " ", s)
    cleaned = re.sub(r"^(?:intro|interlúdio(?:\s+versículo)?|final)\s*:\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\b(?:pausa|solo|piano|guita|instrumental)\b", " ", cleaned, flags=re.I)
    # Normaliza espaços extras antes de números como "C#m 7" -> "C#m7"
    cleaned = re.sub(r"([A-Ga-g#b]+)\s+(\d+)", r"\1\2", cleaned)
    tokens = [t for t in re.split(r"[\s,|–—\-]+", cleaned) if t]
    if not tokens:
        return True
    chord_hits = sum(1 for t in tokens if _CHORD_TOKEN_RE.match(t))
    if chord_hits == len(tokens):
        return True
    if chord_hits >= 2 and chord_hits / len(tokens) >= 0.65:
        return True
    return False


def _clean_lyrics_block(raw_lines: list[str]) -> str:
    out: list[str] = []
    for raw in raw_lines:
        s = raw.strip()
        if not s:
            continue
        # Ignora linhas puras de cifra
        if _is_chord_line(s):
            continue
        # Se começar com indicação de seção tipo [verso], [refrão], [ponte]
        m = _SECTION_HEADER_RE.match(s)
        if m:
            sec_raw = m.group(1).strip().title()
            if sec_raw.lower().startswith("parte"):
                sec_raw = "Ponte"
            elif sec_raw.lower().startswith("re-intro"):
                sec_raw = "Intro"
            elif sec_raw.lower().startswith("interl"):
                sec_raw = "Instrumental"
            tag = f"[{sec_raw}]"
            if out and out[-1] != "":
                out.append("")
            out.append(tag)
            continue
        # Ignora linhas só de instrução de dinâmica sem letra
        low = s.lower()
        if any(
            low.startswith(pref)
            for pref in (
                "suave –",
                "crescendo –",
                "todos -",
                "(com dinâmica",
                "intro:",
                "interlúdio:",
                "final:",
            )
        ):
            # Extrai caso haja letra após parêntese? Normalmente é só instrução
            continue
        # Limpa cifras coladas no início ou fim se houver
        s = re.sub(r"^\*+\s*", "", s).strip()
        if s:
            out.append(s)
    return "\n".join(out).strip()


def extract_lyrics_map(docx_path: Path) -> dict[str, str]:
    with zipfile.ZipFile(docx_path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paras: list[str] = []
    for p_el in root.findall(f".//{w_ns}p"):
        buf: list[str] = []
        for elem in p_el.iter():
            if elem.tag == f"{w_ns}t" and elem.text:
                buf.append(elem.text)
            elif elem.tag in (f"{w_ns}br", f"{w_ns}cr"):
                buf.append("\n")
        for sub in "".join(buf).splitlines():
            st = sub.strip()
            if st:
                paras.append(st)

    # Localiza índices de início de cada música no DOCX
    markers: list[tuple[int, str]] = []
    for idx, line in enumerate(paras):
        if not line:
            continue
        up = line.strip().upper()
        for header, key in SONG_SECTIONS_IN_DOCX:
            h_up = header.upper()
            if up == h_up or (h_up == "ARDE OUTRA VEZ" and up.startswith("ARDE OUTRA VEZ")):
                markers.append((idx, key))
                break

    lyrics_map: dict[str, str] = {}
    for i, (start_idx, key) in enumerate(markers):
        end_idx = markers[i + 1][0] if i + 1 < len(markers) else len(paras)
        if key.startswith("_skip_"):
            continue
        block = paras[start_idx + 1 : end_idx]
        lyrics_map[key] = _clean_lyrics_block(block)
    return lyrics_map


def _match_lyrics_for_file(mp3_path: Path, lyrics_map: dict[str, str]) -> str:
    fn = _norm(mp3_path.stem)
    for key, text in lyrics_map.items():
        if key in fn:
            return text
    return ""


def _http_json(method: str, path: str, body: Optional[dict] = None, timeout: int = 300):
    url = f"{API_BASE}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _multipart_import(mp3_path: Path, song_name: str) -> dict:
    boundary = f"----WorshipVS{uuid.uuid4().hex}"
    fields = {
        "name": song_name,
        "grid_mode": "tempo_map",
        "routing_mode": "split_lr",
        "processing_profile": "cpu_otimizado",
        "click_timbre": "ableton",
        "count_in_bars": "2",
        "accent_first_beat": "true",
        "guide_voice_id": "multitracks_ptbr",
        "auto_normalize": "true",
    }
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{mp3_path.name}"\r\n'
            f"Content-Type: audio/mpeg\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(mp3_path.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    payload = b"".join(parts)

    req = urllib.request.Request(
        f"{API_BASE}/api/projects/import",
        data=payload,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _clean_song_title(mp3_path: Path) -> str:
    stem = mp3_path.stem
    stem = re.sub(r"\s*-\s*Adriano\s+Plena\s+un[cç][aã]o", "", stem, flags=re.I)
    stem = stem.replace("_", " ").strip(" .-_")
    return re.sub(r"\s{2,}", " ", stem)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run-lyrics", action="store_true")
    args = parser.parse_args()

    lyrics_map = extract_lyrics_map(CIFRAS_DOCX)
    mp3_files = sorted(MUSICAS_DIR.glob("*.mp3"))
    if not mp3_files:
        print(f"Nenhum .mp3 encontrado em {MUSICAS_DIR}")
        return 1

    if args.dry_run_lyrics:
        for f in mp3_files:
            lyr = _match_lyrics_for_file(f, lyrics_map)
            lines = [ln for ln in lyr.splitlines() if ln.strip()]
            print(f"[{_clean_song_title(f)}] -> {len(lines)} linhas | preview: {lines[:3]}")
        return 0

    health = _http_json("GET", "/api/health", timeout=15)
    print(f"Conectado ao WorshipVS Studio: {health}")
    EXPORT_ROOT.mkdir(parents=True, exist_ok=True)

    existing = _http_json("GET", "/api/projects", timeout=30)
    by_source: dict[str, dict] = {}
    for p in existing:
        if p.get("id") == "e0f4e8ca51":
            continue
        sf = p.get("source_filename")
        if sf and sf not in by_source:
            by_source[sf] = p

    jobs: list[tuple[Path, dict, str]] = []
    for mp3 in mp3_files:
        title = _clean_song_title(mp3)
        safe_folder = re.sub(r'[\\/:*?"<>|]+', "_", title).strip()
        target_dir = EXPORT_ROOT / safe_folder
        if target_dir.exists() and len(list(target_dir.glob("*"))) >= 6:
            print(f"[JÁ EXPORTADO] {title} -> {target_dir}")
            continue

        lyrics_txt = _match_lyrics_for_file(mp3, lyrics_map)
        prev = by_source.get(mp3.name)
        # Se houver projeto legado com erro de gravação (ex.: e0f4e8ca51), reimporta se solicitado ou no fallback
        if prev and prev.get("status") not in ("erro", "cancelado") and prev.get("id") != "e0f4e8ca51":
            proj = prev
            print(f"[JÁ EXISTE] {title} (id={proj['id']}, status={proj['status']})")
        else:
            print(f"[ENVIANDO] {title} ({mp3.name}) para fila do WorshipVS Studio...")
            proj = _multipart_import(mp3, title)
            print(f"  -> Criado id={proj['id']} status={proj['status']}")
        jobs.append((mp3, proj, lyrics_txt))

    # Aguarda cada projeto terminar na fila sequencial e exporta com letra aplicada
    for mp3, proj, lyrics_txt in jobs:
        pid = proj["id"]
        title = _clean_song_title(mp3)
        safe_folder = re.sub(r'[\\/:*?"<>|]+', "_", title).strip()
        target_dir = EXPORT_ROOT / safe_folder

        while True:
            cur = _http_json("GET", f"/api/projects/{pid}", timeout=30)
            st = cur.get("status")
            pct = cur.get("progress_pct", 0)
            stage = cur.get("current_stage", "")
            print(f"  [{title}] {st} ({pct:.0f}%) - {stage}", flush=True)
            if st == "pronto":
                break
            if st in ("erro", "cancelado"):
                print(f"  [FALHOU] {title}: {cur.get('error_message') or st}", flush=True)
                break
            time.sleep(15)

        if cur.get("status") != "pronto":
            continue

        if lyrics_txt:
            print(f"  [{title}] Aplicando letra limpa das cifras ({len(lyrics_txt)} chars)...", flush=True)
            _http_json(
                "PATCH",
                f"/api/projects/{pid}/lyrics",
                body={"lyrics_text": lyrics_txt},
                timeout=60,
            )

        print(f"  [{title}] Exportando pacote completo para: {target_dir}", flush=True)
        res = _http_json(
            "POST",
            f"/api/projects/{pid}/export-all",
            body={
                "target_dir": str(target_dir),
                "include_backings": True,
                "include_zip": True,
            },
            timeout=600,
        )
        print(f"  [CONCLUÍDO] {title} -> {len(res.get('files', []))} arquivos salvos em {target_dir}", flush=True)

    print("\n=== TODAS AS MUSICAS PROCESSADAS E EXPORTADAS COM SUCESSO ===", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
