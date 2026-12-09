![Apps-reForged](Apps-reForged.png)

# captureForged

A simple, reliable Python script to grab the audio from YouTube playlists or single videos, transcribe it on your own Mac, and save it as clean, paragraph-grouped Markdown files.

## Overview

captureForged is the audio-based sibling of transcriptForged. Where transcriptForged reads YouTube's captions, captureForged downloads the audio with `yt-dlp` and transcribes it locally with Whisper running on Apple Silicon through MLX. That means it works on videos with no captions, and the text is as good as the model, not as good as YouTube's automated captions.

Downloads go out directly first. If YouTube blocks the request (HTTP 403 or 429, or the "sign in to confirm you're not a bot" message), captureForged retries through Webshare rotating residential proxies, but only when you have configured credentials. Webshare is optional, and `--no-proxy` turns it off completely.

The application uses word timestamps to group the transcript into readable paragraphs instead of one massive block of text. It automatically flags transcripts with overly long, unbroken sections so you can review them.

## Features

- **Playlist or Single-Video Mode:** Operate in batch on a full playlist (the default), or pinpoint one video with the `--single` flag.
- **On-Device Transcription:** Audio never leaves your Mac for transcription. It uses `openai/whisper-large-v3-turbo` from your Hugging Face cache through [mlx-audio](https://github.com/Blaizzy/mlx-audio).
- **Language Auto-Detect:** The spoken language is detected automatically. Use `--language` (for example `--language es`) to force one.
- **Direct First, Proxy Only If Blocked:** Downloads go direct. A block triggers one retry through Webshare when credentials are configured. `--no-proxy` disables the proxy.
- **Readable Markdown Output:** Each transcript is saved as a Markdown file with the video title, a watch link, and text grouped into paragraphs at sentence ends after a pause of about one second, with a 400-character soft wrap and a 600-character hard wrap.
- **Run-on Detection & Report:** Automatically flags generated Markdown files that contain very long, unbroken paragraphs (defaults to 1,200 characters) and prints a report at the end of the run.
- **Silence Skipping:** Long silences (two seconds or more) are detected with `ffmpeg` and skipped, which saves time and stops Whisper from inventing text over silence. No extra library is needed.
- **Resume:** Interrupted playlists pick up where they stopped. Finished videos are remembered in `.captureForged-state.json`, and videos that failed are retried on the next run.
- **Keep the Audio:** `--keep-audio` saves the downloaded audio in `.audio/`, in the format you choose with `--audio-format` (`m4a`, `mp3`, `wav` or `opus`).
- **Transient Error Resilience:** Automatically retries failed downloads (up to two retries, with a 120-second initial pause that increases on later attempts). Unavailable or private videos fail fast.
- **Smart Pacing & Skipping:** Introduces a configurable delay between pulls (15, 30, 60, 90, or 120 seconds; default 30) and skips existing files so already-transcribed videos are not overwritten.
- **Failure Placeholders:** If the audio cannot be downloaded or transcribed, the script still writes a placeholder Markdown file noting the problem so the gap is visible in your output folder.
- **Setup Check:** `--check` verifies Python, `yt-dlp`, Node, `ffmpeg`, `mlx-audio`, the cached model and your conf file in one pass.
- **Safe Credential Handling:** Webshare credentials are optional and live in `captureForged.conf`, which is gitignored. They are scrubbed from every message the script prints or saves.
- **Continuous Workflow:** After each playlist or video, the script asks if you want to process another URL in the same mode without restarting.
- **Project Virtualenv Awareness:** If a `.venv` folder exists next to the script, captureForged re-launches itself with that interpreter so the installed dependencies are used automatically.

## Requirements

- Apple Silicon Mac (MLX runs on Apple's GPU) and Python 3.9+ (3.12 recommended)
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** (2026.8.19 or later, installed as `yt-dlp[default]`): Required to download the audio and to read titles and IDs from playlists or single-video URLs. The `default` extra includes `yt-dlp-ejs`, which YouTube extraction needs.
- **[Node.js](https://nodejs.org/)** (22 or later): The JavaScript runtime yt-dlp uses to solve YouTube's challenges.
- **[ffmpeg](https://ffmpeg.org/)** (including `ffprobe`): Required for audio conversion and silence detection (`brew install ffmpeg`).
- **[mlx-audio](https://github.com/Blaizzy/mlx-audio):** Runs Whisper on-device.
- **Whisper model in your Hugging Face cache:** `openai/whisper-large-v3-turbo` (about 1.5 GB). captureForged never downloads a model unless you pass `--allow-download`.
- **Webshare Proxy Account (optional):** A free-tier or paid [Webshare](https://www.webshare.io/) account with **Rotating Residential** proxies. Datacenter or static proxies will be blocked by YouTube. The script requests US exit IPs.

## Installation

1. **Download** the script to your local machine. You can clone the repository or download the latest release:

   ```
   git clone https://github.com/oldmanumby/captureForged.git
   cd captureForged
   ```

2. **Make it executable** (macOS only):

   ```
   chmod +x captureForged.py
   ```

3. **Create a virtual environment and install dependencies** (about 670 MB):

   ```
   python3.12 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

4. **Check your setup:**

   ```
   python3 captureForged.py --check
   ```

## Configuration

Nothing needs to be configured to get started. The first time you run captureForged it creates `captureForged.conf` next to the script with sensible defaults. Do not commit that file; it can contain secrets and is listed in `.gitignore`. `captureForged.conf.example` shows every key:

| Key | Default | Meaning |
|---|---|---|
| `webshare_username` / `webshare_password` | empty | Optional Webshare credentials for the blocked-request fallback. |
| `use_proxy_for_batch` | `true` | Allow the Webshare fallback in playlist mode (needs credentials). |
| `delay_seconds` | `30` | Default pause between videos (15, 30, 60, 90 or 120). |
| `default_model` | `openai/whisper-large-v3-turbo` | Hugging Face repo id of the Whisper model. |
| `language` | empty | Force a language code. Empty means auto-detect. |
| `keep_audio` | `false` | Keep the downloaded audio in `.audio/`. |
| `audio_format` | `m4a` | Format for kept audio: `m4a`, `mp3`, `wav` or `opus`. |
| `max_retries` | `2` | Download retries before a placeholder is written. |
| `skip_silence` | `true` | Skip long silences with `ffmpeg`. |
| `silence_noise_db` | `-45` | Level below which audio counts as silence. |
| `silence_min_seconds` | `2.0` | Shortest silence that is skipped. |

To use the proxy fallback:

1. Go to [https://www.webshare.io/](https://www.webshare.io/) and sign up (the free trial provides enough data for testing).
2. Select **Rotating Residential** proxies (datacenter/static proxies will be blocked by YouTube).
3. From your Webshare dashboard, locate your **Proxy Username** and **Proxy Password**, and put them in `captureForged.conf`.

## Usage

The script processes each video, downloads its audio, transcribes it, and saves a Markdown file in the `transcripts/` folder (created automatically). Playlist exports are numbered (`01 - Video Title.md`). In `--single` mode, files are named from the video title alone (`Video Title.md`). Titles are sanitized for the filesystem and truncated to 200 characters.

### Running the Script

```
./captureForged.py
# or
python3 captureForged.py
```

**Playlist Mode (default):** Transcribe an entire playlist at once:

```
python3 captureForged.py
```

**Single Video Mode:** Transcribe one video at a time using the `--single` flag:

```
python3 captureForged.py --single
```

**Quick one-off, no proxy:** Pass the URL and `--no-proxy`. The script runs once and exits.

```
python3 captureForged.py --single --no-proxy "https://www.youtube.com/watch?v=VIDEO_ID"
```

### Command-Line Options

| Option | What it does |
|---|---|
| `URL` | Process this URL and exit, without the URL prompt or the "another?" loop. |
| `--single` | Single-video mode (unnumbered filenames). |
| `--no-proxy` | Never use Webshare. |
| `--language CODE` | Force the spoken language (default: auto-detect). |
| `--keep-audio` | Keep the audio in `.audio/`. |
| `--audio-format FORMAT` | `m4a`, `mp3`, `wav` or `opus` for kept audio. |
| `--model REPO` | Use another cached Whisper model. |
| `--delay SECONDS` | Skip the delay menu. |
| `--no-vad` | Do not skip long silences. |
| `--allow-download` | Allow downloading a model that is not cached. |
| `--check` | Verify setup and exit. |

### Example Workflow

1. Run `python3 captureForged.py --check` once to confirm the setup.
2. Run the script and select your delay pacing (for example, 30 seconds).
3. Paste the URL of your playlist or video.
4. Let the application run. It will pause between videos to reduce rate-limiting, and it will skip any videos it has already transcribed.
5. Check the `transcripts/` folder to verify the results.
6. Review the Run-on Report at the end of the script and manually break up any long paragraphs if needed.
7. Choose whether to process another URL before quitting.

### Sample Prompts

```
YouTube Audio Grabber & Transcriber with Run-on Report

Direct downloads first; Webshare is used only if YouTube blocks the request.

Choose delay between videos (seconds):
  1) 15
  2) 30 (default)
  3) 60
  4) 90
  5) 120
Enter number (1–5) or press Enter for 30:
> 2
Using 30-second delay between videos.


Enter video/playlist URL (or Enter to quit):
> https://www.youtube.com/playlist?list=YOUR_PLAYLIST_ID

Fetching playlist...
Found 12 video(s).

[1/12] Processing: Example Episode Title
   ✅ Saved: 01 - Example Episode Title.md  (12:04 audio in 71s)
   Pausing 30 seconds before next video...

Process another? (y/n):
> n

Saved 12, skipped 0, failed 0.

✅ No run-on transcripts detected.
============================================================
```

## Advanced Features

- **`--single` mode:** Prompts for a video URL instead of a playlist URL and writes unnumbered filenames. The delay menu is skipped because there is nothing to pace.
- **Proxy fallback:** A block is an HTTP 403 or 429, "Too Many Requests", or the "sign in to confirm you're not a bot" message. The retry goes through Webshare with US exit IPs (`<username>-US-rotate`). In `--single` mode the fallback is used whenever credentials exist; in playlist mode it also needs `use_proxy_for_batch` to be `true`.
- **Paragraph grouping:** Words are joined until a sentence-ending mark (`. ! ? " ” …`) is followed by a pause of one second or more, the first sentence end after 400 characters, or a hard stop at 600 characters.
- **Silence skipping:** `ffmpeg`'s `silencedetect` finds silences of `silence_min_seconds` or longer. Only the speech spans are sent to Whisper, so timestamps still line up with the original audio. If the whole file is silent, a "No speech detected" placeholder is written.
- **Resume:** `.captureForged-state.json` records each video ID with its status and file name. A finished video is skipped even if the playlist order changed. A failed video is retried. A file that already exists but is not in the state file is skipped, like in transcriptForged.
- **Kept audio:** With `--keep-audio` the audio is saved as `.audio/<transcript name>.<format>`. Without it, the audio is deleted after transcription.
- **Run-on threshold:** Change `RUN_ON_THRESHOLD = 1200` near the top of `captureForged.py` to make detection more or less sensitive. `SOFT_WRAP`, `HARD_WRAP` and `PAUSE_BREAK` sit beside it.
- **Existing files are kept:** If the destination Markdown file already exists, that video is skipped. Delete or rename the file if you need to transcribe it again.
- **Automatic `.venv` handoff:** When `.venv/bin/python` exists beside the script, a bare `python3 captureForged.py` relaunches inside that environment.

## Troubleshooting

- **Blocked, or "Sign in to confirm you're not a bot":** Add Webshare credentials to `captureForged.conf`, or wait and try again. Without credentials the script retries with a pause and then writes a placeholder.
- **Model not in the Hugging Face cache:** captureForged will not download a model on its own. Pass `--allow-download` to let `mlx-audio` fetch it (about 1.5 GB for `whisper-large-v3-turbo`).
- **Transcript has text over a silent stretch:** Raise `silence_noise_db` (for example `-40`) or lower `silence_min_seconds` so more silence is skipped.
- **File has very long paragraphs:** Spoken audio with few pauses can produce long paragraphs. Adjust `RUN_ON_THRESHOLD` or break them by hand.
- **Missing dependencies / import errors:** Create the project `.venv`, then run `pip install -r requirements.txt` and `python3 captureForged.py --check`.
- **`No supported JavaScript runtime` warning:** Install Node 22 or later. captureForged passes it to yt-dlp automatically.
- **Wrong language detected:** Use `--language CODE` to force one.

## Tests

The unit tests run without `mlx-audio` or network access:

```
python3 -m unittest discover -s tests -v
```

## Sibling Tools

**[transcriptForged](https://github.com/oldmanumby/transcriptForged)** grabs YouTube's existing captions. It does not download audio and does not use a model.

- **Fast:** A long playlist finishes in seconds.
- **Light:** No audio download, no model, and a small install.
- **Any machine:** Runs on any computer with Python.

**[captureForged](https://github.com/oldmanumby/captureForged)** downloads the audio and transcribes it locally with Whisper through `mlx-audio`.

- **More accurate:** Transcripts come out with cleaner punctuation.
- **No captions needed:** Works on videos that have no captions.
- **Fully local:** Transcription runs on your own Apple Silicon Mac.

## License

This project is licensed under the **GNU General Public License v3.0 (GPL-3.0)**.

You are free to use, modify, and distribute this software, provided that you:

- Disclose the source code of any modifications you make.
- License your modified versions under the same GPL-3.0 license.
- Preserve the original copyright notices and disclaimers.

See the [LICENSE](LICENSE.md) file for the complete text of the GPL-3.0 license.
