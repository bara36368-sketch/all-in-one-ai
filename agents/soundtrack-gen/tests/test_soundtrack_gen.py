import contextlib
import io
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from soundtrack_gen import (
    build_sfx,
    cmd_cue,
    cmd_plan,
    cmd_prompts,
    cmd_render,
    find_overlaps,
    kb_entry,
    load_cue,
    parse_scenes_csv,
    parse_scenes_flag,
    plan_cards,
    prompts_suno,
    prompts_txt,
    tone_loop_commands,
    write_cue,
)


def capture(func, *args, **kwargs):
    buf = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        code = func(*args, **kwargs)
    return code, buf.getvalue(), err.getvalue()


class TestCueParse(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_parse_scenes_flag(self):
        scenes = parse_scenes_flag("intro:0-10:epic,menu:10-30:calm")
        self.assertEqual(len(scenes), 2)
        self.assertEqual(scenes[0]["name"], "intro")
        self.assertEqual(scenes[0]["start"], 0.0)
        self.assertEqual(scenes[0]["end"], 10.0)
        self.assertEqual(scenes[0]["mood"], "epic")

    def test_parse_scenes_csv_with_header(self):
        path = Path(self.dir) / "scenes.csv"
        path.write_text("name,start,end,mood\nintro,0,10,epic\nmenu,10,30,calm\n", encoding="utf-8")
        scenes = parse_scenes_csv(path)
        self.assertEqual(len(scenes), 2)
        self.assertEqual(scenes[1]["mood"], "calm")

    def test_overlap_detection(self):
        scenes = parse_scenes_flag("a:0-10:epic,b:5-15:calm,c:15-20:calm")
        pairs = find_overlaps(scenes)
        self.assertEqual(pairs, [("a", "b")])

    def test_adjacent_scenes_no_overlap(self):
        scenes = parse_scenes_flag("a:0-10:epic,b:10-20:calm")
        self.assertEqual(find_overlaps(scenes), [])

    def test_empty_cue_errors(self):
        self.assertEqual(parse_scenes_flag(""), [])
        with self.assertRaises(SystemExit):
            cmd_cue(Namespace(scenes="", file=None, out_dir=self.dir))

    def test_load_empty_cue_errors(self):
        path = Path(self.dir) / "empty.json"
        path.write_text('{"scenes": []}', encoding="utf-8")
        with self.assertRaises(ValueError):
            load_cue(path)

    def test_cue_writes_json(self):
        args = Namespace(scenes="intro:0-10:epic", file=None, out_dir=self.dir)
        code, out, err = capture(cmd_cue, args)
        self.assertEqual(code, 0)
        self.assertIn("wrote", out)
        data = json.loads((Path(self.dir) / "cue.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["scenes"]), 1)

    def test_cue_warns_on_overlap(self):
        args = Namespace(scenes="a:0-10:epic,b:5-15:calm", file=None, out_dir=self.dir)
        code, out, err = capture(cmd_cue, args)
        self.assertIn("[warn]", err)


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cue_path = write_cue(parse_scenes_flag("intro:0-10:epic,menu:10-30:calm"), self.dir)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_kb_mood_bpm_mapping(self):
        self.assertEqual(kb_entry("epic")["bpm"], (120, 140))
        self.assertEqual(kb_entry("calm")["bpm"], (60, 80))
        self.assertEqual(kb_entry("tension")["bpm"], (90, 110))
        self.assertEqual(kb_entry("happy")["bpm"], (110, 130))
        self.assertEqual(kb_entry("sad")["bpm"], (70, 90))
        self.assertEqual(kb_entry("action")["bpm"], (140, 170))

    def test_plan_card_fields(self):
        cue = load_cue(self.cue_path)
        cards = plan_cards(cue)
        first = cards[0]
        self.assertEqual(first["mood"], "epic")
        self.assertEqual(first["bpm"], (120, 140))
        self.assertIn("brass", first["palette"])
        self.assertIn("prompt", first)
        self.assertTrue(first["sfx"])

    def test_plan_output_contains_bpm_palette_prompt(self):
        code, out, err = capture(cmd_plan, Namespace(cue=str(self.cue_path)))
        self.assertIn("bpm:", out)
        self.assertIn("palette:", out)
        self.assertIn("prompt:", out)
        self.assertIn("120-140", out)

    def test_unknown_mood_falls_back(self):
        cue = {"scenes": [{"name": "x", "start": 0, "end": 5, "mood": "spooky"}]}
        cards = plan_cards(cue)
        self.assertEqual(cards[0]["bpm"], (100, 120))

    def test_sfx_per_scene(self):
        cue = load_cue(self.cue_path)
        cards = plan_cards(cue)
        self.assertIn("whooshes", cards[0]["sfx"])
        self.assertIn("rain", cards[1]["sfx"])


class TestPrompts(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cue_path = write_cue(parse_scenes_flag("intro:0-10:epic,menu:10-30:calm"), self.dir)
        self.cards = plan_cards(load_cue(self.cue_path))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_suno_params_exact_keys(self):
        params = prompts_suno(self.cards)
        for item in params:
            self.assertEqual(set(item.keys()), {"prompt", "style", "bpm", "duration", "instrumental"})
            self.assertTrue(item["instrumental"])
        self.assertEqual(params[0]["bpm"], 130)

    def test_prompts_txt_contains_prompt_and_sfx(self):
        text = prompts_txt(self.cards)
        self.assertIn("intro", text)
        self.assertIn("SFX:", text)

    def test_prompts_cmd_suno_format(self):
        code, out, err = capture(cmd_prompts, Namespace(cue=str(self.cue_path), format="suno-params"))
        parsed = json.loads(out)
        self.assertEqual(parsed[0]["bpm"], 130)


class TestRender(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cue_path = write_cue(parse_scenes_flag("intro:0-10:epic"), self.dir)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_tone_loop_contains_sox_synth(self):
        cue = load_cue(self.cue_path)
        commands = tone_loop_commands(cue["scenes"])
        self.assertTrue(commands)
        self.assertIn("sox -n", commands[0])
        self.assertIn("synth", commands[0])

    def test_render_fallback_without_tools(self):
        args = Namespace(cue=str(self.cue_path), tool_checker=lambda: (False, False))
        code, out, err = capture(cmd_render, args)
        self.assertIn("use Suno/Udio", out)

    def test_render_commands_with_tools(self):
        args = Namespace(cue=str(self.cue_path), tool_checker=lambda: (True, True))
        code, out, err = capture(cmd_render, args)
        self.assertIn("sox -n", out)


if __name__ == "__main__":
    unittest.main()
