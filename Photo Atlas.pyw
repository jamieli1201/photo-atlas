"""Double-click source launcher. Installation stays inside a per-user venv."""

import hashlib
import os
import subprocess
import sys
import threading
import tkinter as tk
import venv
from pathlib import Path
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
BASE = Path(os.getenv("LOCALAPPDATA") or Path.home() / "Library/Application Support") / "Photo Atlas"
ENV = BASE / ("Runtime-" + hashlib.sha256((str(ROOT) + sys.version[:5]).encode()).hexdigest()[:12])
PYTHON = ENV / ("Scripts/pythonw.exe" if WINDOWS else "bin/python")
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def start():
    command = [str(PYTHON), "-m", "photo_atlas", "app"]
    if WINDOWS:
        subprocess.Popen(command, cwd=ROOT, creationflags=FLAGS)
    else:
        os.chdir(ROOT)
        os.execv(command[0], command)


def main():
    stamp = ENV / "desktop-ready"
    version = hashlib.sha256((ROOT / "pyproject.toml").read_bytes()).hexdigest()
    if PYTHON.exists() and stamp.is_file() and stamp.read_text() == version:
        start()
        return
    win = tk.Tk()
    win.title("Photo Atlas")
    win.resizable(False, False)
    if WINDOWS:
        win.iconbitmap(str(ROOT / "src/photo_atlas/static/atlas.ico"))
    box = ttk.Frame(win, padding=25)
    box.pack()
    ttk.Label(box, text="Setting up Photo Atlas", font=("", 18, "bold")).pack(anchor="w")
    ttk.Label(box, text="The first launch needs internet. AI is optional and stays off.").pack(pady=12)
    bar = ttk.Progressbar(box, mode="indeterminate", length=350)
    bar.pack(fill="x")
    bar.start(16)
    errors = []
    log = ENV / "setup.log"

    def install():
        try:
            if sys.version_info < (3, 11):
                raise RuntimeError("Install Python 3.12 from python.org, then open Photo Atlas again.")
            venv.EnvBuilder(with_pip=True).create(ENV)
            with log.open("wb") as out:
                subprocess.run(
                    [str(PYTHON), "-m", "pip", "install", "-e", ".[desktop]"],
                    check=True,
                    cwd=ROOT,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    creationflags=FLAGS,
                )
            stamp.write_text(version)
        except Exception as exc:
            errors.append(str(exc))

    worker = threading.Thread(target=install)
    worker.start()

    def poll():
        if worker.is_alive():
            win.after(250, poll)
        else:
            win.destroy()
            if errors:
                messagebox.showerror(
                    "Setup failed", errors[0] + "\nCheck internet access and Python 3.12.\n" + str(log)
                )
            else:
                start()

    win.protocol("WM_DELETE_WINDOW", lambda: None)
    win.after(250, poll)
    win.mainloop()


if __name__ == "__main__":
    main()
