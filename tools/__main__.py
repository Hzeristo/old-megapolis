"""Run from the repository root. See tools/README.md for inputs and examples.

  python tools ref 0x01767020   Locate an ELF VA in the saved disassembly
  python tools re stats         Query the local SQLite index (re --help)
  python tools ui presets       Show ADB gestures and HUD presets (ui --help)
  python tools test -v          Run the local service test suite
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1] / "rebuild" / "local_service"


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    command, *args = argv
    if command == "test":
        return subprocess.call(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", *args],
            cwd=SERVICE,
            env={**os.environ, "PYTHONPATH": str(SERVICE / "src")},
        )
    if command == "ref":
        # Never fall through to the generator's default (rewrite) action.
        parser = argparse.ArgumentParser(prog="python tools ref")
        parser.add_argument("address", metavar="ELF_VA", help="Hexadecimal ELF virtual address")
        address = parser.parse_args(args).address
        script = "build_native_reference.py"
        args = ["--find", address]
    elif command in ("re", "ui"):
        script = {"re": "re_query.py", "ui": "emu_ui.py"}[command]
    else:
        print(f"Unknown command: {command}\n{__doc__}", file=sys.stderr)
        return 2
    return subprocess.call([sys.executable, SERVICE / "tools" / script, *args])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
