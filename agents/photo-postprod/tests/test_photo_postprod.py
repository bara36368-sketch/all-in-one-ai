import contextlib
import io
import os
import struct
import tempfile
import unittest
import zlib
from argparse import Namespace
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from photo_postprod import (
    adjacent_diff,
    album_map,
    blur_proxy,
    blur_score,
    cmd_album,
    cmd_cull,
    cmd_preset,
    cull_plan,
    cull_report,
    decode_png,
    exact_dupes,
    gather_stats,
    near_pairs,
    name_similarity,
    recommended_edits,
    scan_files,
)


def png_bytes(width, height, rows, ftype=0):
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    raw = b"".join(bytes([ftype]) + bytes(row) for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def write_png(directory, name, rows, ftype=0):
    path = Path(directory) / name
    height = len(rows)
    width = len(rows[0])
    path.write_bytes(png_bytes(width, height, rows, ftype=ftype))
    return path


def make_flat_png(directory, name, width=4, height=4, value=127):
    return write_png(directory, name, [bytes([value] * width) for _ in range(height)], ftype=0)


def capture(func, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = func(*args, **kwargs)
    return code, buf.getvalue()


class TestDedupe(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_md5_finds_exact_dupes(self):
        data = os.urandom(1024)
        a = Path(self.dir) / "a.png"
        b = Path(self.dir) / "b.png"
        c = Path(self.dir) / "c.png"
        a.write_bytes(data)
        b.write_bytes(data)
        c.write_bytes(b"\x00" * 1024)
        groups = exact_dupes([a, b, c])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(next(iter(groups.values()))), 2)

    def test_size_bucket_near_dupe(self):
        a = Path(self.dir) / "img1.jpg"
        b = Path(self.dir) / "img2.jpg"
        a.write_bytes(b"A" * 100)
        b.write_bytes(b"B" * 100)
        pairs = near_pairs([a, b])
        self.assertEqual(len(pairs), 1)
        self.assertEqual(set(pairs[0]), {a, b})

    def test_name_similarity_low_for_distinct_names(self):
        a = Path(self.dir) / "holiday_beach_001.jpg"
        b = Path(self.dir) / "portfolio_scan_9.png"
        self.assertLess(name_similarity(a, b), 0.8)

    def test_cull_keep_n(self):
        files = [make_flat_png(self.dir, "dup{0}.png".format(i)) for i in range(3)]
        kept, dupes, _, _ = cull_plan(files, keep=2)
        self.assertEqual(len(kept), 2)
        self.assertEqual(len(dupes), 1)
        kept, dupes, _, _ = cull_plan(files, keep=0)
        self.assertEqual(len(dupes), 2)


class TestBlur(unittest.TestCase):
    def test_adjacent_diff_math(self):
        self.assertEqual(adjacent_diff(b"\x01\x03\x02"), 1.5)

    def test_blur_proxy_flat_vs_noisy(self):
        flat = [b"\x7f" * 10, b"\x7f" * 10]
        noisy = [bytes(range(8)) for _ in range(4)]
        self.assertEqual(blur_proxy(flat), 0.0)
        self.assertGreater(blur_proxy(noisy), blur_proxy(flat))

    def test_blur_proxy_empty(self):
        self.assertEqual(blur_proxy([]), 0.0)


class TestPngDecoder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_decode_filter0(self):
        rows = [bytes([10, 20, 30]), bytes([40, 50, 60]), bytes([70, 80, 90])]
        path = write_png(self.dir, "f0.png", rows, ftype=0)
        self.assertEqual(decode_png(path), rows)

    def test_decode_filter1_sub(self):
        original = [bytes([10, 20, 30])]
        sub_encoded = [bytes([10, 10, 10])]
        path = write_png(self.dir, "f1.png", sub_encoded, ftype=1)
        self.assertEqual(decode_png(path), original)

    def test_skip_other_filter_gracefully(self):
        path = write_png(self.dir, "f3.png", [bytes([1, 2, 3])], ftype=3)
        rows = decode_png(path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]), 3)


