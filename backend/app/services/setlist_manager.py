"""Gerenciador de Setlist (Ordem de Culto Contínua) e informações do Controle Remoto Wi-Fi."""
from __future__ import annotations

import io
import json
import socket
import uuid
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from app.config import PROJECTS_DIR


class SetlistItem(BaseModel):
    project_id: str
    name: str
    musical_key: str = "C"
    bpm: float = 120.0
    keep_pad_transition: bool = True
    pad_model: str = "warm_analog"


class WorshipSetlist(BaseModel):
    id: str
    name: str
    items: list[SetlistItem] = Field(default_factory=list)


def _setlists_file() -> Path:
    return PROJECTS_DIR / "_setlists.json"


def list_setlists() -> list[WorshipSetlist]:
    f = _setlists_file()
    if not f.exists():
        return []
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
        return [WorshipSetlist.model_validate(item) for item in raw]
    except Exception:
        return []


def save_setlist(setlist: WorshipSetlist) -> WorshipSetlist:
    items = list_setlists()
    sid = setlist.id or uuid.uuid4().hex[:8]
    clean = setlist.model_copy(update={"id": sid})
    updated = [s for s in items if s.id != sid]
    updated.insert(0, clean)
    _setlists_file().parent.mkdir(parents=True, exist_ok=True)
    _setlists_file().write_text(
        json.dumps([s.model_dump() for s in updated], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return clean


def delete_setlist(setlist_id: str) -> None:
    items = [s for s in list_setlists() if s.id != setlist_id]
    _setlists_file().parent.mkdir(parents=True, exist_ok=True)
    _setlists_file().write_text(
        json.dumps([s.model_dump() for s in items], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"


def build_remote_info(port: int = 8765) -> dict[str, str]:
    ip = get_lan_ip()
    url = f"http://{ip}:{port}/remote"
    qr_svg = ""
    try:
        import qrcode
        import qrcode.image.svg

        img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf)
        qr_svg = buf.getvalue().decode("utf-8")
    except Exception:
        qr_svg = ""
    return {"lan_ip": ip, "url": url, "qr_svg": qr_svg}
