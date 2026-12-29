import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from airelink.mirror import AppleMirror
from airelink.platform_win import VirtualScreen


class Session(unittest.IsolatedAsyncioTestCase):
    async def test_setup_timeout_after_successful_pairing(self):
        dev = SimpleNamespace(
            host="127.0.0.1",
            key="local",
            info=SimpleNamespace(get_service=lambda _: SimpleNamespace(port=7000)),
        )
        session = AppleMirror(dev)
        ask = AsyncMock()
        proc = SimpleNamespace(
            stdout=SimpleNamespace(
                readline=AsyncMock(return_value=b"ERROR STREAM TIMEOUT\n")
            )
        )
        with (
            patch("airelink.mirror.asyncio.create_subprocess_exec", return_value=proc),
            self.assertRaisesRegex(RuntimeError, "sincronizaci"),
        ):
            await session.start(ask, {"private": True, "sound": True})
        ask.assert_not_awaited()

    async def test_worker_uses_existing_application(self):
        dev = SimpleNamespace(
            host="127.0.0.1",
            key="local",
            info=SimpleNamespace(get_service=lambda _: SimpleNamespace(port=7000)),
        )
        proc = SimpleNamespace(
            stdout=SimpleNamespace(
                readline=AsyncMock(return_value=b"READY 1920 1080 1\n")
            )
        )
        with patch(
            "airelink.mirror.asyncio.create_subprocess_exec", return_value=proc
        ) as spawn:
            result = await AppleMirror(dev).start(
                AsyncMock(), {"private": False, "sound": True}
            )
        self.assertEqual(result, (1920, 1080, 1))
        self.assertIn("--airplay-worker", spawn.call_args.args)

    def test_monitor_windows_error(self):
        self.assertIn("80070005", VirtualScreen.failure(0x80070005))

    def test_only_new_virtual_target(self):
        with patch(
            "airelink.platform_win.win32api.EnumDisplayDevices",
            side_effect=lambda _, i: (
                [
                    SimpleNamespace(DeviceName="existing", DeviceID="MttVDD"),
                    SimpleNamespace(DeviceName="other", DeviceID="PCI"),
                    SimpleNamespace(DeviceName="new", DeviceID="MttVDD"),
                ][i]
                if i <= 2
                else None
            ),
        ):
            self.assertEqual(
                VirtualScreen.find({"existing"}, {"new", "other", "existing"}), "new"
            )
            self.assertIsNone(VirtualScreen.find({"existing"}, {"existing", "other"}))
