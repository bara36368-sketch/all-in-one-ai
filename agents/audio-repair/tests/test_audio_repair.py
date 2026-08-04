import contextlib
import io
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import audio_repair

FAKE_TOOLS = {
    "ffmpeg": r"C:\bin\ffmpeg.exe",
    "sox": r"C:\bin\sox.exe",
    "rnnoise": None,
    "demucs": r"C:\bin\demucs.exe",
}


def _fake_which(name):
    return FAKE_TOOLS.get(name)


def _make_plan(mode="auto", noise_profile=None, duration=None, probe_fn=None):
    with mock.patch.object(audio_repair, "which", side_effect=_fake_which):
        return audio_repair.build_plan(
            r"C:\audio\take.wav", noise_profile=noise_profile, mode=mode,
            duration=duration, probe_fn=probe_fn)


class TestCheck(unittest.TestCase):
    def test_check_dict_with_injected_which(self):
        with mock.patch.object(audio_repair, "which", side_effect=_fake_which):
            tools = audio_repair.detect_tools()
        self.assertEqual(tools["ffmpeg"], r"C:\bin\ffmpeg.exe")
        self.assertEqual(tools["sox"], r"C:\bin\sox.exe")
        self.assertIsNone(tools["rnnoise"])
        self.assertEqual(tools["demucs"], r"C:\bin\demucs.exe")

    def test_check_all_missing(self):
        fake = {"ffmpeg": None, "sox": None, "rnnoise": None, "demucs": None}
        with mock.patch.object(audio_repair, "which", side_effect=fake.get):
            tools = audio_repair.detect_tools()
        self.assertEqual(tools, fake)

    def test_check_prints_found_and_missing(self):
        buf = io.StringIO()
        with mock.patch.object(audio_repair, "which", side_effect=_fake_which):
            with contextlib.redirect_stdout(buf):
                code = audio_repair.cmd_check(mock.Mock())
        out = buf.getvalue()
        self.assertIn("sox.exe", out)
        self.assertIn("rnnoise", out)
        self.assertIn("MISSING", out)
        self.assertEqual(code, 0)


class TestPlan(unittest.TestCase):
    def test_plan_stage_order_highpass_before_denoise(self):
        plan = _make_plan(duration=5.0)
        names = [st["name"] for st in plan["stages"]]
        self.assertLess(names.index("highpass"), names.index("rnnoise"))
        self.assertLess(names.index("highpass"), names.index("noise-sample"))

    def test_voice_mode_includes_demucs(self):
        plan = _make_plan(mode="voice", duration=5.0)
        names = [st["name"] for st in plan["stages"]]
        self.assertIn("demucs", names)
        self.assertEqual(names[-1], "demucs")

    def test_music_mode_excludes_demucs(self):
        plan = _make_plan(mode="music", duration=5.0)
        names = [st["name"] for st in plan["stages"]]
        self.assertNotIn("demucs", names)

    def test_plan_uses_noise_profile(self):
        plan = _make_plan(noise_profile=r"C:\audio\room.rnnn")
        names = [st["name"] for st in plan["stages"]]
        self.assertNotIn("noise-sample", names)
        self.assertIn("highpass", names)
        self.assertTrue(any("room.rnnn" in st["cmd"] for st in plan["stages"]))

    def test_plan_commands_contain_expected_flags(self):
        plan = _make_plan(mode="voice", duration=5.0)
        joined = "\n".join(st["cmd"] for st in plan["stages"])
        self.assertIn("highpass=f=80", joined)
        self.assertIn("acompressor", joined)
        self.assertIn("arnndn", joined)
        self.assertIn("--two-stems=vocals", joined)
        self.assertIn("-t 5.0", joined)

    def test_stages_have_human_explanations(self):
        plan = _make_plan(duration=5.0)
        for st in plan["stages"]:
            self.assertTrue(st["explain"])


class TestRepair(unittest.TestCase):
    def test_dry_run_runs_nothing(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            audio = Path(d) / "take.wav"
            audio.write_bytes(b"fakepcm")
            with mock.patch.object(audio_repair, "which", side_effect=_fake_which):
                code = audio_repair.repair_audio(
                    str(audio), dry_run=True, duration=5.0, run_fn=calls.append)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])

    def test_repair_missing_tool_returns_nonzero(self):
        fake = {"ffmpeg": None, "sox": None, "rnnoise": None, "demucs": None}
        with tempfile.TemporaryDirectory() as d:
            audio = Path(d) / "take.wav"
            audio.write_bytes(b"fakepcm")
            err = io.StringIO()
            with mock.patch.object(audio_repair, "which", side_effect=fake.get):
                with contextlib.redirect_stderr(err):
                    code = audio_repair.repair_audio(str(audio))
        self.assertNotEqual(code, 0)
        self.assertIn("ffmpeg is required", err.getvalue())

    def test_repair_executes_each_stage(self):
        calls = []

        def fake_exec(cmd):
            calls.append(cmd)
            return mock.Mock(returncode=0)

        with tempfile.TemporaryDirectory() as d:
            audio = Path(d) / "take.wav"
            audio.write_bytes(b"fakepcm")
            with mock.patch.object(audio_repair, "which", side_effect=_fake_which):
                code = audio_repair.repair_audio(
                    str(audio), duration=5.0, run_fn=fake_exec)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 4)


class TestProfile(unittest.TestCase):
    def test_profile_command_correctness(self):
        sox_cmd, ff_cmd = audio_repair.profile_commands(r"C:\audio\take.wav", 2.0, 5.0)
        self.assertIn("sox", sox_cmd)
        self.assertIn("trim 2.0 5.0", sox_cmd)
        self.assertIn("noiseprof", sox_cmd)
        self.assertIn("take_noise.prof", sox_cmd)
        self.assertIn("-ss 2.0", ff_cmd)
        self.assertIn("-t 5.0", ff_cmd)
        self.assertIn("highpass=f=200", ff_cmd)


class TestDuration(unittest.TestCase):
    def test_duration_fallback_when_no_ffprobe(self):
        fake = {"ffprobe": None}
        with mock.patch.object(audio_repair, "which", side_effect=fake.get):
            got = audio_repair.resolve_duration(r"C:\audio\take.wav")
        self.assertEqual(got, audio_repair.DEFAULT_NOISE_SECONDS)

    def test_duration_uses_injected_probe(self):
        got = audio_repair.resolve_duration(
            r"C:\audio\take.wav", probe_fn=lambda v: 123.5)
        self.assertEqual(got, 5.0)

    def test_duration_explicit_value_wins(self):
        got = audio_repair.resolve_duration(
            r"C:\audio\take.wav", duration=3.0, probe_fn=lambda v: 99.0)
        self.assertEqual(got, 3.0)

    def test_duration_capped_by_total_length(self):
        got = audio_repair.resolve_duration(
            r"C:\audio\take.wav", probe_fn=lambda v: 2.5)
        self.assertEqual(got, 2.5)


if __name__ == "__main__":
    unittest.main()
