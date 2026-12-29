import ctypes
import os
import sys
import uuid
from ctypes import wintypes

import pywintypes
import win32api
import win32con
import win32event
import win32process
from PySide6.QtCore import QAbstractNativeEventFilter, Qt
from win32com.shell import shell, shellcon

from .model import ASSETS


class VirtualScreen:
    def __init__(self):
        self.event = None

    @staticmethod
    def find(before, current):
        candidates = set(current) - set(before)
        if not candidates:
            return None
        found = []
        for index in range(64):
            try:
                adapter = win32api.EnumDisplayDevices(None, index)
            except pywintypes.error:
                break
            if adapter is None:
                break
            if (
                adapter.DeviceName in candidates
                and adapter.DeviceID.lower() == "mttvdd"
            ):
                found.append(adapter.DeviceName)
        return found[0] if len(found) == 1 else None

    @classmethod
    def configure(cls, name, height):
        if cls.find(set(), {name}) != name:
            return False
        width = height * 16 // 9
        for i in range(2048):
            try:
                mode = win32api.EnumDisplaySettings(name, i)
            except pywintypes.error:
                break
            if (
                mode.PelsWidth,
                mode.PelsHeight,
                mode.DisplayFrequency,
                mode.BitsPerPel,
            ) == (width, height, 60, 32):
                mode.Fields = (
                    win32con.DM_PELSWIDTH
                    | win32con.DM_PELSHEIGHT
                    | win32con.DM_DISPLAYFREQUENCY
                    | win32con.DM_BITSPERPEL
                )
                # A temporary mode on the new virtual adapter only.
                return (
                    win32api.ChangeDisplaySettingsEx(name, mode, 0)
                    == win32con.DISP_CHANGE_SUCCESSFUL
                )
        return False

    def exit_code(self):
        if not self.event:
            return None
        code = win32process.GetExitCodeProcess(self.process)
        return None if code == 259 else code & 0xFFFFFFFF

    @staticmethod
    def failure(code):
        reason = {
            3: "Paquete de controlador no válido.",
            4: "Windows no pudo instalar el controlador.",
            6: "Windows no respondió al crear la pantalla.",
            0x80070005: "Windows denegó el acceso.",
            0x8007007E: "No se pudo cargar el módulo de pantalla.",
        }.get(code, "Windows no pudo activar la pantalla adicional.")
        return f"{reason} Código 0x{code:08X}."

    def start(self):
        if self.event:
            return
        uid = uuid.uuid4().hex
        exe = (
            ASSETS.parent
            / ("display" if getattr(sys, "frozen", False) else "build/display")
            / "AireLink.Display.exe"
        )
        self.event = win32event.CreateEvent(None, True, False, "Local\\AireLink-" + uid)
        try:
            result = shell.ShellExecuteEx(
                fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,
                lpVerb="runas",
                lpFile=str(exe),
                lpParameters=f"{os.getpid()} {uid}",
                nShow=win32con.SW_HIDE,
            )
            self.process = result["hProcess"]
        except Exception:
            self.close()
            raise

    def close(self):
        if self.event:
            win32event.SetEvent(self.event)
            self.event = None


class Shortcuts(QAbstractNativeEventFilter):
    def __init__(self, actions):
        super().__init__()
        self.actions = actions
        self.keys = []

    def clear(self):
        for i in self.keys:
            ctypes.windll.user32.UnregisterHotKey(None, i)
        self.keys.clear()

    def configure(self, sequences):
        self.clear()
        for i, seq in enumerate(sequences, 2020):
            if seq.count() != 1:
                return False
            combo = seq[0]
            key = int(combo.key())
            mods = combo.keyboardModifiers()
            mask = sum(
                n
                for mod, n in (
                    (Qt.AltModifier, 1),
                    (Qt.ControlModifier, 2),
                    (Qt.ShiftModifier, 4),
                    (Qt.MetaModifier, 8),
                )
                if mods & mod
            )
            if Qt.Key_F1 <= key <= Qt.Key_F24:
                key = key - int(Qt.Key_F1) + 112
            elif not (48 <= key <= 57 or 65 <= key <= 90) or not mask:
                return False
            if not ctypes.windll.user32.RegisterHotKey(None, i, mask | 16384, key):
                return False
            self.keys.append(i)
        return True

    def nativeEventFilter(self, typ, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == win32con.WM_HOTKEY and msg.wParam in self.keys:
            self.actions[msg.wParam - 2020]()
            return True, 0
        return False, 0
