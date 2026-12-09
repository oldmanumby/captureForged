"""Unit tests for captureForged. They run without mlx-audio, yt-dlp or network access:
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import captureForged as cf  # noqa: E402


def words(text, start=0.0, step=0.4, gaps=None):
    """Builds timed word units from a string. gaps maps word index -> extra pause after it."""
    gaps = gaps or {}
    units, t = [], start
    for i, w in enumerate(text.split()):
        units.append({"text": " " + w, "start": t, "end": t + 0.3})
        t += step + gaps.get(i, 0.0)
    return units


class ParagraphTests(unittest.TestCase):
    def test_breaks_at_sentence_end_after_pause(self):
        units = words("Hello there. This is next.", gaps={1: 1.5})
        self.assertEqual(cf.build_paragraphs(units), ["Hello there.", "This is next."])

    def test_no_break_on_pause_without_sentence_end(self):
        units = words("Hello there this is next.", gaps={1: 1.5})
        self.assertEqual(cf.build_paragraphs(units), ["Hello there this is next."])

    def test_short_pause_after_sentence_does_not_break(self):
        units = words("Hello there. This is next.", gaps={1: 0.2})
        self.assertEqual(cf.build_paragraphs(units), ["Hello there. This is next."])

    def test_soft_wrap_breaks_at_next_sentence_end(self):
        sentence = "word " * 30 + "end."
        units = words((sentence + " ") * 6)
        paras = cf.build_paragraphs(units)
        self.assertGreater(len(paras), 1)
        for p in paras[:-1]:
            self.assertTrue(p.endswith("."))
            self.assertGreater(len(p), cf.SOFT_WRAP)

    def test_hard_wrap_breaks_mid_sentence(self):
        units = words("word " * 400)
        paras = cf.build_paragraphs(units)
        self.assertGreater(len(paras), 1)
        self.assertTrue(all(len(p) <= cf.HARD_WRAP + 10 for p in paras))

    def test_empty_and_blank_units(self):
        self.assertEqual(cf.build_paragraphs([]), [])
        self.assertEqual(cf.build_paragraphs([{"text": "  ", "start": 0, "end": 1}]), [])

    def test_cjk_joins_without_spaces(self):
        units = [{"text": "你好", "start": 0, "end": 1}, {"text": "世界。", "start": 1, "end": 2}]
        self.assertEqual(cf.build_paragraphs(units), ["你好世界。"])

    def test_result_units_prefers_words_and_drops_ellipses(self):
        result = {"segments": [{"text": " Hi.", "start": 0, "end": 1,
                                "words": [{"word": " Hi.", "start": 0, "end": 1}, {"word": " ...", "start": 1, "end": 2}]},
                               {"text": " ...", "start": 2, "end": 3}]}
        self.assertEqual([u["text"] for u in cf.result_units(result)], [" Hi."])

    def test_result_units_falls_back_to_segments_then_text(self):
        seg = {"segments": [{"text": " One.", "start": 0, "end": 1}]}
        self.assertEqual(cf.result_units(seg)[0]["text"], " One.")
        self.assertEqual(cf.result_units({"text": "Just text."})[0]["text"], "Just text.")

    def test_run_on_detection(self):
        self.assertEqual(cf.is_run_on_transcript("# T\n\nshort\n\n" + "x" * 1300), (True, 1300))
        self.assertEqual(cf.is_run_on_transcript("# T\n\nshort"), (False, 5))

    def test_markdown_shape(self):
        md = cf.build_markdown("Title", "https://youtu.be/x", ["One.", "Two."], "openai/whisper-large-v3-turbo", "en", 125)
        self.assertTrue(md.startswith("# Title\n\n[🎥 Watch the video](https://youtu.be/x)\n\n## Transcript\n\n_"))
        self.assertIn("whisper-large-v3-turbo · language: en · duration 2:05", md)
        self.assertTrue(md.endswith("One.\n\nTwo.\n\n"))


class SilenceTests(unittest.TestCase):
    def test_parse_silencedetect(self):
        out = "[silencedetect] silence_start: 0\n[silencedetect] silence_end: 6.02 | silence_duration: 6.02\n" \
              "[silencedetect] silence_start: 36\n"
        self.assertEqual(cf.parse_silencedetect(out, 72.0), [(0.0, 6.02), (36.0, 72.0)])

    def test_speech_clips(self):
        self.assertIsNone(cf.speech_clips([], 60))
        self.assertEqual(cf.speech_clips([(0.0, 6.0), (36.0, 42.0)], 72.0), [5.7, 36.3, 41.7, 72.0])
        self.assertEqual(cf.speech_clips([(0.0, 60.0)], 60.0), [])


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, name):
        Path(self.out, name).write_text("x")

    def test_fresh_video_not_skipped(self):
        self.assertEqual(cf.should_skip({"videos": {}}, "a", self.out, "01 - A.md"), (False, ""))

    def test_done_in_state_skips_even_if_renumbered(self):
        self.touch("01 - A.md")
        state = {"videos": {"a": {"status": "ok", "file": "01 - A.md"}}}
        self.assertEqual(cf.should_skip(state, "a", self.out, "02 - A.md"), (True, "already transcribed"))

    def test_failed_in_state_is_retried(self):
        self.touch("01 - A.md")
        state = {"videos": {"a": {"status": "failed", "file": "01 - A.md"}}}
        self.assertEqual(cf.should_skip(state, "a", self.out, "01 - A.md"), (False, "retrying earlier failure"))

    def test_existing_file_without_state_is_skipped(self):
        self.touch("01 - A.md")
        self.assertEqual(cf.should_skip({"videos": {}}, "a", self.out, "01 - A.md"), (True, "already exists"))

    def test_state_missing_file_reprocessed(self):
        state = {"videos": {"a": {"status": "ok", "file": "gone.md"}}}
        self.assertFalse(cf.should_skip(state, "a", self.out, "01 - A.md")[0])

    def test_state_roundtrip_and_corrupt_file(self):
        path = Path(self.out, "state.json")
        state = cf.load_state(path)
        cf.record_state(state, "a", "ok", "01 - A.md", path)
        self.assertEqual(cf.load_state(path)["videos"]["a"]["status"], "ok")
        path.write_text("{not json")
        self.assertEqual(cf.load_state(path), {"videos": {}})


class ArgsAndModeTests(unittest.TestCase):
    CREDS = {"webshare_username": "u", "webshare_password": "p", "use_proxy_for_batch": True}

    def settings(self, argv, config=None):
        config = dict(cf.DEFAULT_CONFIG, **(config or {}))
        return cf.resolve_settings(cf.parse_args(argv), config)

    def test_default_is_playlist_without_proxy_creds(self):
        s = self.settings([])
        self.assertFalse(s["single"])
        self.assertFalse(s["proxy_allowed"])
        self.assertIsNone(s["language"])
        self.assertEqual(s["audio_format"], "m4a")
        self.assertTrue(s["skip_silence"])

    def test_proxy_only_with_credentials(self):
        self.assertTrue(self.settings([], self.CREDS)["proxy_allowed"])
        self.assertFalse(self.settings([], {**self.CREDS, "use_proxy_for_batch": False})["proxy_allowed"])

    def test_no_proxy_always_wins(self):
        self.assertFalse(self.settings(["--no-proxy"], self.CREDS)["proxy_allowed"])
        self.assertFalse(self.settings(["--single", "--no-proxy"], self.CREDS)["proxy_allowed"])

    def test_single_uses_proxy_fallback_when_configured(self):
        s = self.settings(["--single"], {**self.CREDS, "use_proxy_for_batch": False})
        self.assertTrue(s["single"] and s["proxy_allowed"])

    def test_flags_override_config(self):
        s = self.settings(["--keep-audio", "--audio-format", "wav", "--language", "ES", "--no-vad", "--model", "x/y"],
                          {"audio_format": "mp3", "language": "en"})
        self.assertTrue(s["keep_audio"])
        self.assertEqual((s["audio_format"], s["language"], s["model"]), ("wav", "es", "x/y"))
        self.assertFalse(s["skip_silence"])

    def test_bad_conf_values_fall_back(self):
        s = self.settings([], {"audio_format": "flac", "max_retries": "lots"})
        self.assertEqual((s["audio_format"], s["max_retries"]), ("m4a", 2))

    def test_url_positional_and_invalid_format_rejected(self):
        self.assertEqual(cf.parse_args(["--single", "https://youtu.be/x"]).url, "https://youtu.be/x")
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            cf.parse_args(["--audio-format", "flac"])

    def test_proxy_url_and_scrub(self):
        config = {"webshare_username": "user1", "webshare_password": "pw9"}
        url = cf.build_proxy_url(config)
        self.assertEqual(url, "http://user1-US-rotate:pw9@p.webshare.io:80/")
        self.assertNotIn("pw9", cf.scrub(f"cannot connect to {url}", config))
        self.assertNotIn("user1", cf.scrub(f"cannot connect to {url}", config))

    def test_config_defaults_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(cf.load_config(Path(d, "none.conf")), cf.DEFAULT_CONFIG)
            p = Path(d, "c.conf")
            p.write_text(json.dumps({"delay_seconds": 60}))
            self.assertEqual(cf.load_config(p)["delay_seconds"], 60)
            self.assertEqual(cf.load_config(p)["audio_format"], "m4a")


class DownloadPolicyTests(unittest.TestCase):
    def settings(self, proxy_allowed=True, retries=2):
        return {"keep_audio": False, "audio_format": "m4a", "proxy_allowed": proxy_allowed, "max_retries": retries}

    CONFIG = {"webshare_username": "user1", "webshare_password": "pw9"}

    def run_policy(self, errors, settings, ok="file.m4a"):
        calls, sleeps = [], []

        def downloader(url, vid, keep, fmt, proxy):
            calls.append(proxy)
            if errors:
                raise Exception(errors.pop(0))
            return ok

        result = cf.download_with_policy("u", "id", settings, self.CONFIG, sleep=sleeps.append,
                                         downloader=downloader, log=lambda *_: None)
        return result, calls, sleeps

    def test_direct_success_never_uses_proxy(self):
        result, calls, _ = self.run_policy([], self.settings())
        self.assertEqual((result, calls), ("file.m4a", [None]))

    def test_blocked_falls_back_to_proxy_without_sleeping(self):
        result, calls, sleeps = self.run_policy(["HTTP Error 429: Too Many Requests"], self.settings())
        self.assertEqual(result, "file.m4a")
        self.assertIsNone(calls[0])
        self.assertTrue(calls[1].startswith("http://user1-US-rotate:pw9@"))
        self.assertEqual(sleeps, [])

    def test_blocked_without_proxy_allowed_retries_then_fails_with_hint(self):
        errors = ["Sign in to confirm you’re not a bot"] * 5
        with self.assertRaises(RuntimeError) as ctx:
            self.run_policy(errors, self.settings(proxy_allowed=False))
        self.assertIn("no Webshare credentials", str(ctx.exception))

    def test_unavailable_fails_fast(self):
        errors = ["Video unavailable. This video is private"]
        with self.assertRaises(RuntimeError):
            _, calls, sleeps = self.run_policy(errors, self.settings())
        self.assertEqual(errors, [])

    def test_backoff_schedule(self):
        _, calls, sleeps = self.run_policy(["network hiccup", "network hiccup"], self.settings())
        self.assertEqual(sleeps, [120, 180])

    def test_error_classifiers(self):
        self.assertTrue(cf.is_blocked_error("ERROR: unable to download: HTTP Error 403: Forbidden"))
        self.assertFalse(cf.is_blocked_error("Video unavailable"))
        self.assertTrue(cf.is_unavailable_error("Private video. Sign in if you've been granted access"))


class TranscribeWithMockModelTests(unittest.TestCase):
    def test_transcribe_audio_passes_language_and_clips(self):
        model = mock.Mock()
        model.generate.return_value = {"segments": []}
        cf.transcribe_audio(model, "a.wav", "en", [1.0, 2.0])
        _, kwargs = model.generate.call_args
        self.assertEqual((kwargs["language"], kwargs["clip_timestamps"], kwargs["word_timestamps"]),
                         ("en", [1.0, 2.0], True))

    def test_auto_detect_omits_language(self):
        model = mock.Mock()
        cf.transcribe_audio(model, "a.wav")
        self.assertNotIn("language", model.generate.call_args[1])

    def test_load_model_refuses_uncached_without_flag(self):
        with mock.patch.object(cf, "cached_model_path", return_value=None), \
                self.assertRaises(RuntimeError) as ctx:
            cf.load_model("nobody/nothing-xyz")
        self.assertIn("--allow-download", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
