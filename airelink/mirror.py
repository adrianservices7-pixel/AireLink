"""Live screen transport. Never exposes the desktop via HTTP."""

import asyncio
import re
import struct
import subprocess
import sys
import time
from contextlib import suppress
from fractions import Fraction

import win32gui
from pyatv.const import Protocol

from .audio import MuteLocal
from .cast import CastMirror, offer
from .dxgi import dxgi_args, resolve
from .media import GPU, HIDE, Loopback, capture_input, probe_encoder
from .model import ASSETS, DATA, local_ip, monitors, validate

HELPER = (
    ASSETS.parent
    / ("mirror" if getattr(sys, "frozen", False) else "build/mirror")
    / "AireLink.Mirror.dll"
)
AUD = re.compile(b"\x00\x00\x00?\x01\x09")
IDR = re.compile(b"\x00\x00\x01[\x05\x25\x45\x65]")


def fit(w, h, maxw, maxh):
    scale = min(1, maxw / w, maxh / h)
    return max(2, int(w * scale) & ~1), max(2, int(h * scale) & ~1)


async def frames(reader):
    buf = bytearray()
    while chunk := await reader.read(65536):
        buf.extend(chunk)
        if len(buf) > 16777216:
            raise RuntimeError("El codificador no delimita los cuadros H.264.")
        marks = [m.start() for m in AUD.finditer(buf)]
        pos = 0
        for end in marks[1:]:
            frame = bytes(buf[pos:end])
            yield frame, bool(IDR.search(frame))
            pos = end
        if pos:
            del buf[:pos]


def pick(candidates, fps, rate):
    """Return the first (capture, encoder, label) that FFmpeg can really open."""
    report = []
    for capture, enc, label in candidates:
        cmd = ["ffmpeg", "-v", "error", *capture, "-frames:v", "5", "-c:v", enc]
        cmd += [*GPU[enc], "-bf", "0", "-g", str(fps), "-b:v", str(rate)]
        cmd += ["-maxrate", str(rate), "-bufsize", str(rate // 3), "-f", "null", "-"]
        try:
            run = subprocess.run(
                cmd, check=False, creationflags=HIDE, capture_output=True, timeout=8
            )
            ok, error = run.returncode == 0, run.stderr.decode(errors="replace")
        except (OSError, subprocess.TimeoutExpired) as exc:
            ok, error = False, type(exc).__name__
        report.append(f"{label} {enc} {fps} FPS {rate}: {'OK' if ok else error}")
        if ok:
            break
    with suppress(OSError):
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "captura.txt").write_text("\n".join(report), encoding="utf-8")
    return capture, enc, label


async def stop_process(proc):
    if not proc:
        return
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    await proc.communicate()


class AppleMirror:
    def __init__(self, d):
        self.device = d
        self.proc = None
        self.count = 0

    async def start(self, ask, opts, mode=None):
        if not HELPER.exists():
            raise ValueError("Falta el módulo AireLink.Mirror. Ejecuta build.ps1.")
        svc = self.device.info.get_service(Protocol.AirPlay)
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable,
            *(
                []
                if getattr(sys, "frozen", False)
                else [str(ASSETS.parent / "main.py")]
            ),
            "--airplay-worker",
            self.device.host,
            str(svc.port),
            self.device.key,
            "private" if opts["private"] else "save",
            mode or ("sound" if opts["sound"] else "silent"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=HIDE,
        )
        line = await self.read()
        if line == ["PIN"]:
            pin = await ask(self.device.name)
            if not pin or not pin.isdecimal():
                raise ValueError("Vinculación cancelada.")
            self.proc.stdin.write((pin + "\n").encode())
            await self.proc.stdin.drain()
            line = await self.read()
        if line[:2] == ["ERROR", "STREAM"] and line[2:] == ["TIMEOUT"]:
            raise RuntimeError(
                "Vínculo válido. Se agotó la espera de sincronización con la TV. Revisa el permiso UDP de AireLink en el firewall."
            )
        if not line or line[0] != "READY":
            stage = line[1] if len(line) > 1 else "HOST"
            if stage == "PIN":
                raise ValueError(
                    "No terminó la vinculación. Comprueba que el código siga vigente."
                )
            if stage == "VERIFY":
                raise ValueError(
                    "La TV no pudo verificar el vínculo guardado. Revisa el acceso AirPlay o vuelve a vincular."
                )
            if stage == "HOST":
                raise ValueError(
                    "No se pudo abrir el motor AirPlay. Revisa .NET Runtime 10 x64."
                )
            if stage == "OPEN":
                raise RuntimeError(
                    "No se pudo abrir la sesión con la TV. Comprueba que sigue en la misma red."
                )
            raise RuntimeError(
                f"AirPlay verificó el vínculo pero falló al iniciar la reproducción ({stage})."
            )
        return tuple(map(int, line[1:]))

    async def read(self):
        return (
            (await asyncio.wait_for(self.proc.stdout.readline(), 24))
            .decode()
            .strip()
            .split()
        )

    async def reports(self):
        while True:
            line = await self.read()
            if not line or line[0] != "SENT":
                raise RuntimeError("Se interrumpió AirPlay Mirroring.")
            self.count = int(line[1])

    async def close(self):
        if self.proc and self.proc.returncode is None:
            with suppress(OSError, RuntimeError):
                self.proc.stdin.write(bytes(4))
                await asyncio.wait_for(self.proc.wait(), 1.5)
        await stop_process(self.proc)


async def opus_audio(track, sync, origin):
    sound = Loopback()
    proc = task = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-loglevel",
            "error",
            *sound.args,
            "-ac",
            "2",
            "-ar",
            "48000",
            "-c:a",
            "libopus",
            "-application",
            "lowdelay",
            "-frame_duration",
            "10",
            "-b:a",
            "128k",
            "-page_duration",
            "10000",
            "-flush_packets",
            "1",
            "-f",
            "ogg",
            "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=HIDE,
        )

        async def pump():
            while True:
                block = await asyncio.to_thread(sound.read)
                proc.stdin.write(block)
                await proc.stdin.drain()

        task = asyncio.create_task(pump())
        stamp = None
        packet = bytearray()
        while True:
            header = await proc.stdout.readexactly(27)
            if header[:4] != b"OggS":
                raise RuntimeError("Audio Opus no disponible.")
            for n in await proc.stdout.readexactly(header[-1]):
                packet.extend(await proc.stdout.readexactly(n))
                if n == 255:
                    continue
                if not packet.startswith((b"OpusTags", b"OpusHead")):
                    if stamp is None:
                        stamp = time.monotonic() - origin + sync / 1000
                    track.push(bytes(packet), True, stamp)
                    stamp += 0.01
                packet.clear()
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await stop_process(proc)
        await asyncio.to_thread(sound.close)


