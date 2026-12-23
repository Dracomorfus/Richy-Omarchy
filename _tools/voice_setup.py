"""Provision local speech recognition separately from the desktop session."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

import package_setup

MODEL = "vosk-model-small-en-us-0.15"
URL = f"https://alphacephei.com/vosk/models/{MODEL}.zip"
CHECKSUM = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
ENGINE = "vosk==0.3.45"


def ready():
    base = Path.home() / ".local/share/richy-voice"
    return bool(shutil.which("parec") and (base / "venv/bin/python").is_file()
                and (base / MODEL / "am/final.mdl").is_file())


def extract(archive, stage):
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != CHECKSUM:
            raise ValueError("Vosk download checksum mismatch. No model was installed.")
    with zipfile.ZipFile(archive) as z:
        if not all(name.startswith(MODEL + "/") and ".." not in Path(name).parts
                   for name in z.namelist()):
            raise ValueError("Unexpected Vosk model archive.")
        z.extractall(stage)


def check(python, model):
    # Construct a recognizer and feed silence, without opening a microphone.
    probe = """import sys, vosk
vosk.SetLogLevel(-1)
recognizer = vosk.KaldiRecognizer(vosk.Model(sys.argv[1]), 16000)
recognizer.AcceptWaveform(bytes(3200))
"""
    subprocess.run([python, "-I", "-c", probe, model], check=True, timeout=60)


def install():
    base = Path.home() / ".local/share/richy-voice"
    env, model = base / "venv", base / MODEL
    if base.is_symlink() or any(p.is_symlink() or (p.exists() and not p.is_dir()) for p in (env, model)):
        raise ValueError("Keeping existing voice paths. Review ~/.local/share/richy-voice.")
    required = {"parec": "libpulse"}
    if not env.exists():
        required["uv"] = "uv"
    if not model.exists():
        required["curl"] = "curl"
    missing = [pkg for cmd, pkg in required.items() if not shutil.which(cmd)]
    if missing and not package_setup.install_missing(
            missing, purpose="voice input", review=True):
        raise ValueError("Install the voice prerequisites manually, then retry setup.")
    if not all(shutil.which(cmd) for cmd in required):
        raise ValueError("Missing voice prerequisites. Check parec, curl and uv.")
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=base) as folder:
        stage = Path(folder)
        candidate_env, candidate_model = env, model
        if not env.exists():
            candidate_env = stage / "venv"
            subprocess.run(["uv", "venv", "--no-project", "--relocatable",
                            "--python", sys.executable, candidate_env], check=True)
            subprocess.run(["uv", "pip", "install", "--python", candidate_env / "bin/python",
                            ENGINE], check=True)
        if not model.exists():
            archive = stage / "model.zip"
            subprocess.run(["curl", "-qfsSL", "--proto", "=https", "--max-time", "360",
                            "--retry", "2", "-o", archive, URL], check=True)
            extract(archive, stage)
            candidate_model = stage / MODEL
        try:
            check(candidate_env / "bin/python", candidate_model)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("Voice check failed. Existing voice files were preserved.") from exc
        for candidate, target in ((candidate_env, env), (candidate_model, model)):
            if candidate != target:
                if os.path.lexists(target):
                    raise ValueError(f"Keeping new voice path {target}. Retry setup.")
                candidate.rename(target)
    print("Local voice recognition verified. F8 starts dictation inside Richy Terminal.")
