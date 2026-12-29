import asyncio
import tempfile
import time
import unittest

from aiohttp import ClientSession

from airelink.media import Pipeline
from airelink.mirror import opus_audio
from airelink.model import Source
from airelink.server import Portal


class Audio(unittest.IsolatedAsyncioTestCase):
    async def test_wasapi_mp3(self):
        with tempfile.TemporaryDirectory() as t:
            portal = Portal("127.0.0.1", ["127.0.0.1"])
            await portal.start()
            pipe = Pipeline(portal, t, lambda *args: None)
            try:
                await asyncio.wait_for(
                    pipe.prepare(
                        Source("Audio", "audio"),
                        {"height": 1080, "sync": 0, "sound": True},
                        False,
                        0,
                    ),
                    5,
                )
                async with ClientSession() as c, c.get(portal.url) as response:
                    self.assertEqual(
                        len(
                            await asyncio.wait_for(
                                response.content.readexactly(2048), 3
                            )
                        ),
                        2048,
                    )
            finally:
                await portal.close()
                await asyncio.wait_for(pipe.close(), 3)

    async def test_wasapi_opus(self):
        class Track:
            def push(self, packet, key, stamp):
                self.seen.set()

        track = Track()
        track.seen = asyncio.Event()
        task = asyncio.create_task(opus_audio(track, 0, time.monotonic()))
        try:
            await asyncio.wait_for(track.seen.wait(), 5)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
