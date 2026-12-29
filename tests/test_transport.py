"""Real Windows HWND + FFmpeg + loopback UDP. No TV or user content involved."""

import asyncio
import os
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import win32con
import win32gui

from airelink.mirror import mirror
from airelink.model import Device, Source


class Sink(asyncio.DatagramProtocol):
    def connection_made(self, transport):
        self.transport = transport
        self.frames = 0

    def datagram_received(self, data, addr):
        if len(data) < 19 or data[1] != 229:
            return
        ssrc = int.from_bytes(data[8:12], "big")
        self.frames += 1
        ack = struct.pack(
            "!BBHII4sBBH", 143, 206, 4, 123, ssrc, b"CAST", data[13], 0, 100
        )
        self.transport.sendto(ack, addr)


class MockControlPlane:
    status = SimpleNamespace(app_id="0F5096E8", session_id="test")

    def __init__(self, port):
        self.port = port
        self.stopped = False

    def register_handler(self, control):
        def respond(request, **kwargs):
            control.receive_message(
                None,
                {
                    "type": "ANSWER",
                    "result": "ok",
                    "seqNum": request["seqNum"],
                    "answer": {
                        "udpPort": self.port,
                        "sendIndexes": [0],
                        "ssrcs": [123],
                    },
                },
            )

        control.send_message = respond

    def wait(self, timeout):
        pass

    def quit_app(self, timeout):
        self.stopped = True

    def disconnect(self, timeout):
        pass


class Transport(unittest.IsolatedAsyncioTestCase):
    async def test_window_to_loopback(self):
        loop = asyncio.get_running_loop()
        loop.set_debug(False)
        transport, sink = await loop.create_datagram_endpoint(
            Sink, local_addr=("127.0.0.1", 0)
        )
        control = MockControlPlane(transport.get_extra_info("sockname")[1])
        window = win32gui.CreateWindow(
            "STATIC", "AireLink", win32con.WS_POPUP, 0, 0, 1920, 1080, 0, 0, 0, None
        )
        source = Source("Ventana", "AireLink", f"{window}/{os.getpid()}")
        d = Device("local", "Simulado", "127.0.0.1", "Google Cast", None)
        opt = {"profile": "Juego", "height": 1080, "sound": False, "sync": 0}
        updates = []
        done = asyncio.Event()

        def record(kind, msg):
            updates.append(kind)
            if kind == "stats":
                print("HWND 1080p -> UDP", msg)
                if updates.count(kind) == 3:
                    done.set()

        try:
            with (
                patch("airelink.mirror.validate"),
                patch(
                    "airelink.cast.pychromecast.get_chromecast_from_cast_info",
                    return_value=control,
                ),
            ):
                task = asyncio.create_task(mirror(source, [d], opt, 0, None, record))
                try:
                    await asyncio.wait(
                        [task, asyncio.create_task(done.wait())],
                        timeout=10,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if task.done():
                        await task
                    self.assertIn("Transmitiendo", updates)
                    self.assertTrue(done.is_set())
                    self.assertGreater(sink.frames, 30)
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                self.assertTrue(control.stopped)
        finally:
            win32gui.DestroyWindow(window)
            transport.close()
