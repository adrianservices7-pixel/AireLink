import ipaddress
import json
import os
import socket
from dataclasses import dataclass
from pathlib import Path

import pywintypes
import win32api
import win32crypt
import win32gui
import win32process

ASSETS = Path(__file__).resolve().parents[1] / "assets"
DATA = Path(os.environ["LOCALAPPDATA"]) / "AireLink"
AUDIO = {".mp3", ".aac", ".flac", ".wav", ".m4a"}
PHOTOS = {".jpg", ".jpeg", ".png"}
VIDEO = {".mp4", ".mkv", ".mov", ".avi", ".webm"}
PROFILES = ["Automático", "Cine", "Trabajo", "Juego"]


@dataclass
class Device:
    key: str
    name: str
    host: str
    family: str
    info: object
    audio_only: bool = False


@dataclass
class Source:
    kind: str
    name: str
    value: str = ""
    extra: bool = False

    @property
    def file(self):
        return self.kind == "Archivo"

    @property
    def audio(self):
        return self.kind == "Audio" or (
            self.file and Path(self.value).suffix.lower() in AUDIO
        )

    def profile(self, requested):
        if requested != "Automático":
            return requested
        if self.file or self.audio:
            return "Cine"
        name = self.name.lower()
        if any(
            x in name
            for x in (
                "steam",
                "game",
                "juego",
                "minecraft",
                "fortnite",
                "valorant",
                "rocket league",
            )
        ):
            return "Juego"
        if any(
            x in name for x in ("vlc", "netflix", "youtube", "mpv", "plex", "películas")
        ):
            return "Cine"
        return "Trabajo"


def monitors():
    devices = [win32api.GetMonitorInfo(h) for h, _, _ in win32api.EnumDisplayMonitors()]
    return {
        d["Device"]: d["Monitor"] for d in sorted(devices, key=lambda x: -x["Flags"])
    }


def windows():
    items = []

    def add(h, _):
        title = win32gui.GetWindowText(h)
        pid = win32process.GetWindowThreadProcessId(h)[1]
        if (
            title
            and pid != os.getpid()
            and win32gui.IsWindowVisible(h)
            and title != "Program Manager"
        ):
            items.append(Source("Ventana", title, f"{h}/{pid}"))

    win32gui.EnumWindows(add, None)
    return sorted(items, key=lambda x: x.name.lower())


def validate(s):
    if s.file:
        if (
            not Path(s.value).is_file()
            or Path(s.value).suffix.lower() not in AUDIO | VIDEO | PHOTOS
        ):
            raise ValueError("Elige un archivo multimedia disponible.")
    elif s.kind == "Pantalla":
        if s.extra:
            from .platform_win import VirtualScreen

            if VirtualScreen.find(set(), {s.value}) != s.value:
                raise ValueError("El monitor extra se desconectó.")
        if s.value not in monitors():
            raise ValueError("La pantalla ya no está conectada.")
    elif s.kind == "Ventana":
        if not any(w.value == s.value for w in windows()) or win32gui.IsIconic(
            int(s.value.split("/")[0])
        ):
            raise ValueError("Abre o restaura la ventana seleccionada.")
    elif s.kind != "Audio":
        raise ValueError("Elige un origen.")


def local_ip(host):
    ip = ipaddress.IPv4Address(host)
    if not ip.is_private or ip.is_unspecified or ip.is_multicast:
        raise ValueError("Selecciona un equipo de la red local.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((host, 9))
        return sock.getsockname()[0]


def read_data(name, default=None):
    try:
        return json.loads(
            win32crypt.CryptUnprotectData(
                (DATA / name).read_bytes(), None, None, None, 1
            )[1]
        )
    except (ValueError, OSError, pywintypes.error):
        return default


def save_data(name, data):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = DATA / (name + ".tmp")
    tmp.write_bytes(
        win32crypt.CryptProtectData(
            json.dumps(data).encode(), "AireLink", None, None, None, 1
        )
    )
    tmp.replace(DATA / name)
