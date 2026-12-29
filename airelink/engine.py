import asyncio
import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .filecast import play
from .media import Pipeline, probe_encoder
from .mirror import mirror
from .model import DATA, PHOTOS, local_ip, save_data, validate
from .receivers import apple_config, apple_send, cast_send, discover
from .server import Portal


class Engine(QObject):
    event = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.current = self.pending = None

    def launch(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def stop(self):
        def cancel():
            if self.current and not self.current.cancelling():
                self.current.cancel()

        self.loop.call_soon_threadsafe(cancel)

    async def scan(self):
        try:
            self.event.emit("devices", await discover())
        except (RuntimeError, OSError, ValueError) as exc:
            self.event.emit("devices", ([], [type(exc).__name__]))

    async def network(self):
        script = """$p=Get-NetConnectionProfile | Select-Object -First 1
if (!$p) { 'offline'; exit }
$kind=(Get-NetAdapter -InterfaceIndex $p.InterfaceIndex).NdisPhysicalMedium
$cat=$p.NetworkCategory.ToString().Replace('DomainAuthenticated','Domain')
$fw=(Get-NetFirewallProfile -Name $cat).Enabled
"$kind|$cat|$fw" """
        try:
            cmd = [
                os.path.join(
                    os.environ["SystemRoot"],
                    "System32",
                    "WindowsPowerShell",
                    "v1.0",
                    "powershell.exe",
                ),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script,
            ]
            result = await asyncio.to_thread(
                subprocess.run,
                cmd,
                capture_output=True,
                timeout=12,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            line = result.stdout.decode(errors="replace").strip()
            if line == "offline":
                msg = "Windows no detecta una red conectada."
            else:
                kind, category, firewall = line.split("|")
                mode = {
                    "Public": "Pública",
                    "Private": "Privada",
                    "Domain": "Dominio",
                }.get(category, "Red local")
                net = (
                    "Wi-Fi"
                    if kind in ("9", "1") or "802.11" in kind
                    else "Interfaz de red"
                )
                fw = {"True": "activo", "False": "inactivo"}.get(firewall, "sin datos")
                msg = f"{net}   ·   {mode}   ·   Firewall {fw}"
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            msg = "Windows no proporcionó el perfil de red y firewall."
        self.event.emit("network", msg)

    async def check(self):
        enc = await asyncio.to_thread(probe_encoder)
        self.event.emit(
            "encoder",
            enc
            if shutil.which("ffmpeg") and shutil.which("ffprobe")
            else "Instala FFmpeg y FFprobe",
        )

    async def ask(self, name):
        self.pending = self.loop.create_future()
        self.event.emit("pin", name)
        try:
            return await asyncio.wait_for(self.pending, 85)
        finally:
            self.pending = None

    def answer(self, pin):
        def resolve():
            if self.pending and not self.pending.done():
                self.pending.set_result(pin)

        self.loop.call_soon_threadsafe(resolve)

    async def latency(self, d):
        while True:
            then = time.monotonic()
            port = d.info.port if d.family == "Google Cast" else d.info.services[0].port
            try:
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection(d.host, port), 2
                )
                writer.close()
                self.event.emit("rtt", f"{1000 * (time.monotonic() - then):.0f} ms TCP")
            except OSError:
                self.event.emit("rtt", "Sin respuesta TCP")
            await asyncio.sleep(10)

    async def media(self, s, devices, opt, portal, level, emit):
        configs = {}
        for d in devices:
            if d.family == "AirPlay":
                configs[d.key] = await apple_config(
                    d, s.audio, self.ask, opt["private"]
                )
        temp = tempfile.TemporaryDirectory(
            prefix="AireLink-", ignore_cleanup_errors=True
        )
        pipe = Pipeline(portal, temp.name, emit)
        jobs = []
        try:
            await pipe.prepare(s, opt, bool(configs), level)
            emit("Conectando", "Esperando reproducción en el receptor…")
            flags = []
            for d in devices:
                ready = asyncio.Event()
                flags.append(ready)
                play = (
                    apple_send(d, configs[d.key], portal, ready)
                    if d.key in configs
                    else cast_send(d, portal, ready)
                )
                jobs.append(asyncio.create_task(play))
            started = None
            while True:
                if pipe.proc and not s.file and pipe.proc.poll() is not None:
                    raise RuntimeError("Se perdió la salida de audio.")
                for task in jobs:
                    if task.done() and task.exception():
                        raise task.exception()
                if all(t.done() for t in jobs):
                    if not s.file:
                        raise RuntimeError("Se interrumpió el audio.")
                    return
                if not started and all(
                    f.is_set() or t.done() for f, t in zip(flags, jobs)
                ):
                    started = time.monotonic()
                    emit(
                        "Transmitiendo",
                        f"{len(devices)} destino(s)   ·   {pipe.encoder}",
                    )
                if (
                    started
                    and s.file
                    and Path(s.value).suffix.lower() in PHOTOS
                    and time.monotonic() - started > 10
                ):
                    return
                await asyncio.sleep(0.3)
        finally:
            for t in jobs:
                t.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            await pipe.close()
            temp.cleanup()

    async def run(self, s, devices, opt):
        self.current = asyncio.current_task()
        emit = self.event.emit
        outcome = "stop"
        latency = None
        try:
            validate(s)
            if not s.audio and any(d.audio_only for d in devices):
                raise ValueError("Elige solo receptores de vídeo.")
            ips = {local_ip(d.host) for d in devices}
            if len(ips) != 1:
                raise ValueError("Selecciona dispositivos de la misma red.")
            ip = ips.pop()
            # Films and photos go to AirPlay screens through the mirroring channel.
            film = s.file and not s.audio
            film = film and any(d.family == "AirPlay" for d in devices)
            if film and len(devices) != 1:
                raise ValueError(
                    "Para vídeos y fotos por AirPlay, elige solo ese receptor."
                )
            latency = asyncio.create_task(self.latency(devices[0]))
            for level in range(3):
                control = (
                    (lambda cmd: emit("command", cmd))
                    if opt["qr"] and not opt["private"]
                    else None
                )
                portal = Portal(ip, [d.host for d in devices], control)

                def update(kind, msg):
                    if kind == "Transmitiendo" and not opt["private"]:
                        save_data(
                            "last",
                            {
                                "source": vars(s),
                                "keys": [d.key for d in devices],
                                "profile": opt["profile"],
                            },
                        )
                    emit(kind, msg)

                try:
                    live = not s.file and not s.audio
                    if control or not (live or film):
                        await portal.start()
                        if control:
                            emit("qr", portal.base + portal.remote)
                    if film:
                        await play(s, devices[0], opt, self.ask, update)
                    elif live:
                        await mirror(s, devices, opt, level, self.ask, update)
                    else:
                        await self.media(s, devices, opt, portal, level, update)
                    outcome = "next" if s.file else "stop"
                    break
                except (ValueError, FileNotFoundError):
                    raise
                except Exception as exc:
                    with suppress(OSError):
                        DATA.mkdir(parents=True, exist_ok=True)
                        with open(
                            DATA / "ultimo-error.txt",
                            "a" if level else "w",
                            encoding="utf-8",
                        ) as log:
                            log.write(
                                f"Intento {level + 1}: {type(exc).__name__}: {exc}\n"
                            )
                    if level == 2 or type(exc).__name__ in (
                        "PairingError",
                        "AuthenticationError",
                    ):
                        raise
                    emit(
                        "Recuperando",
                        "Reintentando con calidad reducida…"
                        if not level
                        else "Probando codificación por software…",
                    )
                finally:
                    await portal.close()
                    emit("qr", "")
                await asyncio.sleep(1.5)
        except asyncio.CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001 - top-level session boundary for third-party drivers
            reason = (
                str(exc)
                if isinstance(exc, (RuntimeError, ValueError))
                else "Comprueba red, emparejamiento y FFmpeg ("
                + type(exc).__name__
                + ")."
            )
            emit("Error", reason)
            outcome = "error"
        finally:
            if latency:
                latency.cancel()
            self.current = None
            emit("end", outcome)