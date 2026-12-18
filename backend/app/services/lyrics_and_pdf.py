"""Transcrição de letra alinhada ao mapa da música e geração de PDF completo para a banda."""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

import requests
from fpdf import FPDF

from app.config import BACKEND_DIR, IS_FROZEN, MODELS_DIR
from app.models.project import LyricLine, SongSection, StemId, VSProject

logger = logging.getLogger("worshipvs.lyrics_pdf")


def _fmt_mmss(sec: float) -> str:
    m = int(sec // 60)
    s = int(sec % 60)
    return f"{m:02d}:{s:02d}"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (59, 130, 246)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def align_lyrics_to_sections(
    lines: list[LyricLine],
    sections: list[SongSection],
) -> tuple[list[LyricLine], str]:
    """Associa cada verso transcrito à sua seção musical e monta texto estruturado."""
    aligned: list[LyricLine] = []
    grouped: dict[str, list[str]] = {sec.id: [] for sec in sections}

    for ln in lines:
        mid = 0.5 * (ln.start_sec + ln.end_sec)
        sec_id = sections[-1].id if sections else None
        for sec in sections:
            if sec.start_sec <= mid < sec.end_sec:
                sec_id = sec.id
                break
        aligned.append(ln.model_copy(update={"section_id": sec_id}))
        if sec_id and sec_id in grouped:
            grouped[sec_id].append(ln.text)

    blocks: list[str] = []
    for sec in sections:
        bars = max(1, sec.end_bar - sec.start_bar)
        header = f"[{sec.name.upper()} • {_fmt_mmss(sec.start_sec)} • {bars} compassos]"
        sec_lines = grouped.get(sec.id, [])
        if sec_lines:
            blocks.append(header + "\n" + "\n".join(sec_lines))
        else:
            blocks.append(header + "\n(Instrumental / Sem letra vocal)")

    return aligned, "\n\n".join(blocks)


_WORSHIP_WHITELIST = {
    "deus", "jesus", "senhor", "yeshua", "adonai", "elohim", "aleluia", "hosana",
    "glória", "espírito", "santo", "amém", "romper", "multidões", "multidão",
    "milagres", "adoração", "louvor", "te", "ti", "tu", "ele", "pra", "pro",
}

_WORSHIP_FIXES = {
    "multigões": "multidões",
    "multigoes": "multidões",
    "sem quer": "sei que há",
    "possíveis": "impossíveis",
    "possiveis": "impossíveis",
}

_spell_pt = None


def _get_spellchecker():
    global _spell_pt
    if _spell_pt is not None:
        return _spell_pt
    try:
        from spellchecker import SpellChecker

        sp = SpellChecker(language="pt")
        sp.word_frequency.load_words(list(_WORSHIP_WHITELIST))
        _spell_pt = sp
        return _spell_pt
    except Exception as exc:
        logger.warning("Corretor ortográfico indisponível (%s).", exc)
        return None


def correct_ptbr_lyrics(text: str) -> str:
    """Corrige erros comuns de transcrição e ortografia em Português-BR."""
    if not text.strip():
        return text

    out = text
    for wrong, right in _WORSHIP_FIXES.items():
        def _repl_fix(m: re.Match[str], target: str = right) -> str:
            orig = m.group(0)
            if orig and orig[0].isupper():
                return target[0].upper() + target[1:]
            return target

        out = re.sub(rf"\b{re.escape(wrong)}\b", _repl_fix, out, flags=re.IGNORECASE)

    sp = _get_spellchecker()
    if sp is None:
        return out

    def _fix_token(m: re.Match[str]) -> str:
        word = m.group(0)
        low = word.lower()
        if len(low) <= 3 or low in _WORSHIP_WHITELIST or low in sp:
            return word
        corr = sp.correction(low)
        if not corr or corr == low:
            return word
        if word[0].isupper():
            return corr.capitalize()
        return corr

    return re.sub(r"[A-Za-zÀ-ÖØ-öø-ÿ]+", _fix_token, out)


def fetch_official_lyrics_lrclib(
    title: str,
    artist: str = "",
    sections: list[SongSection] | None = None,
    count_in_sec: float = 0.0,
) -> tuple[list[LyricLine], str] | None:
    """Busca letra oficial (preferencialmente sincronizada LRC) na API pública LRCLIB."""
    headers = {"User-Agent": "WorshipVSStudio/1.0 (worship-vs-desktop)"}
    params = {"q": f"{title} {artist}".strip()}
    resp = requests.get("https://lrclib.net/api/search", headers=headers, params=params, timeout=10)
    resp.raise_for_status()
    results = resp.json()
    if not results:
        return None

    chosen = next((r for r in results if r.get("syncedLyrics")), results[0])
    synced = chosen.get("syncedLyrics")
    plain = chosen.get("plainLyrics")

    if synced:
        parsed: list[LyricLine] = []
        pattern = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.+)")
        raw_entries: list[tuple[float, str]] = []
        for row in synced.splitlines():
            m = pattern.match(row.strip())
            if m:
                t_sec = int(m.group(1)) * 60.0 + float(m.group(2)) + count_in_sec
                txt = m.group(3).strip()
                if txt:
                    raw_entries.append((t_sec, txt))
        for idx, (t_sec, txt) in enumerate(raw_entries):
            next_t = raw_entries[idx + 1][0] if idx + 1 < len(raw_entries) else t_sec + 4.0
            parsed.append(LyricLine(start_sec=round(t_sec, 3), end_sec=round(next_t, 3), text=txt))
        if parsed:
            return align_lyrics_to_sections(parsed, sections or [])

    if plain:
        return [], plain.strip()
    return None


