"""Host the AirPlay library inside a dedicated instance of AireLink."""

import json
import sys
from pathlib import Path

from clr_loader import get_coreclr


def run(args):
    if len(args) != 5:
        return 2
    root = Path(__file__).resolve().parent.parent
    folder = root / ("mirror" if getattr(sys, "frozen", False) else "build/mirror")
    runtime = get_coreclr(runtime_config=folder / "AireLink.Mirror.runtimeconfig.json")
    assembly = runtime.get_assembly(folder / "AireLink.Mirror.dll")
    return assembly.get_function("MirrorWorker.Entry")(json.dumps(args).encode())
