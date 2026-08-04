import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import local_dubbing as ld

VALID_SRT = """\
1
00:00:01,000 --> 00:00:03,500
Hello world

2
00:00:03,600 --> 00:00:06,000
Second line
still going

3
00:00:06,100 --> 00:00:08,000
Third cue
"""

OVERLAP_SRT = """\
1
00:00:01,000 --> 00:00:04,000
First

2
00:00:03,000 --> 00:00:05,000
Second overlaps
"""


def _boom():
    raise RuntimeError("build_router exploded")


def run_cli(args):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ld.main(args)
    return code, out.getvalue(), err.getvalue()


def run_plan(args):
    orig = ld.build_router
    ld.build_router = _boom
    try:
        return run_cli(args)
    finally:
        ld.build_router = orig


class TestSrtParser(unittest.TestCase):
    def test_parse_valid_count(self):
        cues = ld.parse_srt(VALID_SRT)
        self.assertEqual(len(cues), 3)

    def test_parse_first_cue_timings(self):
        cues = ld.parse_srt(VALID_SRT)
        self.assertEqual(cues[0]["index"], 1)
        self.assertEqual(cues[0]["start"], 1000)
        self.assertEqual(cues[0]["end"], 3500)

    def test_parse_multiline_text(self):
        cues = ld.parse_srt(VALID_SRT)
        self.assertEqual(cues[1]["text"], "Second line\nstill going")

    def test_parse_crlf(self):
        cues = ld.parse_srt(VALID_SRT.replace("\n", "\r\n"))
        self.assertEqual(len(cues), 3)
        self.assertEqual(cues[0]["end"], 3500)

    def test_parse_empty(self):
        self.assertEqual(ld.parse_srt(""), [])
        self.assertEqual(ld.parse_srt("junk\n\nnot a cue\n"), [])


class TestOverlap(unittest.TestCase):
    def test_find_overlaps(self):
        cues = ld.parse_srt(OVERLAP_SRT)
        self.assertEqual(len(cues), 2)
        self.assertEqual(len(ld.find_overlaps(cues)), 1)

    def test_no_overlap_on_valid(self):
        self.assertEqual(ld.find_overlaps(ld.parse_srt(VALID_SRT)), [])


class TestCheck(unittest.TestCase):
    def test_check_injected_which(self):
        tools = ld.detect(which_fn=lambda n: "C:/bin/" + n if n in ("ffmpeg", "whisper") else None)
        self.assertEqual(tools["ffmpeg"], "C:/bin/ffmpeg")
        self.assertEqual(tools["whisper"], "C:/bin/whisper")
        self.assertIsNone(tools["tts"])

    def test_check_tts_pick(self):
        tools = ld.detect(which_fn=lambda n: "C:/bin/piper.exe" if n == "piper" else None)
        self.assertEqual(tools["tts"], "C:/bin/piper.exe")
        self.assertIsNone(tools["ffmpeg"])

    def test_check_missing_everything(self):
        tools = ld.detect(which_fn=lambda n: None)
        self.assertIsNone(tools["ffmpeg"])
        self.assertIsNone(tools["whisper"])
        self.assertIsNone(tools["tts"])


class TestPlan(unittest.TestCase):
    def test_plan_prints_steps(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_plan(["plan", "C:/vids/clip.mp4", "--target-lang", "id",
                                       "--out-dir", d])
            self.assertEqual(code, 0)
            self.assertIn("whisper", out)
            self.assertIn("ffmpeg", out)
            self.assertIn("piper", out)

    def test_plan_writes_placeholder_srt_on_llm_failure(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run_plan(["plan", "C:/vids/clip.mp4", "--target-lang", "id",
                                       "--out-dir", d])
            self.assertEqual(code, 0)
            self.assertIn("manual translation", err)
            srt = Path(d) / "clip.id.srt"
            self.assertTrue(srt.exists())
            self.assertIn("manual translation", srt.read_text(encoding="utf-8"))

    def test_plan_default_out_dir(self):
        with tempfile.TemporaryDirectory() as d:
            steps = ld.build_plan("C:/vids/clip.mp4", "ja", None, d)
            self.assertEqual(steps["srt"].name, "clip.ja.srt")


class TestRun(unittest.TestCase):
    def test_run_missing_whisper_clear_error(self):
        orig = ld.detect
        ld.detect = lambda which_fn=None: {
            "ffmpeg": None, "whisper": None, "piper": None,
            "espeak-ng": None, "espeak": None, "gtts": None, "tts": None}
        try:
            with tempfile.TemporaryDirectory() as d:
                code, out, err = run_cli(["run", "C:/vids/clip.mp4", "--out-dir", d])
                self.assertNotEqual(code, 0)
                self.assertIn("whisper", err)
        finally:
            ld.detect = orig

    def test_tts_command_shapes(self):
        self.assertIn("piper", ld.tts_command("piper", "hi", None, "en", "a.wav"))
        self.assertIn("-v", ld.tts_command("espeak-ng", "hi", None, "ms", "a.wav"))
        self.assertIn("gtts-cli", ld.tts_command("gtts", "hi", None, "en", "a.mp3"))


class TestSrtTime(unittest.TestCase):
    def test_srt_time_counts_cues(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sample.srt"
            p.write_text(VALID_SRT, encoding="utf-8")
            code, out, err = run_cli(["srt-time", str(p)])
            self.assertEqual(code, 0)
            self.assertIn("3 subtitle cue", out)
            self.assertIn("no overlaps", out)

    def test_srt_time_reports_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.srt"
            p.write_text(OVERLAP_SRT, encoding="utf-8")
            code, out, err = run_cli(["srt-time", str(p)])
            self.assertEqual(code, 0)
            self.assertIn("overlapping", out)


if __name__ == "__main__":
    unittest.main()
