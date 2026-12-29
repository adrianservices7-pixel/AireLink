"""FFmpeg pipeline. Capture starts only for an explicit session."""

import asyncio
import json
import queue
import shutil
import subprocess
from pathlib import Path

from .model import PHOTOS, monitors, validate

HIDE = subprocess.CREATE_NO_WINDOW
GPU = {
    "h264_nvenc": ["-preset", "p1", "-tune", "ull", "-zerolatency", "1", "-delay", "0"],
    "h264_qsv": ["-preset", "veryfast", "-look_ahead", "0", "-async_depth", "1"],
    "h264_amf": ["-usage", "ultralowlatency", "-quality", "speed"],
    "libx264": ["-preset", "ultrafast", "-tune", "zerolatency"],
}


def probe_encoder():
    for name, args in GPU.items():
        try:
            cmd = [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=s=1280x720",
                "-frames:v",
                "2",
                "-c:v",
                name,
                *args,
                "-f",
                "null",
                "-",
            ]
            if (
                subprocess.run(
                    cmd, check=False, creationflags=HIDE, capture_output=True, timeout=6
                ).returncode
                == 0
            ):
                return name
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "libx264"


def probe(path):
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-show_streams",
        "-of",
        "json",
        str(path),
    ]
    r = subprocess.run(
        cmd, capture_output=True, check=False, creationflags=HIDE, timeout=12
    )
    if r.returncode:
        raise ValueError("FFprobe no pudo leer este archivo.")
    return {
        s["codec_type"]: s
        for s in json.loads(r.stdout)["streams"]
        if not s.get("disposition", {}).get("attached_pic")
    }


def direct(path, streams, apple, sync):
    ext = path.suffix.lower()
    v = streams.get("video", {})
    a = streams.get("audio", {}).get("codec_name")
    if ext == ".mp3" and a == "mp3":
        return "audio/mpeg"
    if not apple:
        if ext == ".flac" and a == "flac":
            return "audio/flac"
        if ext in PHOTOS and v.get("codec_name") in ("mjpeg", "png"):
            return "image/png" if ext == ".png" else "image/jpeg"
    if (
        ext == ".mp4"
        and not sync
        and not path.with_suffix(".srt").exists()
        and v.get("codec_name") == "h264"
        and v.get("pix_fmt") == "yuv420p"
        and v.get("height", 0) <= 1080
        and a in (None, "aac")
    ):
        return "video/mp4"


def capture_input(s, fps):
    args = [
        "-probesize",
        "32",
        "-thread_queue_size",
        "2",
        "-f",
        "gdigrab",
        "-framerate",
        str(fps),
    ]
    if s.kind == "Ventana":
        return args + ["-i", "hwnd=" + s.value.split("/")[0]]
    x, y, r, b = monitors()[s.value]
    return args + [
        "-offset_x",
        str(x),
        "-offset_y",
        str(y),
        "-video_size",
        f"{r - x}x{b - y}",
        "-i",
        "desktop",
    ]


class Loopback:
    def __init__(self):
        import pyaudiowpatch as pa

        self.ctx = pa.PyAudio()
        try:
            dev = self.ctx.get_default_wasapi_loopback()
            rate = int(dev["defaultSampleRate"])
            channels = dev["maxInputChannels"]
            frames = rate // 100
            self.silence = bytes(frames * channels * 2)
            self.blocks = queue.Queue(8)

            def receive(data, count, timing, flags):
                if self.blocks.full():
                    try:
                        self.blocks.get_nowait()
                    except queue.Empty:
                        pass
                self.blocks.put_nowait(data)
                return (None, pa.paContinue)

            self.stream = self.ctx.open(
                format=pa.paInt16,
                channels=channels,
                rate=rate,
                input=True,
                input_device_index=dev["index"],
                frames_per_buffer=frames,
                stream_callback=receive,
            )
            self.args = [
                "-thread_queue_size",
                "8",
                "-probesize",
                "32",
                "-analyzeduration",
                "0",
                "-f",
                "s16le",
                "-ar",
                str(rate),
                "-ac",
                str(channels),
                "-i",
                "pipe:0",
            ]
        except Exception as exc:
            self.ctx.terminate()
            raise ValueError(
                "Activa una salida de audio de Windows o desmarca Audio del sistema."
            ) from exc

    def read(self):
        # WASAPI does not deliver callbacks while the render endpoint is idle.
        try:
            return self.blocks.get(timeout=0.010)
        except queue.Empty:
            return self.silence

    def pump(self, pipe):
        try:
            while not pipe.closed:
                data = self.read()
                pipe.write(data)
        except (OSError, ValueError):
            pass
        finally:
            self.close()

    def close(self):
        self.stream.close()
        self.ctx.terminate()


