import contextlib
import io
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import video_upscaler

FAKE_TOOLS = {
    "ffmpeg": r"C:\bin\ffmpeg.exe",
    "ffprobe": r"C:\bin\ffprobe.exe",
    "realesrgan-ncnn-vulkan": r"C:\bin\realesrgan.exe",
    "realesrgan": None,
    "waifu2x-ncnn-vulkan": None,
    "waifu2x": None,
    "waifu2x-caffe": None,
}


def _fake_which(name):
    return FAKE_TOOLS.get(name)


def _make_plan(w, h, target="4k", mode="fast", **kw):
    with mock.patch.object(video_upscaler, "which", side_effect=_fake_which):
        return video_upscaler.build_plan(
            r"C:\videos\clip.mp4", target=target, mode=mode,
            probe_fn=lambda v: (w, h), **kw)


class TestCheck(unittest.TestCase):
    def test_check_reports_found_and_missing(self):
        with mock.patch.object(video_upscaler, "which", side_effect=_fake_which):
            tools = video_upscaler.detect_tools()
        self.assertEqual(tools["ffmpeg"], r"C:\bin\ffmpeg.exe")
        self.assertEqual(tools["ffprobe"], r"C:\bin\ffprobe.exe")
        self.assertEqual(tools["upscaler"], "realesrgan-ncnn-vulkan")

    def test_check_all_missing(self):
        fake = {"ffmpeg": None, "ffprobe": None,
                "realesrgan-ncnn-vulkan": None, "realesrgan": None,
                "waifu2x-ncnn-vulkan": None, "waifu2x": None,
                "waifu2x-caffe": None}
        with mock.patch.object(video_upscaler, "which", side_effect=fake.get):
            tools = video_upscaler.detect_tools()
        self.assertIsNone(tools["ffmpeg"])
        self.assertIsNone(tools["upscaler"])

    def test_check_prints_found_and_missing(self):
        fake = {"ffmpeg": r"C:\bin\ffmpeg.exe", "ffprobe": None,
                "realesrgan-ncnn-vulkan": None, "realesrgan": None,
                "waifu2x-ncnn-vulkan": None, "waifu2x": None,
                "waifu2x-caffe": None}
        buf = io.StringIO()
        with mock.patch.object(video_upscaler, "which", side_effect=fake.get):
            with contextlib.redirect_stdout(buf):
                code = video_upscaler.cmd_check(mock.Mock())
        out = buf.getvalue()
        self.assertIn("ffmpeg.exe", out)
        self.assertIn("MISSING", out)
        self.assertEqual(code, 1)


class TestPlan(unittest.TestCase):
    def test_plan_with_injected_fake_ffprobe(self):
        plan = _make_plan(854, 480)
        self.assertEqual(plan["source"]["width"], 854)
        self.assertEqual(plan["source"]["height"], 480)
        self.assertEqual(plan["source"]["via"], "ffprobe")
        self.assertEqual(plan["target"]["width"], 3840)
        self.assertEqual(plan["target"]["height"], 2160)
        self.assertEqual(plan["target"]["name"], "4k")
        self.assertEqual(plan["upscaler"], "realesrgan-ncnn-vulkan")
        self.assertEqual(len(plan["stages"]), 3)

    def test_fallback_to_width_height_when_ffprobe_missing(self):
        fake = {"ffmpeg": r"C:\bin\ffmpeg.exe", "ffprobe": None,
                "realesrgan-ncnn-vulkan": None, "realesrgan": None,
                "waifu2x-ncnn-vulkan": None, "waifu2x": None,
                "waifu2x-caffe": None}
        with mock.patch.object(video_upscaler, "which", side_effect=fake.get):
            plan = video_upscaler.build_plan(
                r"C:\videos\clip.mp4", target="4k", width=1920, height=1080,
                probe_fn=lambda v: None)
        self.assertEqual(plan["source"]["width"], 1920)
        self.assertEqual(plan["source"]["height"], 1080)
        self.assertIn("fallback", plan["source"]["via"])

    def test_scale_factor_math_480p_to_4k(self):
        plan = _make_plan(854, 480)
        self.assertAlmostEqual(plan["scale_y"], 4.5, places=3)
        self.assertAlmostEqual(plan["scale_x"], 3840 / 854, places=3)

    def test_command_strings_contain_expected_flags_fast(self):
        plan = _make_plan(1280, 720)
        joined = "\n".join(plan["commands"])
        self.assertIn("ffmpeg -y -i", joined)
        self.assertIn("-vsync 0", joined)
        self.assertIn("-s 4", joined)
        self.assertIn("libx265", joined)
        self.assertIn("-crf 26", joined)
        self.assertIn("-preset veryfast", joined)
        self.assertIn("scale=3840:2160:flags=lanczos", joined)
        self.assertIn("unsharp", joined)

    def test_command_strings_quality_mode(self):
        plan = _make_plan(1920, 1080, mode="quality")
        joined = "\n".join(plan["commands"])
        self.assertIn("-crf 18", joined)
        self.assertIn("-preset slow", joined)

    def test_no_upscaler_fallback_single_command(self):
        fake = {"ffmpeg": r"C:\bin\ffmpeg.exe", "ffprobe": r"C:\bin\ffprobe.exe",
                "realesrgan-ncnn-vulkan": None, "realesrgan": None,
                "waifu2x-ncnn-vulkan": None, "waifu2x": None,
                "waifu2x-caffe": None}
        with mock.patch.object(video_upscaler, "which", side_effect=fake.get):
            plan = video_upscaler.build_plan(
                r"C:\videos\clip.mp4", target="4k", probe_fn=lambda v: (1280, 720))
        self.assertEqual(len(plan["stages"]), 1)
        self.assertIsNone(plan["upscaler"])
        self.assertIn("lanczos", plan["commands"][0])

    def test_quoting_paths_with_spaces(self):
        plan = _make_plan(854, 480)
        quoted = shlex.quote(r"C:\videos\clip.mp4")
        self.assertIn(quoted, plan["commands"][0])
        self.assertIn("frame_%06d.png", "\n".join(plan["commands"]))


