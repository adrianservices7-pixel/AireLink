"""Exercise the extension flow without starting a driver or sending media."""

import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from airelink.engine import Engine
from airelink.model import Device
from airelink.platform_win import Shortcuts
from airelink.ui import Window


class Projection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        for item in (
            patch.object(Window, "refresh"),
            patch.object(Window, "tray_menu"),
            patch.object(Engine, "launch", side_effect=lambda coro: coro.close()),
            patch.object(Shortcuts, "configure", return_value=True),
            patch("airelink.ui.save_data"),
            patch("airelink.ui.read_data", return_value={}),
            patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.window = Window()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.tray = Mock()
        self.window.virtual = Mock()
        self.window.virtual.exit_code.return_value = None
        self.window.virtual.find.return_value = "virtual"
        self.window.found(
            ([Device("a", "TV de prueba", "127.0.0.1", "AirPlay", None)], [])
        )

    def tearDown(self):
        self.window.engine.loop.call_soon_threadsafe(self.window.engine.loop.stop)
        self.window.engine.thread.join(timeout=2)
        self.window.engine.loop.close()
        self.window.busy = False
        self.window.close()
        self.window.deleteLater()

    def test_select_tv_before_extension(self):
        self.window.virtual_action()
        self.window.virtual.start.assert_not_called()
        self.assertIn("televisor", self.window.message.text())

    def test_extension_then_stop(self):
        w = self.window
        first = w.source
        w.targets[0].click()
        with (
            patch(
                "airelink.ui.monitors", return_value={"virtual": (1920, 0, 3840, 1080)}
            ),
            patch.object(w, "begin") as begin,
        ):
            w.virtual_action()
            self.assertTrue(w.pending_display)
            w.project_monitor(w.display_attempt, "virtual")
            begin.assert_called_once_with([w.targets[0].device])
            self.assertEqual(w.source.value, "virtual")
            self.assertTrue(w.source.extra)
            w.receive("end", "stop")
            w.virtual.close.assert_called_once()
            self.assertIs(w.source, first)
            self.assertFalse(w.busy)

    def test_panic_while_windows_starts(self):
        w = self.window
        w.targets[0].click()
        with patch.object(w, "begin") as begin:
            w.virtual_action()
            w.stop()
            w.project_monitor(w.display_attempt, "virtual")
            begin.assert_not_called()
            self.assertFalse(w.busy)