def transcribe_project_lyrics(project: VSProject, project_dir: Path) -> tuple[list[LyricLine], str]:
    """Executa faster-whisper medium sobre a Voz Principal em subprocesso isolado + corretor PT-BR."""
    lead_wav = project_dir / "stems" / f"{StemId.VOZ_PRINCIPAL.value}.wav"
    if not lead_wav.exists():
        lead_wav = project_dir / "work" / "aligned.wav"
    if not lead_wav.exists():
        raise FileNotFoundError("Áudio da Voz Principal não encontrado para transcrição.")

    out_json = project_dir / "work" / "lyrics_whisper.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    if out_json.exists():
        out_json.unlink()

    whisper_dir = MODELS_DIR / "whisper"
    worker_args = [
        "--input",
        str(lead_wav),
        "--output-json",
        str(out_json),
        "--model-dir",
        str(whisper_dir),
        "--model-size",
        "medium",
        "--language",
        "pt",
    ]
    if IS_FROZEN:
        cmd = [sys.executable, "--lyrics-worker", *worker_args]
    else:
        cmd = [sys.executable, "-m", "app.services.lyrics_worker", *worker_args]

    proc = subprocess.run(cmd, cwd=str(BACKEND_DIR), capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not out_json.exists():
        raise RuntimeError(
            f"Transcrição Whisper falhou: {proc.stderr.strip() or proc.stdout.strip()}"
        )

    payload = json.loads(out_json.read_text(encoding="utf-8"))
    raw_lines = [
        LyricLine(
            start_sec=item["start_sec"],
            end_sec=item["end_sec"],
            text=correct_ptbr_lyrics(item["text"]),
        )
        for item in payload.get("lines", [])
    ]
    return align_lyrics_to_sections(raw_lines, project.sections)


class _BandSheetPDF(FPDF):
    def __init__(self, song_title: str, font_family: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self._song_title = song_title
        self._ff = font_family

    def footer(self) -> None:
        self.set_y(-13)
        self.set_font(self._ff, "", 8)
        self.set_text_color(120, 130, 145)
        self.cell(
            0,
            8,
            f"WorshipVS Studio • {self._song_title} • Página {self.page_no()}",
            align="C",
        )


def _setup_unicode_font(pdf: FPDF) -> str:
    """Registra fonte Unicode TrueType do Windows para suportar acentuação PT-BR completa."""
    candidates = [
        (Path(r"C:\Windows\Fonts\segoeui.ttf"), Path(r"C:\Windows\Fonts\segoeuib.ttf"), "SegoeUI"),
        (Path(r"C:\Windows\Fonts\arial.ttf"), Path(r"C:\Windows\Fonts\arialbd.ttf"), "ArialWin"),
    ]
    for reg, bold, name in candidates:
        if reg.exists() and bold.exists():
            pdf.add_font(name, "", str(reg))
            pdf.add_font(name, "B", str(bold))
            return name
    return "helvetica"


def _safe_txt(txt: str, font_family: str) -> str:
    if font_family != "helvetica":
        return txt
    return txt.encode("latin-1", "replace").decode("latin-1")


def _safe_multi_cell(pdf: FPDF, line_h: float, text: str, font_family: str) -> None:
    """Garante largura útil explícita e quebra de tokens longos para evitar FPDFException."""
    cleaned_lines: list[str] = []
    for raw_line in text.splitlines() or [""]:
        words = []
        for tok in raw_line.split(" "):
            if len(tok) > 55:
                words.extend(tok[i : i + 55] for i in range(0, len(tok), 55))
            else:
                words.append(tok)
        cleaned_lines.append(" ".join(words))
    safe_body = _safe_txt("\n".join(cleaned_lines), font_family)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(pdf.epw, line_h, safe_body, new_x="LMARGIN", new_y="NEXT")


def _render_project_sheet(pdf: FPDF, project: VSProject, ff: str) -> None:
    """Renderiza uma página (ou mais) com o cabeçalho técnico, mapa visual e letra de uma música."""
    pdf.add_page()

    # Faixa superior escura com Título e Badges Técnicos
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(10, 10, 190, 28, style="F")

    pdf.set_xy(15, 13)
    pdf.set_font(ff, "B", 17)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 9, _safe_txt(project.name, ff), new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(15)
    pdf.set_font(ff, "B", 10)
    pdf.set_text_color(34, 211, 238)
    dur_str = _fmt_mmss(project.analysis.duration_sec)
    meta_line = (
        f"TOM: {project.analysis.musical_key}   |   "
        f"BPM: {project.analysis.bpm_mean:.1f}"
        f"{' (Variável)' if project.analysis.has_tempo_variation else ''}   |   "
        f"COMPASSO: {project.analysis.time_signature}   |   "
        f"DURAÇÃO: {dur_str}"
    )
    pdf.cell(0, 7, _safe_txt(meta_line, ff), new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(43)

    # Mapa Visual Horizontal da Música
    pdf.set_font(ff, "B", 11)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(0, 7, _safe_txt("MAPA DA MÚSICA", ff), new_x="LMARGIN", new_y="NEXT")

    total_dur = max(1.0, project.analysis.duration_sec)
    bar_x = 10.0
    bar_y = pdf.get_y() + 1
    bar_w = 190.0
    bar_h = 10.0
    cursor_x = bar_x
    for sec in project.sections:
        w = max(4.0, ((sec.end_sec - sec.start_sec) / total_dur) * bar_w)
        if cursor_x + w > bar_x + bar_w:
            w = max(1.0, bar_x + bar_w - cursor_x)
        r, g, b = _hex_to_rgb(sec.color_hex)
        pdf.set_fill_color(r, g, b)
        pdf.rect(cursor_x, bar_y, w, bar_h, style="F")
        if w >= 14:
            pdf.set_xy(cursor_x + 1, bar_y + 2.5)
            pdf.set_font(ff, "B", 6.5)
            pdf.set_text_color(255, 255, 255)
            pdf.cell(w - 2, 5, _safe_txt(sec.name[:10], ff), align="C")
        cursor_x += w

    pdf.set_y(bar_y + bar_h + 4)

    # Grade resumida de Seções (Estrutura + Compassos + Cues)
    pdf.set_font(ff, "B", 8.5)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_text_color(51, 65, 85)
    pdf.cell(48, 6, _safe_txt("Seção", ff), border=1, fill=True)
    pdf.cell(28, 6, _safe_txt("Início - Fim", ff), border=1, fill=True, align="C")
    pdf.cell(26, 6, _safe_txt("Compassos", ff), border=1, fill=True, align="C")
    pdf.cell(88, 6, _safe_txt("Voz Guia (PT-BR)", ff), border=1, fill=True, new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(ff, "", 8.5)
    for sec in project.sections:
        r, g, b = _hex_to_rgb(sec.color_hex)
        pdf.set_text_color(r, g, b)
        pdf.cell(48, 6, _safe_txt(f"● {sec.name}", ff), border=1)
        pdf.set_text_color(30, 41, 59)
        pdf.cell(
            28,
            6,
            _safe_txt(f"{_fmt_mmss(sec.start_sec)} - {_fmt_mmss(sec.end_sec)}", ff),
            border=1,
            align="C",
        )
        bars = max(1, sec.end_bar - sec.start_bar)
        pdf.cell(26, 6, _safe_txt(f"{sec.start_bar}–{sec.end_bar} ({bars}c)", ff), border=1, align="C")
        pdf.cell(
            88,
            6,
            _safe_txt(f"{sec.cue_text} | Loop: {sec.loop_cue_text}", ff)[:52],
            border=1,
            new_x="LMARGIN",
            new_y="NEXT",
        )

    pdf.ln(5)

    # Letra Organizada por Seção
    pdf.set_font(ff, "B", 11)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(0, 7, _safe_txt("LETRA E ROTEIRO DO LOUVOR", ff), new_x="LMARGIN", new_y="NEXT")

    text_body = (project.lyrics_text or "").strip()
    if text_body:
        for block in text_body.split("\n\n"):
            lines = block.splitlines()
            if not lines:
                continue
            first = lines[0].strip()
            if first.startswith("[") and first.endswith("]"):
                pdf.set_font(ff, "B", 9.5)
                pdf.set_fill_color(226, 232, 240)
                pdf.set_text_color(15, 23, 42)
                pdf.set_x(pdf.l_margin)
                pdf.cell(pdf.epw, 6.5, _safe_txt(f" {first}", ff), fill=True, new_x="LMARGIN", new_y="NEXT")
                body = "\n".join(lines[1:]).strip()
            else:
                body = block
            if body:
                pdf.set_font(ff, "", 10)
                pdf.set_text_color(30, 41, 59)
                _safe_multi_cell(pdf, 5.5, body, ff)
            pdf.ln(2.5)
    else:
        pdf.set_font(ff, "", 10)
        pdf.set_text_color(100, 116, 139)
        _safe_multi_cell(
            pdf,
            6.0,
            "Letra ainda não transcrita. Clique em 'Transcrever Letra (IA)' ou cole a letra no painel antes de exportar.",
            ff,
        )

    if (project.band_notes or "").strip():
        pdf.ln(3)
        pdf.set_font(ff, "B", 10)
        pdf.set_text_color(180, 83, 9)
        pdf.set_x(pdf.l_margin)
        pdf.cell(0, 6, _safe_txt("OBSERVAÇÕES DE ENSAIO / BANDA", ff), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(ff, "", 9.5)
        pdf.set_text_color(51, 65, 85)
        _safe_multi_cell(pdf, 5.5, project.band_notes.strip(), ff)


def generate_band_pdf(
    project: VSProject,
    output_pdf: Path,
) -> Path:
    """Gera PDF completo da música com cabeçalho técnico, mapa visual colorido e letra."""
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    dummy = FPDF()
    ff = _setup_unicode_font(dummy)

    pdf = _BandSheetPDF(project.name, ff)
    if ff != "helvetica":
        _setup_unicode_font(pdf)
    pdf.set_auto_page_break(auto=True, margin=16)
    _render_project_sheet(pdf, project, ff)

    pdf.output(str(output_pdf))
    return output_pdf


def generate_setlist_pdf(
    setlist_name: str,
    projects: list[VSProject],
    output_pdf: Path,
    service_date: str = "",
) -> Path:
    """Gera PDF único completo do Culto: Capa de Sumário + fichas de todas as músicas na ordem."""
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    dummy = FPDF()
    ff = _setup_unicode_font(dummy)

    pdf = _BandSheetPDF(f"Setlist: {setlist_name}", ff)
    if ff != "helvetica":
        _setup_unicode_font(pdf)
    pdf.set_auto_page_break(auto=True, margin=16)

    # Capa / Sumário do Culto
    pdf.add_page()
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(10, 10, 190, 32, style="F")
    pdf.set_xy(15, 14)
    pdf.set_font(ff, "B", 18)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 9, _safe_txt(f"ROTEIRO DO CULTO — {setlist_name}", ff), new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(15)
    pdf.set_font(ff, "B", 10)
    pdf.set_text_color(34, 211, 238)
    sub_hdr = f"{len(projects)} músicas" + (f"   |   Data: {service_date}" if service_date.strip() else "")
    pdf.cell(0, 7, _safe_txt(sub_hdr, ff), new_x="LMARGIN", new_y="NEXT")

    pdf.set_y(48)
    pdf.set_font(ff, "B", 11)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(0, 8, _safe_txt("ORDEM DO LOUVOR", ff), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(ff, "B", 9)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_text_color(51, 65, 85)
    pdf.cell(14, 7, _safe_txt("#", ff), border=1, fill=True, align="C")
    pdf.cell(96, 7, _safe_txt("Música", ff), border=1, fill=True)
    pdf.cell(24, 7, _safe_txt("Tom", ff), border=1, fill=True, align="C")
    pdf.cell(28, 7, _safe_txt("BPM", ff), border=1, fill=True, align="C")
    pdf.cell(28, 7, _safe_txt("Duração", ff), border=1, fill=True, align="C", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(ff, "", 9.5)
    pdf.set_text_color(15, 23, 42)
    for idx, proj in enumerate(projects, start=1):
        pdf.cell(14, 7, _safe_txt(str(idx), ff), border=1, align="C")
        pdf.cell(96, 7, _safe_txt(proj.name[:48], ff), border=1)
        pdf.cell(24, 7, _safe_txt(proj.analysis.musical_key, ff), border=1, align="C")
        pdf.cell(28, 7, _safe_txt(f"{proj.analysis.bpm_mean:.1f}", ff), border=1, align="C")
        pdf.cell(
            28,
            7,
            _safe_txt(_fmt_mmss(proj.analysis.duration_sec), ff),
            border=1,
            align="C",
            new_x="LMARGIN",
            new_y="NEXT",
        )

    for proj in projects:
        _render_project_sheet(pdf, proj, ff)

    pdf.output(str(output_pdf))
    return output_pdf
