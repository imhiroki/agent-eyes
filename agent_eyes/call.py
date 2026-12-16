"""Local Whisper input and cooperative cancellation at adapter boundaries."""
import os
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

from .strings import LANG


def recognize(pcm):
    model = os.environ.get("AGENT_EYES_MODEL", "~/.local/share/agent-eyes/model.bin")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "speech.wav"
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", ""))
            audio.writeframes(pcm)
        subprocess.run(["whisper-cli", "-m", os.path.expanduser(model), "-f", str(path),
                        "-l", LANG, "-nt", "-otxt", "-np"], check=True,
                       capture_output=True, timeout=30)
        return Path(str(path) + ".txt").read_text().strip()


class Cancelled(Exception):
    pass


class Lane:
    def __init__(self):
        self.cancel = threading.Event()
        self.paused = threading.Event()
        self.revision = 0
        self.busy = threading.Lock()

    def wait(self, seconds=0):
        if self.cancel.wait(seconds):
            raise Cancelled()
        while self.paused.is_set():
            if self.cancel.wait(.05):
                raise Cancelled()
