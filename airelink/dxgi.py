"""Resolve Windows display names to DXGI adapter/output numbers for ddagrab."""

from ctypes import (
    POINTER,
    WINFUNCTYPE,
    Structure,
    byref,
    c_long,
    c_uint,
    c_void_p,
    c_wchar,
    windll,
)
from ctypes.wintypes import RECT
from uuid import UUID


class Output(Structure):
    _fields_ = [
        ("name", c_wchar * 32),
        ("rect", RECT),
        ("attached", c_long),
        ("rotation", c_uint),
        ("monitor", c_void_p),
    ]


def method(ptr, index, *signature):
    table = POINTER(c_void_p).from_address(ptr.value)
    return WINFUNCTYPE(c_long, c_void_p, *signature)(table[index])


def release(ptr):
    method(ptr, 2)(ptr)


# DXGI_ADAPTER_DESC starts with WCHAR Description[128], then VendorId.
def vendor_id(adapter):
    data = (c_uint * 128)()
    if method(adapter, 8, c_void_p)(adapter, data) < 0:
        return 0
    return data[64]


def resolve(name):
    factory = c_void_p()
    iid = UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le
    if windll.dxgi.CreateDXGIFactory1(iid, byref(factory)) < 0:
        return None
    try:
        for i in range(32):
            adapter = c_void_p()
            if (
                method(factory, 12, c_uint, POINTER(c_void_p))(
                    factory, i, byref(adapter)
                )
                < 0
            ):
                break
            try:
                for j in range(32):
                    output = c_void_p()
                    if (
                        method(adapter, 7, c_uint, POINTER(c_void_p))(
                            adapter, j, byref(output)
                        )
                        < 0
                    ):
                        break
                    try:
                        desc = Output()
                        hr = method(output, 7, POINTER(Output))(output, byref(desc))
                        if (
                            hr >= 0
                            and desc.attached
                            and desc.name == name
                            and desc.rotation == 1
                        ):
                            return i, j, vendor_id(adapter)
                    finally:
                        release(output)
            finally:
                release(adapter)
    finally:
        release(factory)
    return None


def dxgi_args(location, fps, filters=""):
    adapter, output, _ = location
    graph = f"ddagrab=output_idx={output}:framerate={fps}"
    if filters:
        graph += "," + filters
    return [
        "-init_hw_device",
        f"d3d11va=screen:{adapter}",
        "-filter_hw_device",
        "screen",
        "-filter_complex",
        graph,
    ]
