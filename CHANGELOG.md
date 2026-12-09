# captureForged Changelog

All notable changes to this project will be documented in this file. The format is based on Keep a Changelog, and this project adheres to Semantic Versioning.

## [Unreleased]

## [v1.0.0] - 2026-12-09

### Added

- Initial Release: Grabs the audio from YouTube playlists or single videos with `yt-dlp` and transcribes it on-device with Whisper (MLX, `openai/whisper-large-v3-turbo`) through `mlx-audio`.
- Playlist mode by default, plus a `--single` flag for one video.
- Direct downloads first, with an automatic retry through Webshare rotating residential proxies only when YouTube blocks the request and credentials are configured. `--no-proxy` disables the proxy entirely.
- Smart Markdown generation that groups word-timestamped text into paragraphs at sentence ends after a pause of about one second, with 400-character soft and 600-character hard limits.
- Language auto-detect, with a `--language` override.
- Silence skipping with `ffmpeg` `silencedetect` (no extra library) so long silences are not transcribed.
- `--keep-audio` with `--audio-format m4a|mp3|wav|opus` to keep the downloaded audio in `.audio/`.
- Resume for interrupted playlists through `.captureForged-state.json`, with failed videos retried on the next run.
- Run-on text detection & report at the end of execution to flag unbroken monologue blocks.
- `--check` to verify Python, `yt-dlp`, Node, `ffmpeg`, `mlx-audio`, the cached model, the conf file and whether proxy credentials are present.
- Safe credential handling via `captureForged.conf` (gitignored), with `captureForged.conf.example`. Credentials are scrubbed from every message.
- Unit tests in `tests/` that run without `mlx-audio` or network access.
