"""Dictate a draft into the calling Richy pane. Audio stays in memory."""
import json
import os
from pathlib import Path
import re
import select
import selectors
import subprocess
import sys
import termios
import time
import tty

from vosk import KaldiRecognizer, Model, SetLogLevel

MODEL = Path.home() / ".local/share/richy-voice/vosk-model-small-en-us-0.15"
RATE = 16000


def segment(result):
    return json.loads(result).get("text", "").strip()


def listen():
    SetLogLevel(-1)
    rec = KaldiRecognizer(Model(str(MODEL)), RATE)
    args = ["parec", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1", "--latency-msec=40", "--client-name=Richy Dictation"]
    mic = subprocess.Popen(args, stdout=subprocess.PIPE)
    words = []
    original = termios.tcgetattr(sys.stdin)
    try:
        tty.setcbreak(sys.stdin.fileno())
        with selectors.DefaultSelector() as ready:
            ready.register(sys.stdin, selectors.EVENT_READ)
            ready.register(mic.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + 90
            print("Listening. Enter finishes. Esc cancels.", flush=True)
            while time.monotonic() < deadline:
                for entry, _ in ready.select(timeout=.2):
                    if entry.fileobj is sys.stdin:
                        key = os.read(sys.stdin.fileno(), 64)
                        # A function key starts with Esc, and can arrive in two reads.
                        if key == b"\x1b" and select.select([sys.stdin], [], [], .08)[0]:
                            key += os.read(sys.stdin.fileno(), 64)
                        if key in (b"\n", b"\r"):
                            return " ".join(filter(None, [*words, segment(rec.FinalResult())]))
                        if key in (b"\x1b", b"\x03", b""):
                            return ""
                    else:
                        data = os.read(mic.stdout.fileno(), 4000)
                        if not data:
                            raise OSError("The microphone stream closed. Check the Omarchy input device.")
                        if rec.AcceptWaveform(data):
                            words.append(segment(rec.Result()))
            return " ".join(filter(None, [*words, segment(rec.FinalResult())]))
    finally:
        mic.terminate()
        mic.wait(timeout=4)
        mic.stdout.close()
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, original)


def main():
    mux = ["tmux", "-L", "richy-agent"]
    pane = subprocess.check_output([*mux, "display-message", "-p", "-t", "=richy:", "#{pane_id}"], text=True).strip()
    if not re.fullmatch(r"%\d+", pane):
        raise ValueError("Open dictation with F8 in Richy Terminal.")
    print("Opening microphone...", flush=True)
    draft = listen()
    if draft:
        foreground = subprocess.check_output([*mux, "display-message", "-p", "-t", pane, "#{pane_current_command}"], text=True).strip()
        if foreground not in ("codex", "claude", "opencode"):
            raise RuntimeError("Open the Richy chat before inserting a draft.")
        buffer = f"speech-{os.getpid()}"
        subprocess.run([*mux, "load-buffer", "-b", buffer, "-"], input=draft.encode(), check=True)
        try:
            subprocess.run([*mux, "paste-buffer", "-p", "-d", "-b", buffer, "-t", pane], check=True)
        finally:
            subprocess.run([*mux, "delete-buffer", "-b", buffer], stderr=subprocess.DEVNULL)
    else:
        print("No draft inserted.", flush=True)
        time.sleep(.7)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        print(f"Dictation stopped. {error}", flush=True)
        input("Press Enter to return to Richy.")