class TestCull(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_cull_report_counts(self):
        files = [make_flat_png(self.dir, "one.png")]
        files.append(write_png(self.dir, "one_copy.png", [bytes([127, 127, 127, 127])] * 4, ftype=0))
        kept, dupes, exact, near = cull_plan(files)
        report = cull_report(files, kept, dupes, exact, near)
        self.assertIn("kept: 1", report)
        self.assertIn("duplicates: 1", report)
        self.assertIn("blurry:", report)

    def test_move_dupes_moves_files(self):
        src = tempfile.mkdtemp()
        dest = tempfile.mkdtemp()
        try:
            files = [make_flat_png(src, "shot1.png"), make_flat_png(src, "shot2.png")]
            args = Namespace(dir=src, keep=0, move_dupes=dest, sim_threshold=0.8)
            capture(cmd_cull, args)
            remaining = scan_files(src)
            moved = scan_files(dest)
            self.assertEqual(len(remaining), 1)
            self.assertEqual(len(moved), 1)
        finally:
            import shutil
            shutil.rmtree(src, ignore_errors=True)
            shutil.rmtree(dest, ignore_errors=True)


class TestAlbum(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_grouping_date_month_folder(self):
        files = [make_flat_png(self.dir, "a.png"), make_flat_png(self.dir, "b.png")]
        os.utime(files[0], (946684800, 946684800))
        os.utime(files[1], (978307200, 978307200))
        by_date = album_map(files, "date")
        self.assertEqual(list(by_date.keys()), ["2000-01-01", "2001-01-01"])
        by_month = album_map(files, "month")
        self.assertEqual(list(by_month.keys()), ["2000-01", "2001-01"])
        by_folder = album_map(files, "folder")
        self.assertEqual(list(by_folder.keys()), [os.path.basename(self.dir)])

    def test_album_apply_copies(self):
        files = [make_flat_png(self.dir, "a.png"), make_flat_png(self.dir, "b.png")]
        os.utime(files[0], (946684800, 946684800))
        os.utime(files[1], (978307200, 978307200))
        args = Namespace(dir=self.dir, by="date", apply=True)
        capture(cmd_album, args)
        self.assertTrue((Path(self.dir) / "2000-01-01" / "a.png").exists())
        self.assertTrue((Path(self.dir) / "2001-01-01" / "b.png").exists())


class TestPreset(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_preset_table_shape(self):
        path = make_flat_png(self.dir, "dark.png", value=40)
        rec = recommended_edits(path)
        self.assertEqual(set(rec.keys()), {"file", "exposure", "contrast", "white_balance"})
        self.assertGreater(rec["exposure"], "+0.0")
        self.assertEqual(rec["contrast"], "-10")

    def test_preset_apply_emits_magick_when_detected(self):
        make_flat_png(self.dir, "shot.png", value=80)
        args = Namespace(dir=self.dir, apply=True, json=False, magick_checker=lambda: True)
        _, out = capture(cmd_preset, args)
        self.assertIn("magick convert", out)

    def test_preset_apply_skips_when_not_detected(self):
        make_flat_png(self.dir, "shot.png", value=80)
        args = Namespace(dir=self.dir, apply=True, json=False, magick_checker=lambda: False)
        _, out = capture(cmd_preset, args)
        self.assertNotIn('magick convert "', out)
        self.assertIn("ImageMagick not detected", out)


class TestJpegAndStats(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_jpeg_estimate_fallback(self):
        path = Path(self.dir) / "photo.jpg"
        path.write_bytes(b"\xff\xd8" + b"\x00" * 2048)
        score, label = blur_score(path)
        self.assertEqual(label, "estimate")
        self.assertTrue(0.0 <= score <= 1.0)

    def test_stats_numbers(self):
        png = make_flat_png(self.dir, "one.png")
        jpg = Path(self.dir) / "two.jpg"
        jpg.write_bytes(b"\xff\xd8" + b"\x00" * 1024)
        stats = gather_stats([png, jpg])
        self.assertEqual(stats["files"], 2)
        self.assertEqual(stats["counts"], {".jpg": 1, ".png": 1})
        self.assertGreater(stats["total_mb"], 0.0)
        self.assertEqual(stats["dupes"], 0)
        self.assertTrue(0.0 <= stats["avg_blur"] <= 1.0)


if __name__ == "__main__":
    unittest.main()
