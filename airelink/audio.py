"""Silence the PC speakers while their sound plays on the receiver."""

import atexit
from ctypes import POINTER, byref, c_int, c_uint, c_void_p, windll
from uuid import UUID

from .dxgi import method, release


def guid(text):
    return UUID(text).bytes_le


def default_volume():
    """IAudioEndpointVolume of the default Windows playback device."""
    windll.ole32.CoInitialize(None)
    enumerator, device, volume = c_void_p(), c_void_p(), c_void_p()
    if windll.ole32.CoCreateInstance(
        guid("bcde0395-e52f-467c-8e3d-c4579291692e"),
        None,
        23,
        guid("a95664d2-9614-4f35-a746-de8db63617e6"),
        byref(enumerator),
    ):
        raise OSError("No se pudo acceder al audio de Windows.")
    try:
        get = method(enumerator, 4, c_int, c_int, POINTER(c_void_p))
        if get(enumerator, 0, 0, byref(device)):
            raise OSError("No hay una salida de audio activa.")
        try:
            activate = method(
                device, 3, c_void_p, c_uint, c_void_p, POINTER(c_void_p)
            )
            iid = guid("5cdf2c82-841e-4546-9722-0cf74078229a")
            if activate(device, iid, 23, None, byref(volume)):
                raise OSError("No se pudo controlar el volumen.")
        finally:
            release(device)
    finally:
        release(enumerator)
    return volume


class MuteLocal:
    """Mute on creation; restore() puts back what the person had."""

    def __init__(self):
        self.volume = default_volume()
        was = c_int()
        method(self.volume, 15, POINTER(c_int))(self.volume, byref(was))
        self.was = was.value
        self.set(1)
        atexit.register(self.restore)

    def set(self, muted):
        method(self.volume, 14, c_int, c_void_p)(self.volume, muted, None)

    def restore(self):
        if self.volume:
            self.set(self.was)
            release(self.volume)
            self.volume = None
