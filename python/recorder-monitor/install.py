"""Set up the example in a private virtual environment beside this script."""

import os
from pathlib import Path
import subprocess
import sys
import venv


def install():
    if sys.version_info < (3, 11):
        raise SystemExit("Use Python 3.11 or later.")

    folder = Path(__file__).resolve().parent
    environment = folder / ".venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        venv.create(environment, with_pip=True)
    if not (environment / "pyvenv.cfg").is_file():
        raise SystemExit("Expected a virtual environment in .venv")

    pip = [str(python), "-m", "pip", "--require-virtualenv"]
    subprocess.run([*pip, "install", "-r", str(folder / "requirements.txt")], check=True)
    subprocess.run([*pip, "check"], check=True)
    print(f'Ready. Run "{python}" "{folder / "main.py"}" --demo')


if __name__ == "__main__":
    install()