class Pipeline:
    def __init__(self, portal, folder, emit):
        self.portal = portal
        self.folder = Path(folder)
        self.emit = emit
        self.proc = None
        self.tasks = []
        self.stats = {}
        self.sound = None
        self.error = ""
        self.encoder = "Directo"

    async def progress(self):
        while line := await asyncio.to_thread(self.proc.stderr.readline):
            key, _, value = line.decode(errors="replace").strip().partition("=")
            if key in ("fps", "drop_frames", "out_time", "speed"):
                self.stats[key] = value
            elif not _ and key:
                self.error = key

    async def broadcast(self):
        while data := await asyncio.to_thread(self.proc.stdout.read, 2048):
            self.portal.feed(data)

    async def close(self):
        if self.proc:
            if self.proc.poll() is None:
                self.proc.kill()
            await asyncio.to_thread(self.proc.wait)
            await asyncio.gather(*self.tasks, return_exceptions=True)
            for handle in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
                if handle:
                    handle.close()
        elif self.sound:
            self.sound.close()

    async def prepare(self, s, opts, apple, level):
        validate(s)
        path = Path(s.value)
        photo = s.file and path.suffix.lower() in PHOTOS
        if not (s.file or s.audio):
            raise ValueError("Usa la sesión de duplicación.")
        height = 720 if level else opts["height"]
        rate = "2800k" if level else "16000k" if height > 1080 else "6500k"
        sync = opts["sync"]
        inputs = []
        audio = s.audio or opts["sound"]
        filters = []
        if s.file:
            streams = await asyncio.to_thread(probe, path)
            mime = direct(path, streams, apple, sync)
            if mime and not level:
                self.portal.path = path
                self.portal.mime = mime
                return
            self.emit("Preparando", "Convirtiendo archivo en este PC…")
            audio = "audio" in streams
            if photo:
                inputs += ["-loop", "1", "-framerate", "10"]
            inputs += ["-protocol_whitelist", "file", "-i", str(path)]
            if not s.audio and not photo and path.with_suffix(".srt").is_file():
                shutil.copyfile(path.with_suffix(".srt"), self.folder / "captions.srt")
                filters.append("subtitles=captions.srt")
        else:
            if audio:
                self.sound = Loopback()
                inputs += self.sound.args
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostats",
            "-progress",
            "pipe:2",
            "-y",
            *inputs,
        ]
        if s.audio:
            self.encoder = "MP3"
            self.portal.mime = "audio/mpeg"
            cmd += [
                "-vn",
                "-ac",
                "2",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                "-f",
                "mp3",
            ]
            if not s.file:
                cmd += ["-flush_packets", "1", "pipe:1"]
            else:
                self.portal.path = self.folder / "converted.mp3"
                cmd += ["converted.mp3"]
        else:
            if audio:
                cmd += ["-ac", "2", "-ar", "48000", "-c:a", "aac", "-b:a", "160k"]
                if sync > 0:
                    cmd += ["-af", f"adelay={sync}:all=1"]
                if sync < 0:
                    cmd += ["-af", f"atrim=start={-sync / 1000},asetpts=PTS-STARTPTS"]
            else:
                cmd += ["-an"]
            self.encoder = (
                "libx264" if level >= 2 else await asyncio.to_thread(probe_encoder)
            )
            width = height * 16 // 9
            filters.append(
                f"scale=w='min(iw,{width})':h='min(ih,{height})':force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuv420p"
            )
            cmd += [
                "-vf",
                ",".join(filters),
                "-c:v",
                self.encoder,
                *GPU[self.encoder],
                "-b:v",
                rate,
                "-bf",
                "0",
            ]
            self.portal.mime = "video/mp4"
            self.portal.path = self.folder / "converted.mp4"
            if photo:
                cmd += ["-t", "10"]
            cmd += ["-movflags", "+faststart", "converted.mp4"]
        if not shutil.which("ffmpeg"):
            raise ValueError("Instala FFmpeg y reinicia AireLink.")
        launch = asyncio.create_task(
            asyncio.to_thread(
                subprocess.Popen,
                cmd,
                creationflags=HIDE,
                cwd=self.folder,
                stdin=subprocess.PIPE if self.sound else subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                stdout=subprocess.PIPE
                if s.audio and not s.file
                else subprocess.DEVNULL,
                bufsize=0,
            )
        )
        try:
            self.proc = await asyncio.shield(launch)
        except asyncio.CancelledError:
            self.proc = await launch
            if self.sound:
                self.sound.close()
                self.sound = None
            raise
        self.tasks.append(asyncio.create_task(self.progress()))
        if self.sound:
            self.tasks.append(
                asyncio.create_task(asyncio.to_thread(self.sound.pump, self.proc.stdin))
            )
        if self.proc.stdout:
            self.tasks.append(asyncio.create_task(self.broadcast()))
        start = asyncio.get_running_loop().time()
        while True:
            rc = self.proc.poll()
            if rc is not None:
                if rc == 0 and s.file:
                    return
                raise RuntimeError(
                    "Falló la conversión o captura. Revisa FFmpeg, el origen y el espacio libre."
                )
            if not s.file:
                if s.audio and self.stats:
                    return
                if asyncio.get_running_loop().time() - start > 14:
                    raise RuntimeError(
                        "La captura no entrega datos. Revisa el audio o la pantalla."
                    )
            await asyncio.sleep(0.2)
