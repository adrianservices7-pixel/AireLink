"""Films and photos over AirPlay Mirroring. FFmpeg feeds the helper, which keeps time.

FFmpeg's messages are discarded on purpose: they contain file names.
"""

import asyncio
import codecs
import json
import struct
import subprocess
import tempfile
import time
from contextlib import suppress
from fractions import Fraction
from pathlib import Path

from .media import GPU, HIDE, probe_encoder
from .mirror import AppleMirror, fit, stop_process
from .model import PHOTOS, local_ip

HDR = {"smpte2084", "arib-std-b67"}
NVENC = ["-preset", "p4", "-tune", "ll", "-delay", "0", "-forced-idr", "1"]
ERRORS = {
    "NETWORK": "La red no sostuvo el vídeo o la TV cerró la sesión.",
    "SOURCE": "FFmpeg dejó de entregar el archivo. Comprueba que se pueda leer.",
    "VERSION": "Esta versión de WinPlay.Core no es compatible. Revisa build.ps1.",
}


STALE = (
    "El módulo AireLink.Mirror está desactualizado. Cierra AireLink (también en "
    "la bandeja) y ejecuta build.ps1."
)


def describe(data, photo=False):
    """What playback needs to know, from ffprobe's JSON."""
    streams = data.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    if not video or not video.get("width") or not video.get("height"):
        raise ValueError("El archivo no contiene imagen.")
    width, height = video["width"], video["height"]
    sar = str(video.get("sample_aspect_ratio", "1:1")).split(":")
    if len(sar) == 2 and all(n.isdigit() and int(n) for n in sar):
        width = round(width * int(sar[0]) / int(sar[1]))
    rotation = 0
    for side in video.get("side_data_list", []):
        rotation = int(side.get("rotation", rotation))
    if rotation % 180:
        width, height = height, width
    fps = Fraction(0)
    for key in ("avg_frame_rate", "r_frame_rate"):
        with suppress(ValueError, ZeroDivisionError):
            fps = fps or Fraction(video.get(key, "0"))
    fps = Fraction(10) if photo else min(fps or Fraction(30), Fraction(60))
    duration = 10.0 if photo else 0.0
    if not photo:
        with suppress(KeyError, ValueError):
            duration = float(data["format"]["duration"])
    audio = not photo and any(s.get("codec_type") == "audio" for s in streams)
    if not audio and duration <= 0:
        raise ValueError("No se pudo conocer la duración del archivo.")
    return {
        "width": width,
        "height": height,
        "fps": fps.limit_denominator(1001),
        "duration": duration,
        "audio": audio,
        "hdr": video.get("color_transfer") in HDR,
        "rotated": bool(rotation % 360),
        "photo": photo,
    }


