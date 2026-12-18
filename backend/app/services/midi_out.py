"""Saída MIDI Out para automação de Telão (Holyrics / ProPresenter) e Iluminação DMX por seção."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.config import PROJECTS_DIR

logger = logging.getLogger("worshipvs.midi_out")

DEFAULT_SECTION_MAPPINGS: dict[str, dict] = {
    "Intro": {"type": "note", "number": 60},
    "Verso": {"type": "note", "number": 61},
    "Pré-Refrão": {"type": "note", "number": 62},
    "Refrão": {"type": "note", "number": 63},
    "Ponte": {"type": "note", "number": 64},
    "Solo": {"type": "note", "number": 65},
    "Ministrando": {"type": "note", "number": 66},
    "Final": {"type": "note", "number": 67},
    "Espontâneo": {"type": "note", "number": 68},
}


class MidiOutTrigger(BaseModel):
    type: Literal["note", "pc"] = "note"
    number: int = 60


class MidiOutConfig(BaseModel):
    enabled: bool = False
    port_name: Optional[str] = None
    channel: int = Field(default=1, ge=1, le=16)
    triggers: dict[str, MidiOutTrigger] = Field(
        default_factory=lambda: {
            k: MidiOutTrigger.model_validate(v) for k, v in DEFAULT_SECTION_MAPPINGS.items()
        }
    )


def list_midi_output_ports() -> list[str]:
    try:
        import mido

        return list(mido.get_output_names())
    except Exception as exc:
        logger.debug("MIDI Out indisponível (%s).", exc)
        return []


class MidiOutDispatcher:
    """Envia mensagens Note On / Program Change para portas virtuais (loopMIDI) ou interfaces USB-MIDI."""

    def __init__(self) -> None:
        self._config_path: Path = PROJECTS_DIR / "_midi_out_config.json"
        self._config: MidiOutConfig = self._load_config()
        self._port = None
        self._opened_name: Optional[str] = None

    def _load_config(self) -> MidiOutConfig:
        if self._config_path.exists():
            try:
                return MidiOutConfig.model_validate_json(
                    self._config_path.read_text(encoding="utf-8")
                )
            except Exception:
                pass
        return MidiOutConfig()

    def get_config(self) -> MidiOutConfig:
        return self._config

    def save_config(self, cfg: MidiOutConfig) -> MidiOutConfig:
        self._config = cfg
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        self._config_path.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
        self._close_port()
        return cfg

    def _close_port(self) -> None:
        if self._port is not None:
            try:
                self._port.close()
            except Exception:
                pass
            self._port = None
            self._opened_name = None

    def _ensure_port(self):
        if not self._config.enabled or not self._config.port_name:
            return None
        if self._port is not None and self._opened_name == self._config.port_name:
            return self._port
        self._close_port()
        try:
            import mido

            self._port = mido.open_output(self._config.port_name)
            self._opened_name = self._config.port_name
            return self._port
        except Exception as exc:
            logger.warning("Não foi possível abrir porta MIDI '%s': %s", self._config.port_name, exc)
            return None

    def send_trigger(self, msg_type: str, number: int, channel: int) -> bool:
        port = self._ensure_port()
        if port is None:
            return False
        try:
            import mido

            ch_zero = max(0, min(15, channel - 1))
            num = max(0, min(127, int(number)))
            if msg_type == "pc":
                port.send(mido.Message("program_change", channel=ch_zero, program=num))
            else:
                port.send(mido.Message("note_on", channel=ch_zero, note=num, velocity=110))
                port.send(mido.Message("note_off", channel=ch_zero, note=num, velocity=0))
            return True
        except Exception as exc:
            logger.warning("Erro ao enviar gatilho MIDI: %s", exc)
            return False

    def send_section_trigger(self, section_label: str) -> bool:
        if not self._config.enabled:
            return False
        trig = self._config.triggers.get(section_label)
        if trig is None:
            # Tenta casar prefixo (ex: "Refrão 2" -> "Refrão")
            for k, v in self._config.triggers.items():
                if section_label.lower().startswith(k.lower()):
                    trig = v
                    break
        if trig is None:
            return False
        return self.send_trigger(trig.type, trig.number, self._config.channel)
