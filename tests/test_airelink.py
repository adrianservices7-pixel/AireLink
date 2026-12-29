import asyncio
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession

from airelink.cast import CastMirror, Track, offer
from airelink.media import Pipeline, probe
from airelink.mirror import fit, mirror
from airelink.model import Device, Source, read_data, save_data, validate
from airelink.server import Portal


class Core(unittest.TestCase):
    def test_profile(self):
        self.assertEqual(Source("Ventana", "YouTube").profile("Automático"), "Cine")
        self.assertEqual(Source("Pantalla", "Monitor").profile("Juego"), "Juego")
        self.assertEqual(fit(3840, 2160, 1920, 1080), (1920, 1080))

    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            validate(Source("Ventana", "Cerrada", "0/1"))
        with self.assertRaises(ValueError):
            validate(Source("Archivo", "A", "A.exe"))

    def test_private(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch("airelink.model.DATA", Path(root)),
        ):
            save_data("test", ["identificador privado"])
            self.assertNotIn(b"identificador privado", Path(root, "test").read_bytes())
            self.assertEqual(read_data("test"), ["identificador privado"])

    def test_packets(self):
        req = offer(1280, 720, 60, 5000000, 120, True)
        params = req["offer"]["supportedStreams"][1]
        packets = []
        t = Track(params, 123, packets.append)
        t.push(b"Q" * 2500, True, 0.25)
        self.assertEqual(len(packets), 4)
        self.assertEqual(packets[1][1], 101)
        self.assertEqual(packets[-1][1], 229)
        self.assertEqual(packets[-1][12:19], b"\xc0\0\0\2\0\2\0")
        dat = struct.pack(
            "!BBHII4sBBHBHB", 143, 206, 5, 123, t.ssrc, b"CAST", 255, 1, 100, 0, 1, 0
        )
        c = CastMirror(None)
        c.video = t
        c.datagram_received(dat, None)
        self.assertTrue(t.confirmed)
        self.assertEqual(packets[-1], packets[2])


class Integration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.portal = Portal("127.0.0.1", ["127.0.0.1"])
        await self.portal.start()

    async def asyncTearDown(self):
        await self.portal.close()
        self.tmp.cleanup()

    async def test_range_and_denial(self):
        p = self.portal
        p.path = self.folder / "private.mp4"
        p.path.write_bytes(b"0123456789")
        p.mime = "video/mp4"
        async with ClientSession() as client:
            async with client.get(p.url, headers={"Range": "bytes=2-5"}) as r:
                self.assertEqual(r.status, 206)
                self.assertEqual(await r.read(), b"2345")
            for url in (p.base + "/private.mp4", p.base + p.remote, p.url + ".gz"):
                async with client.get(url) as r:
                    self.assertEqual(r.status, 404)
            p.hosts.clear()
            async with client.get(p.url) as r:
                self.assertEqual(r.status, 404)

    async def test_qr(self):
        p = self.portal
        p.control = lambda cmd: None
        async with ClientSession() as client:
            async with client.post(p.base + p.remote + "/stop") as r:
                self.assertEqual(r.status, 404)
            async with client.post(
                p.base + p.remote + "/stop", headers={"X-AireLink": "1"}
            ) as r:
                self.assertEqual(r.status, 200)

    async def test_conversion(self):
        path = self.folder / "short.mkv"
        await asyncio.to_thread(
            subprocess.run,
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x240:rate=24",
                "-t",
                "1",
                str(path),
            ],
            check=True,
        )
        path.with_suffix(".srt").write_text(
            "1\n00:00:00,100 --> 00:00:00,900\nAireLink\n"
        )
        pipe = Pipeline(self.portal, self.folder, lambda *a: None)
        try:
            await pipe.prepare(
                Source("Archivo", "short", str(path)),
                {"sync": 0, "height": 720, "sound": False},
                True,
                2,
            )
            self.assertEqual(probe(self.portal.path)["video"]["codec_name"], "h264")
        finally:
            await pipe.close()

    async def test_live_encoder(self):
        # Synthetic image only. No screen or network is accessed.
        sent = []

        class Fake:
            def __init__(self, d):
                self.video = self
                self.confirmed = True
                self.audio = False
                self.retries = 0
                self.last_ack = 0

            def push(self, data, key, stamp):
                self.last_ack = asyncio.get_running_loop().time()
                sent.append((len(data), key))

            async def start(self, request):
                return {}

            async def close(self):
                pass

        def report(kind, msg):
            if kind == "stats":
                raise StopTest()

        class StopTest(Exception):
            pass

        source = Source("Pantalla", "Pantalla 1", "virtual")
        d = Device("test", "Test", "127.0.0.1", "Google Cast", None)
        opt = {"profile": "Juego", "height": 1080, "sound": False, "sync": 0}
        with (
            patch("airelink.mirror.CastMirror", Fake),
            patch("airelink.mirror.validate"),
            patch(
                "airelink.mirror.monitors", return_value={"virtual": (0, 0, 1920, 1080)}
            ),
            patch(
                "airelink.mirror.capture_input",
                return_value=[
                    "-re",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=1920x1080:rate=60",
                ],
            ),
            self.assertRaises(StopTest),
        ):
            await asyncio.wait_for(mirror(source, [d], opt, 0, None, report), 10)
        self.assertGreater(len(sent), 8)
        self.assertTrue(sent[0][1])
        print("Cuadros sintéticos en el primer intervalo de 1 s", len(sent))
