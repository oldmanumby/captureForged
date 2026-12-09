#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
captureForged

A simple, reliable Python script to grab the audio from YouTube playlists or
single videos with yt-dlp, transcribe it on-device with Whisper (MLX), and save
clean, paragraph-grouped Markdown files. Downloads go direct first and fall back
to Webshare rotating residential proxies only when YouTube blocks the request.

Website: https://code.oldmanumby.com
"""

author = "B.A. Umberger (Old Man Umby)"
copyright = "Copyright 2026, B.A. Umberger"
credits = ["B.A. Umberger"]
license = "GPL-3.0"
version = "1.0.0"
maintainer = "B.A. Umberger"
status = "Production"

import os
import re
import sys
import json
import time
import shutil
import argparse
import subprocess
from pathlib import Path

os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")  # quiet tokenizer warnings from mlx-audio

BASE_DIR = Path(__file__).resolve().parent


def ensure_venv():
    """Re-launch with the project .venv interpreter (CMUX often runs bare `python3`)."""
    venv_py = BASE_DIR / ".venv" / "bin" / "python"
    if venv_py.exists():
        try:
            if Path(sys.prefix).resolve() != (BASE_DIR / ".venv").resolve():
                os.execv(str(venv_py), [str(venv_py), *sys.argv])
        except OSError:
            pass


try:
    import yt_dlp
except ImportError:  # --check reports this instead of crashing
    yt_dlp = None

# ========================= CONFIG =========================
RUN_ON_THRESHOLD = 1200   # characters — raise/lower if needed
SOFT_WRAP = 400           # characters — break at the next sentence end after this
HARD_WRAP = 600           # characters — break at the next word after this
PAUSE_BREAK = 1.0         # seconds — pause after a sentence end that starts a new paragraph
CONFIG_FILE = BASE_DIR / "captureForged.conf"
STATE_FILE = BASE_DIR / ".captureForged-state.json"
AUDIO_FOLDER = BASE_DIR / ".audio"
OUTPUT_FOLDER = BASE_DIR / "transcripts"
MIN_YT_DLP = (2026, 8, 19)
SENTENCE_ENDS = ('.', '!', '?', '"', '”', '…', '。', '！', '？')
AUDIO_FORMATS = ("m4a", "mp3", "wav", "opus")
DEFAULT_CONFIG = {
    "webshare_username": "",
    "webshare_password": "",
    "use_proxy_for_batch": True,
    "delay_seconds": 30,
    "default_model": "openai/whisper-large-v3-turbo",
    "language": "",
    "keep_audio": False,
    "audio_format": "m4a",
    "max_retries": 2,
    "skip_silence": True,
    "silence_noise_db": -45,
    "silence_min_seconds": 2.0,
}
# =========================================================


# --------------------------- config ---------------------------

def load_config(path=None):
    """Loads configuration settings from the local conf file, filled in with defaults."""
    path = Path(path) if path else CONFIG_FILE
    config = dict(DEFAULT_CONFIG)
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                config.update(data)
        except json.JSONDecodeError:
            pass
    return config


def save_config(config, path=None):
    """Saves configuration settings to the local conf file."""
    path = Path(path) if path else CONFIG_FILE
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=4)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def has_proxy_credentials(config) -> bool:
    return bool(str(config.get("webshare_username", "")).strip() and
                str(config.get("webshare_password", "")).strip())


def build_proxy_url(config) -> str:
    """Webshare rotating residential endpoint, US exit IPs (same as transcriptForged)."""
    user = str(config["webshare_username"]).strip()
    password = str(config["webshare_password"]).strip()
    return f"http://{user}-US-rotate:{password}@p.webshare.io:80/"


def scrub(text, config) -> str:
    """Removes proxy credentials from any message before it is printed or saved."""
    text = str(text)
    for key in ("webshare_username", "webshare_password"):
        secret = str(config.get(key, "")).strip()
        if secret:
            text = text.replace(secret, "***")
    return text


# --------------------------- CLI ---------------------------

def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="YouTube audio grabber with on-device transcription and Run-on Report")
    parser.add_argument('url', nargs='?', help="Playlist or video URL (skips the URL prompt and the 'another?' loop)")
    parser.add_argument('--single', action='store_true', help="Run in single-video mode")
    parser.add_argument('--no-proxy', action='store_true', help="Never use the Webshare proxy")
    parser.add_argument('--keep-audio', action='store_true', help="Keep the downloaded audio in .audio/")
    parser.add_argument('--audio-format', choices=AUDIO_FORMATS, help="Format for kept audio (default: m4a)")
    parser.add_argument('--language', help="Spoken language code, e.g. en, es, de (default: auto-detect)")
    parser.add_argument('--model', help="Whisper model repo id (default: openai/whisper-large-v3-turbo)")
    parser.add_argument('--delay', type=int, help="Seconds to pause between videos (skips the delay menu)")
    parser.add_argument('--no-vad', action='store_true', help="Do not skip long silences")
    parser.add_argument('--allow-download', action='store_true', help="Allow downloading a model that is not cached")
    parser.add_argument('--check', action='store_true', help="Verify setup and exit")
    args = parser.parse_args(argv)
    if args.language:
        args.language = args.language.strip().lower()
    return args


def resolve_settings(args, config) -> dict:
    """Merges CLI flags over the conf file. Flags win."""
    audio_format = args.audio_format or str(config.get("audio_format", "m4a")).lower()
    if audio_format not in AUDIO_FORMATS:
        audio_format = "m4a"
    try:
        max_retries = max(0, int(config.get("max_retries", 2)))
    except (TypeError, ValueError):
        max_retries = 2
    creds = has_proxy_credentials(config)
    if args.no_proxy:
        proxy_allowed = False
    elif args.single:
        proxy_allowed = creds
    else:
        proxy_allowed = creds and bool(config.get("use_proxy_for_batch", True))
    return {
        "single": args.single,
        "proxy_allowed": proxy_allowed,
        "keep_audio": bool(args.keep_audio or config.get("keep_audio", False)),
        "audio_format": audio_format,
        "language": args.language or (str(config.get("language", "")).strip().lower() or None),
        "model": args.model or config.get("default_model") or DEFAULT_CONFIG["default_model"],
        "skip_silence": not args.no_vad and bool(config.get("skip_silence", True)),
        "max_retries": max_retries,
        "allow_download": args.allow_download,
    }


# --------------------------- text helpers ---------------------------

def sanitize_filename(name: str) -> str:
    name = re.sub(r'[\\/*?:"<>|]', '_', name)
    name = re.sub(r'\s+', ' ', name).strip()
    return name[:200]


def build_paragraphs(units, pause=PAUSE_BREAK, soft=SOFT_WRAP, hard=HARD_WRAP):
    """Groups timed words (or segments) into paragraphs.

    Each unit is a dict with text, start and end. A paragraph ends at a sentence
    end followed by a pause of `pause` seconds or more, at the first sentence end
    past `soft` characters, or at the first word past `hard` characters.
    """
    paragraphs = []
    current = []
    length = 0
    units = [u for u in units if str(u.get("text", "")).strip()]
    for idx, unit in enumerate(units):
        current.append(unit["text"])
        length += len(unit["text"])
        text = unit["text"].strip()
        is_end = text.endswith(SENTENCE_ENDS)
        nxt = units[idx + 1] if idx + 1 < len(units) else None
        gap = (nxt["start"] - unit["end"]) if nxt else None
        if (is_end and gap is not None and gap >= pause) or (is_end and length > soft) or length > hard:
            paragraphs.append(_join_units(current))
            current, length = [], 0
    if current:
        paragraphs.append(_join_units(current))
    return [p for p in paragraphs if p]


def _join_units(texts) -> str:
    return re.sub(r'\s+', ' ', "".join(texts)).strip()


def result_units(result):
    """Pulls timed units out of a Whisper result: words if present, else segments."""
    segments = _get(result, "segments") or []
    units = []

    def keep(text):  # drop "..." style hallucinations Whisper emits over silence
        return bool(re.search(r"\w", text or ""))

    for seg in segments:
        words = _get(seg, "words") or []
        if words:
            for w in words:
                if not keep(_get(w, "word")):
                    continue
                units.append({"text": _get(w, "word") or "", "start": float(_get(w, "start") or 0),
                              "end": float(_get(w, "end") or 0)})
        elif keep(_get(seg, "text")):
            units.append({"text": _get(seg, "text") or "", "start": float(_get(seg, "start") or 0),
                          "end": float(_get(seg, "end") or 0)})
    if not units:
        text = _get(result, "text") or ""
        if text.strip():
            units.append({"text": text, "start": 0.0, "end": 0.0})
    return units


def _get(obj, key):
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def format_duration(seconds) -> str:
    seconds = int(round(seconds or 0))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def build_markdown(title: str, url: str, paragraphs, model: str, language=None, duration=None) -> str:
    bits = [f"Transcribed on-device with {model.split('/')[-1]}"]
    if language:
        bits.append(f"language: {language}")
    if duration:
        bits.append(f"duration {format_duration(duration)}")
    md = f"# {title}\n\n"
    md += f"[🎥 Watch the video]({url})\n\n"
    md += "## Transcript\n\n"
    md += f"_{' · '.join(bits)}_\n\n"
    for p in paragraphs:
        md += p + "\n\n"
    return md


def is_run_on_transcript(markdown: str) -> tuple[bool, int]:
    paragraphs = [p.strip() for p in markdown.split('\n\n') if p.strip()]
    if not paragraphs:
        return False, 0
    longest = max(len(p) for p in paragraphs)
    return longest > RUN_ON_THRESHOLD, longest


def _save_placeholder(filepath, title, url, message="No transcript available"):
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n[🎥 Watch the video]({url})\n\n## Transcript\n\n**{message}**")


# --------------------------- resume state ---------------------------

def load_state(path=None) -> dict:
    path = Path(path) if path else STATE_FILE
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("videos"), dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {"videos": {}}


def save_state(state, path=None):
    path = Path(path) if path else STATE_FILE
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, path)


def record_state(state, vid_id, status, filename, path=None):
    state["videos"][vid_id] = {"status": status, "file": filename,
                               "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
    save_state(state, path)


def should_skip(state, vid_id, output_folder, filename):
    """Decides whether to skip a video. Returns (skip, reason).

    - Recorded as done and its file still exists: skip, whatever the numbering is now.
    - Recorded as failed: retry (the placeholder is overwritten).
    - Not recorded but the target file exists: skip (same rule as transcriptForged).
    """
    entry = state.get("videos", {}).get(vid_id)
    if entry:
        if entry.get("status") == "ok" and os.path.exists(os.path.join(output_folder, entry.get("file", ""))):
            return True, "already transcribed"
        if entry.get("status") == "failed":
            return False, "retrying earlier failure"
    if os.path.exists(os.path.join(output_folder, filename)):
        return True, "already exists"
    return False, ""


# --------------------------- yt-dlp ---------------------------

def get_playlist_videos(playlist_url: str):
    ydl_opts = {'extract_flat': True, 'quiet': True, 'no_warnings': True}
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(playlist_url, download=False)

    videos = []
    if 'entries' in info and info.get('entries'):
        for entry in info['entries']:
            if entry and entry.get('id'):
                videos.append({
                    'id': entry['id'],
                    'title': entry.get('title', f"Video {entry['id']}"),
                    'url': f"https://www.youtube.com/watch?v={entry['id']}"
                })
    else:
        videos.append({
            'id': info['id'],
            'title': info.get('title', 'Unknown Video'),
            'url': playlist_url
        })
    return videos


BLOCKED_PATTERNS = re.compile(
    r"HTTP Error (403|429)|Too Many Requests|Sign in to confirm|not a bot|confirm you.re not|"
    r"HTTP Error 4\d\d: Forbidden|rate.?limit|IP.*blocked|blocked.*IP", re.I)
UNAVAILABLE_PATTERNS = re.compile(
    r"Video unavailable|Private video|members-only|has been removed|account.*terminated|"
    r"not available in your country|Premieres in|live event will begin|age-restricted|"
    r"Join this channel|copyright", re.I)


def is_blocked_error(message) -> bool:
    return bool(BLOCKED_PATTERNS.search(str(message)))


def is_unavailable_error(message) -> bool:
    return bool(UNAVAILABLE_PATTERNS.search(str(message)))


def download_audio_once(url, vid_id, keep_audio, audio_format, proxy_url=None):
    """One yt-dlp audio download. Returns the downloaded file path."""
    AUDIO_FOLDER.mkdir(parents=True, exist_ok=True)
    opts = {
        'format': 'bestaudio/best',
        'outtmpl': str(AUDIO_FOLDER / f"{vid_id}.%(ext)s"),
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'noplaylist': True,
        'retries': 3,
        'socket_timeout': 30,
        'js_runtimes': {'node': {}},
    }
    if proxy_url:
        opts['proxy'] = proxy_url
    if keep_audio:
        opts['postprocessors'] = [{'key': 'FFmpegExtractAudio', 'preferredcodec': audio_format}]
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    downloads = info.get('requested_downloads') or []
    if downloads and downloads[0].get('filepath') and os.path.exists(downloads[0]['filepath']):
        return downloads[0]['filepath']
    for candidate in sorted(AUDIO_FOLDER.glob(f"{vid_id}.*")):
        if candidate.suffix not in ('.part', '.ytdl') and not candidate.name.endswith('.16k.wav'):
            return str(candidate)
    raise RuntimeError("yt-dlp finished but no audio file was found")


def download_with_policy(url, vid_id, settings, config, sleep=time.sleep, downloader=None, log=print):
    """Direct first. Retry through Webshare only if blocked and credentials are configured.

    Unavailable/private videos fail fast. Other errors retry with the same back-off
    as transcriptForged (120 s, then +60 s per attempt).
    """
    downloader = downloader or download_audio_once
    via_proxy = False
    attempt = 0
    while True:
        proxy_url = build_proxy_url(config) if via_proxy else None
        try:
            return downloader(url, vid_id, settings["keep_audio"], settings["audio_format"], proxy_url)
        except Exception as e:
            raw = str(e)                 # classify on the raw text,
            message = scrub(raw, config)  # but only ever show the scrubbed text
            if is_unavailable_error(raw):
                raise RuntimeError(f"Video unavailable: {message.strip()[:200]}")
            if is_blocked_error(raw) and settings["proxy_allowed"] and not via_proxy:
                log("   ⚠️ Blocked by YouTube — retrying through Webshare")
                via_proxy = True
                continue
            log(f"   ⚠️ Issue (attempt {attempt + 1}): {type(e).__name__}")
            if attempt < settings["max_retries"]:
                sleep(120 + attempt * 60)
                attempt += 1
                continue
            hint = "" if settings["proxy_allowed"] or not is_blocked_error(raw) else \
                " (blocked; no Webshare credentials in captureForged.conf, or proxy disabled)"
            raise RuntimeError(f"Audio download failed after retries: {message.strip()[:200]}{hint}")


# --------------------------- ffmpeg / silence ---------------------------

def to_wav16k(src, dst):
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ar", "16000", "-ac", "1",
           "-c:a", "pcm_s16le", str(dst)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg conversion failed: {proc.stderr.strip()[:200]}")


def probe_duration(path) -> float:
    proc = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                           "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                          capture_output=True, text=True)
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return 0.0


def parse_silencedetect(stderr: str, duration: float):
    """Parses ffmpeg silencedetect output into [(start, end), ...]."""
    silences = []
    start = None
    for line in stderr.splitlines():
        m = re.search(r"silence_start:\s*(-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
            continue
        m = re.search(r"silence_end:\s*(-?[\d.]+)", line)
        if m and start is not None:
            silences.append((start, float(m.group(1))))
            start = None
    if start is not None:  # silence runs to the end of the file
        silences.append((start, duration))
    return silences


def detect_silences(wav_path, noise_db, min_seconds, duration):
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav_path),
         "-af", f"silencedetect=noise={noise_db}dB:d={min_seconds}", "-f", "null", "-"],
        capture_output=True, text=True)
    return parse_silencedetect(proc.stderr, duration)


def speech_clips(silences, duration, pad=0.3):
    """Turns silence intervals into Whisper clip_timestamps (speech spans, original timeline).

    Returns None when there is nothing to skip, and [] when the whole file is silent.
    """
    if not silences or duration <= 0:
        return None
    clips = []
    cursor = 0.0
    for s_start, s_end in sorted(silences):
        speech_end = min(duration, s_start + pad)
        if s_start - cursor > 0.2:
            clips.append((max(0.0, cursor - pad), speech_end))
        cursor = max(cursor, s_end)
    if duration - cursor > 0.2:
        clips.append((max(0.0, cursor - pad), duration))
    if not clips:
        return []
    merged = [list(clips[0])]
    for c_start, c_end in clips[1:]:
        if c_start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], c_end)
        else:
            merged.append([c_start, c_end])
    flat = []
    for c_start, c_end in merged:
        flat.extend([round(c_start, 2), round(c_end, 2)])
    return flat


# --------------------------- model / transcription ---------------------------

_MODEL_CACHE = {}


def hf_hub_dir() -> Path:
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def cached_model_path(repo_id: str):
    """Returns the cached snapshot folder for a HF repo id, or None."""
    repo_dir = hf_hub_dir() / ("models--" + repo_id.replace("/", "--"))
    snaps = repo_dir / "snapshots"
    if not snaps.exists():
        return None
    for snap in sorted(snaps.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if (snap / "config.json").exists() and any(snap.glob("*.safetensors")):
            return snap
    return None


def load_model(repo_id: str, allow_download=False):
    if repo_id in _MODEL_CACHE:
        return _MODEL_CACHE[repo_id]
    local = cached_model_path(repo_id)
    if local is None and not allow_download:
        raise RuntimeError(f"Model {repo_id} is not in the Hugging Face cache. "
                           f"Re-run with --allow-download to fetch it.")
    if local is not None:
        os.environ["HF_HUB_OFFLINE"] = "1"  # cached: never touch the network
    from mlx_audio.stt.utils import load
    model = load(str(local) if local is not None else repo_id)
    _MODEL_CACHE[repo_id] = model
    return model


def transcribe_audio(model, wav_path, language=None, clips=None):
    """Runs Whisper with word timestamps. `clips` limits it to speech spans."""
    kwargs = {"word_timestamps": True, "verbose": None}
    if language:
        kwargs["language"] = language
    if clips:
        kwargs["clip_timestamps"] = clips
    return model.generate(str(wav_path), **kwargs)


def process_video(video, settings, config, model_loader=None, log=print):
    """Download, convert, transcribe. Returns (paragraphs, language, duration)."""
    vid_id, url = video["id"], video["url"]
    AUDIO_FOLDER.mkdir(parents=True, exist_ok=True)
    wav = AUDIO_FOLDER / f"{vid_id}.16k.wav"
    audio_path = None
    try:
        audio_path = download_with_policy(url, vid_id, settings, config, log=log)
        to_wav16k(audio_path, wav)
        duration = probe_duration(wav)
        clips = None
        if settings["skip_silence"]:
            silences = detect_silences(wav, config.get("silence_noise_db", -45),
                                       config.get("silence_min_seconds", 2.0), duration)
            clips = speech_clips(silences, duration)
            if clips == []:
                return [], None, duration
            if clips:
                skipped = sum(e - s for s, e in silences)
                log(f"   Skipping {format_duration(skipped)} of silence")
        loader = model_loader or (lambda repo: load_model(repo, settings["allow_download"]))
        model = loader(settings["model"])
        result = transcribe_audio(model, wav, settings["language"], clips)
        paragraphs = build_paragraphs(result_units(result))
        return paragraphs, _get(result, "language"), duration
    finally:
        if wav.exists():
            wav.unlink()
        if audio_path and os.path.exists(audio_path):
            if settings["keep_audio"]:
                video["_audio_path"] = audio_path
            else:
                os.remove(audio_path)


def keep_audio_file(video, stem, audio_format, log=print):
    src = video.pop("_audio_path", None)
    if not src or not os.path.exists(src):
        return
    dest = AUDIO_FOLDER / f"{stem}{Path(src).suffix or '.' + audio_format}"
    os.replace(src, dest)
    log(f"   🔊 Kept audio: {dest.name}")


# --------------------------- pacing ---------------------------

def get_delay_seconds(default=30):
    print("\nChoose delay between videos (seconds):")
    options = [15, 30, 60, 90, 120]
    for n, secs in enumerate(options, 1):
        print(f"  {n}) {secs}" + (" (default)" if secs == default else ""))
    print(f"Enter number (1–5) or press Enter for {default}:")
    choice = input("> ").strip()

    try:
        if choice == "":
            return default
        num = int(choice)
        return options[num - 1] if 1 <= num <= 5 else default
    except ValueError:
        print(f"Invalid choice — using {default} seconds.")
        return default


# --------------------------- --check ---------------------------

def _tool_version(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        return (out.stdout or out.stderr).splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def _version_tuple(text):
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


def run_check(config_path=None) -> int:
    print("captureForged setup check\n")
    problems = 0

    def report(ok, label, detail="", warn=False):
        nonlocal problems
        icon = "✅" if ok else ("⚠️ " if warn else "❌")
        if not ok and not warn:
            problems += 1
        print(f"{icon} {label}" + (f": {detail}" if detail else ""))

    py = sys.version_info
    report(py >= (3, 9), "Python", f"{py.major}.{py.minor}.{py.micro} ({sys.executable})")
    in_venv = (BASE_DIR / ".venv" / "bin" / "python").exists()
    report(in_venv, ".venv", "found" if in_venv else "missing — run: python3.12 -m venv .venv && "
           ".venv/bin/python -m pip install -r requirements.txt")

    if yt_dlp is None:
        report(False, "yt-dlp", "not importable in this interpreter")
    else:
        ver = yt_dlp.version.__version__
        report(_version_tuple(ver) >= MIN_YT_DLP, "yt-dlp", f"{ver} (need {'.'.join(map(str, MIN_YT_DLP))}+)")
    try:
        from importlib.metadata import version as pkg_version
        report(True, "yt-dlp-ejs", pkg_version("yt-dlp-ejs"))
    except Exception:
        report(False, "yt-dlp-ejs", "missing — install yt-dlp[default]")

    node = shutil.which("node")
    node_ver = _tool_version(["node", "--version"]) if node else None
    report(bool(node_ver) and _version_tuple(node_ver)[0] >= 22, "node (yt-dlp JS runtime)",
           f"{node_ver} (need 22+)" if node_ver else "not found")
    for tool in ("ffmpeg", "ffprobe"):
        ver = _tool_version([tool, "-version"]) if shutil.which(tool) else None
        report(bool(ver), tool, ver.replace("version ", "").split(" Copyright")[0] if ver else "not found")

    try:
        from importlib.metadata import version as pkg_version
        import mlx_audio  # noqa: F401
        report(True, "mlx-audio", f"{pkg_version('mlx-audio')} imports OK")
    except Exception as e:
        report(False, "mlx-audio", f"import failed ({type(e).__name__})")

    cfg_path = Path(config_path) if config_path else CONFIG_FILE
    config = dict(DEFAULT_CONFIG)
    if cfg_path.exists():
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            config.update(data if isinstance(data, dict) else {})
            report(isinstance(data, dict), cfg_path.name, "readable")
        except (json.JSONDecodeError, OSError) as e:
            report(False, cfg_path.name, f"not readable ({type(e).__name__})")
    else:
        report(True, cfg_path.name, "not created yet (written on first run)", warn=True)

    model = config.get("default_model") or DEFAULT_CONFIG["default_model"]
    snap = cached_model_path(model)
    if snap:
        size = sum(f.stat().st_size for f in snap.iterdir()) / 1e9
        report(True, f"model {model}", f"cached ({size:.1f} GB)")
    else:
        report(False, f"model {model}", "not cached — would need a download (use --allow-download)")

    creds = has_proxy_credentials(config)
    report(creds, "Webshare credentials", "present" if creds else "not set (optional — direct downloads only)",
           warn=not creds)

    print("\n" + ("✅ Setup looks good." if problems == 0 else f"❌ {problems} problem(s) found."))
    return 0 if problems == 0 else 1


# --------------------------- main ---------------------------

def main(argv=None):
    args = parse_args(argv)

    if args.check:
        sys.exit(run_check())

    if yt_dlp is None:
        print("yt-dlp is not installed in this interpreter. Create the .venv and run: "
              "pip install -r requirements.txt  (or run --check).")
        sys.exit(1)

    print("YouTube Audio Grabber & Transcriber with Run-on Report\n")

    first_run = not CONFIG_FILE.exists()
    config = load_config()
    if first_run:
        save_config(config)
        print(f"Created {CONFIG_FILE.name} with defaults. Webshare credentials are optional — add "
              f"webshare_username and webshare_password there to enable the proxy fallback.\n")

    settings = resolve_settings(args, config)
    if args.no_proxy:
        print("Proxy disabled (--no-proxy): direct downloads only.\n")
    elif settings["proxy_allowed"]:
        print("Direct downloads first; Webshare is used only if YouTube blocks the request.\n")
    else:
        print("No Webshare proxy in use: direct downloads only.\n")

    if args.single:
        delay_seconds = 0
    elif args.delay is not None:
        delay_seconds = max(0, args.delay)
    else:
        try:
            default_delay = int(config.get("delay_seconds", 30))
        except (TypeError, ValueError):
            default_delay = 30
        delay_seconds = get_delay_seconds(default_delay)
        print(f"Using {delay_seconds}-second delay between videos.\n")

    OUTPUT_FOLDER.mkdir(exist_ok=True)
    state = load_state()
    run_on_report = []
    counts = {"saved": 0, "skipped": 0, "failed": 0}
    pending_url = args.url

    while True:
        if pending_url:
            url = pending_url
        elif args.single:
            print("\nEnter video URL (or Enter to quit):")
            url = input("> ").strip()
        else:
            print("\nEnter video/playlist URL (or Enter to quit):")
            url = input("> ").strip()
        if not url:
            break

        try:
            print("\nFetching video info..." if args.single else "\nFetching playlist...")
            videos = get_playlist_videos(url)
        except Exception as e:
            print(f"   ❌ Could not read that URL: {scrub(e, config)}")
            if pending_url:
                break
            continue
        if args.single:
            videos = videos[:1]
        else:
            print(f"Found {len(videos)} video(s).\n")

        for i, video in enumerate(videos, 1):
            vid_id, title, vurl = video['id'], video['title'], video['url']
            print(f"[{i}/{len(videos)}] Processing: {title}")

            safe_title = sanitize_filename(title)
            filename = f"{i:02d} - {safe_title}.md" if not args.single else f"{safe_title}.md"
            filepath = os.path.join(OUTPUT_FOLDER, filename)

            skip, reason = should_skip(state, vid_id, OUTPUT_FOLDER, filename)
            if skip:
                print(f"   Skipping ({reason})")
                counts["skipped"] += 1
                continue

            start = time.time()
            try:
                paragraphs, language, duration = process_video(video, settings, config)
                if not paragraphs:
                    _save_placeholder(filepath, title, vurl, "No speech detected")
                    record_state(state, vid_id, "failed", filename)
                    counts["failed"] += 1
                    print("   ⚠️ No speech detected")
                else:
                    markdown = build_markdown(title, vurl, paragraphs, settings["model"], language, duration)
                    with open(filepath, "w", encoding="utf-8") as f:
                        f.write(markdown)
                    record_state(state, vid_id, "ok", filename)
                    counts["saved"] += 1
                    is_bad, longest = is_run_on_transcript(markdown)
                    elapsed = time.time() - start
                    print(f"   ✅ Saved: {filename}  ({format_duration(duration)} audio in {elapsed:.0f}s)"
                          + ("  ⚠️ LONG PARAGRAPH" if is_bad else ""))
                    if is_bad:
                        run_on_report.append((filename, longest))
                if settings["keep_audio"]:
                    keep_audio_file(video, filename[:-3], settings["audio_format"])
            except Exception as e:
                message = scrub(e, config)
                print(f"   ❌ Error: {message}")
                _save_placeholder(filepath, title, vurl, f"Error: {message}")
                record_state(state, vid_id, "failed", filename)
                counts["failed"] += 1

            if i < len(videos) and delay_seconds:
                print(f"   Pausing {delay_seconds} seconds before next video...")
                time.sleep(delay_seconds)

        if pending_url:
            break
        print("\nProcess another? (y/n):")
        again = input("> ").strip().lower()
        if again != 'y':
            break

    print(f"\nSaved {counts['saved']}, skipped {counts['skipped']}, failed {counts['failed']}.")
    if run_on_report:
        print("\n" + "="*60)
        print("RUN-ON REPORT (long paragraphs detected)")
        print("="*60)
        for filename, length in run_on_report:
            print(f"• {filename}  (longest paragraph: {length} chars)")
        print("\nSuggestion: Re-run these individually or manually break long paragraphs.")
    else:
        print("\n✅ No run-on transcripts detected.")
    print("="*60)


if __name__ == "__main__":
    ensure_venv()
    main()