def inspect(path):
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file"]
    cmd += ["-show_streams", "-show_format", "-of", "json", str(path)]
    try:
        run = subprocess.run(
            cmd, capture_output=True, check=False, creationflags=HIDE, timeout=15
        )
        if run.returncode:
            raise ValueError("FFprobe no pudo leer este archivo.")
        data = json.loads(run.stdout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("FFprobe no pudo leer este archivo.") from exc
    return describe(data, path.suffix.lower() in PHOTOS)


def subtitles(path, folder):
    """Copy the sidecar .srt as UTF-8. libass would garble legacy Spanish files."""
    srt = path.with_suffix(".srt")
    if not srt.is_file():
        return False
    raw = srt.read_bytes()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = raw.decode("utf-16", errors="replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
    (Path(folder) / "captions.srt").write_text(text, encoding="utf-8")
    return True


def plans(info, captions, fallback):
    """(decoder, encoder, tonemap) from cheapest to most compatible."""
    result = []
    for tonemap in [True, False] if info["hdr"] else [False]:
        if not (captions or tonemap or info["rotated"] or info["photo"]):
            result.append(("gpu", "h264_nvenc", False))
        if not info["photo"]:
            result.append(("nvdec", "h264_nvenc", tonemap))
        result.append(("cpu", "h264_nvenc", tonemap))
        if fallback not in ("h264_nvenc", "libx264"):
            result.append(("cpu", fallback, tonemap))
        result.append(("cpu", "libx264", tonemap))
    return result


def filters(info, size, decoder, tonemap, captions):
    w, h = size
    if decoder == "gpu":
        chain = [f"scale_cuda={w}:{h}:format=yuv420p", "setsar=1"]
    elif tonemap:
        chain = [
            f"zscale=w={w}:h={h}:t=linear:npl=100",
            "format=gbrpf32le",
            "zscale=p=bt709",
            "tonemap=hable:desat=0",
            "zscale=t=bt709:m=bt709:r=tv",
            "format=yuv420p",
            "setsar=1",
        ]
    else:
        chain = [f"scale={w}:{h}", "setsar=1", "format=yuv420p"]
    if captions:
        chain.append("subtitles=captions.srt")
    # Constant frame rate from zero: frame n belongs at n / fps.
    chain.append(f"fps=fps={info['fps']}:start_time=0")
    return ",".join(chain)


def command(path, info, size, plan, captions, ports=None):
    """The playback command, or a 3 s speed probe when there are no ports."""
    decoder, encoder, tonemap = plan
    cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y"]
    if decoder != "cpu":
        cmd += ["-hwaccel", "cuda"]
    if decoder == "gpu":
        cmd += ["-hwaccel_output_format", "cuda"]
    if info["photo"]:
        cmd += ["-loop", "1", "-framerate", "10"]
    cmd += ["-protocol_whitelist", "file", "-i", str(path)]
    if ports and not info["audio"]:
        silence = "anullsrc=r=44100:cl=stereo"
        cmd += ["-f", "lavfi", "-t", str(info["duration"]), "-i", silence]
    rate = 5_000_000 if size[1] <= 720 else 8_000_000
    if size[1] > 1080:
        rate = 14_000_000
    video = ["-map", "0:V:0", "-an", "-sn"]
    video += ["-vf", filters(info, size, decoder, tonemap, captions)]
    video += ["-fps_mode", "passthrough", "-c:v", encoder]
    video += NVENC if encoder == "h264_nvenc" else GPU[encoder]
    video += ["-bf", "0", "-g", str(max(1, round(info["fps"] * 2)))]
    video += ["-b:v", str(rate), "-maxrate", str(rate * 5 // 4)]
    video += ["-bufsize", str(rate), "-bsf:v", "h264_metadata=aud=insert"]
    if info["photo"]:
        video += ["-t", "10"]
    if not ports:
        return cmd + video + ["-t", "3", "-f", "null", "-"]
    cmd += video + ["-f", "h264", f"tcp://127.0.0.1:{ports[0]}"]
    cmd += ["-map", "0:a:0" if info["audio"] else "1:a:0", "-vn", "-sn"]
    if info["audio"]:
        cmd += ["-af", "aresample=44100:async=1:first_pts=0"]
    cmd += ["-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le"]
    return cmd + ["-f", "s16le", f"tcp://127.0.0.1:{ports[1]}"]


async def choose(path, info, size, captions, folder):
    """First plan that FFmpeg can open and run faster than real time."""
    fallback = await asyncio.to_thread(probe_encoder)
    best = None
    for plan in plans(info, captions, fallback):
        start = time.monotonic()
        proc = await asyncio.create_subprocess_exec(
            *command(path, info, size, plan, captions),
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=HIDE,
        )
        try:
            code = await asyncio.wait_for(proc.wait(), 8)
        except TimeoutError:
            continue
        finally:
            await stop_process(proc)
        spent = time.monotonic() - start
        if code == 0:
            if spent < 2.7:
                return plan
            if best is None or spent < best[0]:
                best = spent, plan
    if best:
        return best[1]
    raise ValueError("FFmpeg no pudo convertir este archivo.")


async def play(source, device, opts, ask, emit):
    """Play one file on one AirPlay screen. Returns when it ends."""
    path = Path(source.value).resolve()
    info = await asyncio.to_thread(inspect, path)
    local_ip(device.host)
    apple = AppleMirror(device)
    proc = None
    stage = "conexión con la TV"
    with tempfile.TemporaryDirectory(
        prefix="AireLink-", ignore_cleanup_errors=True
    ) as folder:
        try:
            captions = not info["photo"] and subtitles(path, folder)
            emit("Conectando", "Negociando con " + device.name + "…")
            ready = await apple.start(ask, opts, mode="file")
            if len(ready) != 4:
                raise ValueError(STALE)
            mw, mh, sound, _ = ready
            stage = "preparación del auxiliar"
            cap = opts["height"]
            size = fit(
                info["width"],
                info["height"],
                min(mw or cap * 16 // 9, cap * 16 // 9),
                min(mh or cap, cap),
            )
            fps = info["fps"]
            apple.proc.stdin.write(
                struct.pack(
                    "<5i", *size, fps.numerator, fps.denominator, opts.get("sync", 0)
                )
            )
            await apple.proc.stdin.drain()
            line = await apple.read()
            if len(line) != 3 or line[0] != "PORTS":
                raise ValueError(ERRORS.get(line[-1] if line else "", ERRORS["SOURCE"]))
            ports = int(line[1]), int(line[2])
            stage = "prueba de FFmpeg"
            emit("Preparando", "Comprobando la aceleración de vídeo…")
            plan = await choose(path, info, size, captions, folder)
            proc = await asyncio.create_subprocess_exec(
                *command(path, info, size, plan, captions, ports),
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=HIDE,
            )
            playing = False
            stage = "reproducción"
            while True:
                line = await apple.read()
                if proc.returncode:
                    raise ValueError("FFmpeg no pudo terminar de leer el archivo.")
                if len(line) == 2 and line[0] == "SENT":
                    frames = int(line[1])
                    if not frames:
                        continue
                    if not playing:
                        note = f"{size[0]} × {size[1]}   ·   {plan[1]}"
                        if info["hdr"] and not plan[2]:
                            note += "   ·   HDR sin convertir: colores apagados"
                        if not sound:
                            note += "   ·   La TV no aceptó audio"
                        emit("Transmitiendo", note)
                        playing = True
                    minutes, seconds = divmod(int(frames / fps), 60)
                    emit("stats", f"{minutes}:{seconds:02d} reproducidos")
                elif line == ["DONE"]:
                    if await asyncio.wait_for(proc.wait(), 5):
                        raise ValueError("FFmpeg no pudo terminar de leer el archivo.")
                    return
                else:
                    raise ValueError(
                        ERRORS.get(
                            line[-1] if line else "", "Se interrumpió la reproducción."
                        )
                    )
        except (OSError, TimeoutError) as exc:
            # ValueError is not retried (a film must not restart) nor logged.
            raise ValueError(
                f"Se interrumpió la reproducción del archivo "
                f"({stage}, {type(exc).__name__})."
            ) from exc
        finally:
            await stop_process(proc)
            await apple.close()