async def mirror(source, devices, opts, level, ask, emit):
    validate(source)
    screen = source.kind == "Pantalla"
    rect = (
        monitors()[source.value]
        if screen
        else win32gui.GetWindowRect(int(source.value.split("/")[0]))
    )
    profile = source.profile(opts["profile"])
    fps = 30 if level else 60
    cap = 720 if level else opts["height"]
    rate = (
        2800000
        if level
        else 20000000
        if cap > 1080
        else 12000000
    )
    w, h = fit(rect[2] - rect[0], rect[3] - rect[1], cap * 16 // 9, cap)
    apples = []
    casts = []
    tasks = []
    proc = None
    speakers = None
    try:
        for d in devices:
            local_ip(d.host)
            emit("Conectando", "Negociando con " + d.name + "…")
            if d.family == "AirPlay":
                a = AppleMirror(d)
                apples.append(a)
                mw, mh, sound = await a.start(ask, opts)
                a.sound = sound
                w, h = fit(w, h, mw or w, mh or h)
            else:
                c = CastMirror(d)
                casts.append(c)
                limits = await c.start(
                    offer(
                        w,
                        h,
                        fps,
                        rate,
                        200 if profile == "Cine" else 100,
                        opts["sound"],
                    )
                )
                dims = limits.get("maxDimensions", {})
                w, h = fit(w, h, dims.get("width", w), dims.get("height", h))
                fps = min(
                    fps,
                    int(Fraction(str(dims.get("frameRate", fps)))),
                    int(limits.get("maxPixelsPerSecond", w * h * fps) / (w * h)),
                )
                rate = min(rate, limits.get("maxBitRate", rate))
                if fps < 1:
                    raise ValueError("El televisor no admite esta resolución.")
        for a in apples:
            a.proc.stdin.write(struct.pack("<ii", w, h))
            tasks.append(asyncio.create_task(a.reports()))
        enc = "libx264" if level >= 2 else await asyncio.to_thread(probe_encoder)
        validate(source)
        native = (w, h) == (rect[2] - rect[0], rect[3] - rect[1])
        scaling = f"scale={w}:{h}:flags=fast_bilinear,format=yuv420p"
        location = resolve(source.value) if screen and not level else None
        gdi = capture_input(source, fps)
        if not (native and enc == "h264_nvenc"):
            gdi += ["-vf", scaling]
        label = "GDI"
        capture = gdi
        if not level:
            candidates = []
            if location:
                download = "hwdownload,format=bgra," + (
                    "format=yuv420p" if native else scaling
                )
                dxgi = dxgi_args(location, fps, download)
                if native and enc == "h264_nvenc" and location[2] == 0x10DE:
                    candidates.append((dxgi_args(location, fps), enc, "DXGI directo"))
                candidates.append((dxgi, enc, "DXGI"))
                if location[0] == 0:
                    # FFmpeg's encoder never sees this capture device, so NVENC
                    # can open on the NVIDIA card while another GPU draws.
                    graph = f"ddagrab=output_idx={location[1]}:framerate={fps},"
                    isolated = ["-f", "lavfi", "-i", graph + download]
                    candidates.append((isolated, enc, "DXGI aislado"))
            candidates.append((gdi, enc, "GDI"))
            software = capture_input(source, fps) + ["-vf", scaling]
            if location:
                candidates.append((dxgi, "libx264", "DXGI"))
            candidates.append((software, "libx264", "GDI"))
            capture, enc, label = await asyncio.to_thread(pick, candidates, fps, rate)
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-nostats",
            "-progress",
            "pipe:2",
            *capture,
            "-fps_mode",
            "passthrough",
            "-c:v",
            enc,
            *GPU[enc],
            "-bf",
            "0",
            "-g",
            str(fps),
            "-b:v",
            str(rate),
            "-maxrate",
            str(rate),
            "-bufsize",
            str(rate // 3),
            "-bsf:v",
            "h264_metadata=aud=insert",
            "-flush_packets",
            "1",
            "-f",
            "h264",
            "pipe:1",
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
            creationflags=HIDE,
        )
        origin = last = time.monotonic()
        stats = {}
        errors = []

        async def progress():
            while line := await proc.stderr.readline():
                text = line.decode(errors="replace").strip()
                if not re.match(r"\w+=", text):
                    errors[:] = [*errors[-7:], text]
                k, _, v = text.partition("=")
                if k in ("drop_frames", "fps", "speed"):
                    stats[k] = v

        tasks.append(asyncio.create_task(progress()))
        for c in casts:
            if c.audio:
                tasks.append(
                    asyncio.create_task(opus_audio(c.audio, opts["sync"], origin))
                )
        total = 0
        prev = [0] * len(apples)
        stalled = 0
        started = False
        stream = frames(proc.stdout)
        while True:
            try:
                async with asyncio.timeout(6):
                    frame, key = await anext(stream)
            except (TimeoutError, StopAsyncIteration):
                await asyncio.sleep(0.3)  # let FFmpeg's message arrive
                raise RuntimeError(
                    "Sin vídeo. Comprueba que el origen siga visible y FFmpeg funcione."
                    + "".join("\n" + line for line in errors)
                )
            now = time.monotonic()
            for task in tasks:
                if task.done() and task.exception():
                    raise task.exception()
            for a in apples:
                a.proc.stdin.write(struct.pack("<I", len(frame)) + frame)
                async with asyncio.timeout(2):
                    await a.proc.stdin.drain()
            for c in casts:
                c.video.push(frame, key, now - origin)
            total += 1
            if now - last >= 1:
                validate(source)
                if screen and monitors().get(source.value) != rect:
                    raise ValueError(
                        "La disposición de pantallas cambió. Selecciona la pantalla de nuevo."
                    )
                counts = [a.count for a in apples]
                stalled = (
                    stalled + 1 if any(n <= p for n, p in zip(counts, prev)) else 0
                )
                prev = counts
                if stalled > 4 or any(now - c.video.last_ack > 7 for c in casts):
                    raise RuntimeError(
                        "El receptor dejó de responder. Verifica Wi-Fi y firewall."
                    )
                if (
                    not started
                    and all(counts)
                    and all(c.video.confirmed for c in casts)
                ):
                    muted = opts["sound"] and (
                        any(not a.sound for a in apples)
                        or any(not c.audio for c in casts)
                    )
                    emit(
                        "Transmitiendo",
                        f"{w} × {h}   ·   {fps} FPS   ·   {profile}   ·   {enc}"
                        + f"   ·   {label}"
                        + ("   ·   Audio parcial o ausente" if muted else ""),
                    )
                    started = True
                    # Mute only once the receiver is really getting the audio.
                    if opts.get("mute_pc") and not muted:
                        try:
                            speakers = MuteLocal()
                        except OSError as exc:
                            emit("Transmitiendo", f"Audio en TV y PC. {exc}")
                emit(
                    "stats",
                    f"{total / (now - last):.1f} FPS   ·   {stats.get('drop_frames', '—')} perdidos   ·   {sum(c.video.retries for c in casts)} reenvíos",
                )
                total = 0
                last = now
    finally:
        if speakers:
            speakers.restore()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(
            stop_process(proc),
            *(m.close() for m in apples + casts),
            return_exceptions=True,
        )