class TestProbe(unittest.TestCase):
    def test_probe_parses_ffprobe_output(self):
        class FakeProc:
            returncode = 0
            stdout = "854x480\n"

        with mock.patch.object(video_upscaler, "which", side_effect=_fake_which):
            with mock.patch.object(video_upscaler, "run_probe", return_value=FakeProc()):
                res = video_upscaler._probe_ffprobe(r"C:\videos\clip.mp4")
        self.assertEqual(res, (854, 480))

    def test_probe_returns_none_when_ffprobe_missing(self):
        fake = {"ffmpeg": r"C:\bin\ffmpeg.exe", "ffprobe": None}
        with mock.patch.object(video_upscaler, "which", side_effect=fake.get):
            self.assertIsNone(video_upscaler._probe_ffprobe(r"C:\videos\clip.mp4"))


class TestRun(unittest.TestCase):
    def test_run_missing_tool_returns_nonzero_and_message(self):
        fake = {"ffmpeg": None, "ffprobe": None}
        with tempfile.TemporaryDirectory() as d:
            video = Path(d) / "clip.mp4"
            video.write_bytes(b"fakemovie")
            err = io.StringIO()
            with mock.patch.object(video_upscaler, "which", side_effect=fake.get):
                with contextlib.redirect_stderr(err):
                    code = video_upscaler.run_video(str(video))
        self.assertNotEqual(code, 0)
        self.assertIn("ffmpeg is required", err.getvalue())

    def test_run_unknown_source_returns_nonzero(self):
        fake = {"ffmpeg": r"C:\bin\ffmpeg.exe", "ffprobe": None}
        with tempfile.TemporaryDirectory() as d:
            video = Path(d) / "clip.mp4"
            video.write_bytes(b"fakemovie")
            err = io.StringIO()
            with mock.patch.object(video_upscaler, "which", side_effect=fake.get):
                with contextlib.redirect_stderr(err):
                    code = video_upscaler.run_video(str(video))
        self.assertNotEqual(code, 0)
        self.assertIn("cannot determine source resolution", err.getvalue())

    def test_run_executes_all_stages(self):
        calls = []

        def fake_exec(cmd):
            calls.append(cmd)
            return mock.Mock(returncode=0)

        with tempfile.TemporaryDirectory() as d:
            video = Path(d) / "clip.mp4"
            video.write_bytes(b"fakemovie")
            with mock.patch.object(video_upscaler, "which", side_effect=_fake_which):
                code = video_upscaler.run_video(
                    str(video), probe_fn=lambda v: (1280, 720), exec_fn=fake_exec)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 3)


class TestBatch(unittest.TestCase):
    def test_batch_lists_temp_dir_videos(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("a.mp4", "b.mov", "c.mp3", "d.txt"):
                (Path(d) / name).write_bytes(b"x")
            (Path(d) / "sub").mkdir()
            (Path(d) / "sub" / "nested.webm").write_bytes(b"x")
            names = [p.name for p in video_upscaler.list_videos(d)]
        self.assertEqual(names, ["a.mp4", "b.mov"])


if __name__ == "__main__":
    unittest.main()
