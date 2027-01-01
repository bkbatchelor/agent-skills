"""Tests for scripts/video.sh. Full Kokoro + Playwright rendering is not covered here."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "video.sh"
RECOLOR_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "recolor_logo.py"
LOCK_FILE = os.environ.get("SKILL_VIDEO_LOCK", "/tmp/ffmpeg.lock")


class VideoScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def run_script(self, *args, **env):
        env = {**os.environ, "SKILL_VIDEO_DIR": str(self.base), **env}
        return subprocess.run([str(SCRIPT), *args], env=env, capture_output=True, text=True)

    def new(self, *args):
        result = self.run_script("new", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return Path(result.stdout.strip())

    def test_new_fills_name_and_url_and_never_reuses_a_folder(self):
        first = self.new("my-skill", "github.com/example/repo")
        (first / "script.md").write_text("edited")
        second = self.new("my-skill")
        third = self.new("my-skill")
        self.assertEqual(
            [p.parent.name for p in (first, second, third)],
            ["my-skill", "my-skill-v2", "my-skill-v3"],
        )
        self.assertEqual((first / "script.md").read_text(), "edited")
        scenes = (first / "scenes.html").read_text()
        self.assertNotIn("SKILL-NAME", scenes)
        self.assertIn("github.com/example/repo", scenes)
        self.assertTrue((second / "theme.css").is_file())
        self.assertTrue((second / "assets" / "logo.png").is_file())

    def test_new_rejects_unsafe_names(self):
        for name in ("../escape", "a|b", "Upper", ""):
            self.assertNotEqual(self.run_script("new", name).returncode, 0, name)
        self.assertEqual(list(self.base.iterdir()), [])

    def test_estimate_counts_words_and_duration(self):
        folder = self.new("my-skill", "github.com/example/repo")
        result = self.run_script("estimate", str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Total:", result.stdout)
        self.assertIn("words", result.stdout)

    def test_render_refuses_placeholders(self):
        result = self.run_script("render", str(self.new("my-skill")))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("placeholders", result.stderr)

    def test_audio_refuses_placeholders(self):
        result = self.run_script("audio", str(self.new("my-skill")))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("placeholders", result.stderr)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("magick"), "needs ffmpeg and magick")
    def test_sheet_and_shrink(self):
        folder = self.new("my-skill")
        subprocess.run(
            [
                "flock",
                LOCK_FILE,
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=d=3:s=320x180",
                "-f",
                "lavfi",
                "-i",
                "sine=d=3",
                "-shortest",
                str(folder / "out" / "video.mp4"),
            ],
            check=True,
        )
        for command in ("sheet", "shrink", "shrink"):
            result = self.run_script(command, str(folder))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(Path(result.stdout.strip()).is_file())
        self.assertTrue((folder / "out" / "intro-github.prev-1.mp4").is_file())
        too_big = self.run_script("shrink", str(folder), SKILL_VIDEO_MAX_BYTES="10")
        self.assertNotEqual(too_big.returncode, 0)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("magick"), "needs ffmpeg and magick")
    def test_logo_badge_keeps_plain_render_and_audio(self):
        folder = self.new("my-skill")
        plain = folder / "out" / "video.mp4"
        subprocess.run(
            [
                "flock",
                LOCK_FILE,
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=640x360:d=2",
                "-f",
                "lavfi",
                "-i",
                "sine=d=2",
                "-shortest",
                str(plain),
            ],
            check=True,
        )
        before = plain.read_bytes()
        self.assertEqual(self.run_script("shrink", str(folder)).returncode, 0)
        result = self.run_script("default-logo", str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(plain.read_bytes(), before)
        names = [Path(line).name for line in result.stdout.split()]
        self.assertEqual(names, ["video-logo.mp4", "intro-github-logo.mp4"])
        self.assertNotIn("WARN", result.stderr)
        for name in names:
            out = folder / "out" / name
            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name,height",
                    "-of",
                    "csv=p=0",
                    str(out),
                ],
                capture_output=True,
                text=True,
            ).stdout
            self.assertIn("360", probe)
            self.assertIn("aac", probe)
            frame = subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-i",
                    str(out),
                    "-frames:v",
                    "1",
                    "-vf",
                    "crop=2:2:608:328",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "gray",
                    "-",
                ],
                capture_output=True,
            ).stdout
            self.assertGreater(frame[0], 10, "badge pixels should be on the lower right, not black")
        self.assertNotEqual(self.run_script("logo", str(folder), "missing.png").returncode, 0)
        self.assertNotEqual(self.run_script("logo", str(folder)).returncode, 0)
        own = self.base / "own.png"
        shutil.copy(SCRIPT.parents[1] / "references" / "template" / "logo.png", own)
        self.assertEqual(self.run_script("logo", str(folder), str(own)).returncode, 0)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("magick"), "needs ffmpeg and magick")
    def test_logo_warns_when_corner_is_busy(self):
        folder = self.new("my-skill")
        subprocess.run(
            [
                "flock",
                LOCK_FILE,
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=d=2:s=640x360",
                str(folder / "out" / "video.mp4"),
            ],
            check=True,
        )
        result = self.run_script("default-logo", str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("WARN: the badge corner is busy", result.stderr)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")
    def test_verify_gates_pass_and_catch_failures(self):
        folder = self.new("my-skill")
        out = folder / "out"
        subprocess.run(
            [
                "flock",
                LOCK_FILE,
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x0f172a:s=1920x1080:r=30:d=2",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=2",
                "-af",
                "volume=6dB,aformat=channel_layouts=stereo",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-r",
                "30",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-shortest",
                str(out / "video.mp4"),
            ],
            check=True,
        )
        (out / "video.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nClean caption.\n", encoding="utf-8")
        (out / "video.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nClean caption.\n", encoding="utf-8")
        shutil.copy(SCRIPT.parents[1] / "references" / "template" / "logo.png", out / "sheet.png")

        ok = self.run_script("verify", str(folder), "--min-duration", "1", "--max-duration", "10")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("ALL VERIFICATION GATES PASSED", ok.stdout)

        # Raw marker syntax in SRT must fail.
        (out / "video.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nHello [#bad] world.\n", encoding="utf-8")
        bad_marker = self.run_script("verify", str(folder), "--min-duration", "1", "--max-duration", "10")
        self.assertNotEqual(bad_marker.returncode, 0)
        self.assertIn("raw marker syntax", bad_marker.stderr)

        # Raw {display|spoken} syntax in VTT must fail.
        (out / "video.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nClean.\n", encoding="utf-8")
        (out / "video.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nUse {QA|Q-A}.\n", encoding="utf-8")
        bad_spoken = self.run_script("verify", str(folder), "--min-duration", "1", "--max-duration", "10")
        self.assertNotEqual(bad_spoken.returncode, 0)
        self.assertIn("{display|spoken}", bad_spoken.stderr)

        # Missing artifact must fail.
        (out / "sheet.png").unlink()
        missing = self.run_script("verify", str(folder), "--min-duration", "1", "--max-duration", "10")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("missing artifact", missing.stderr)

    def test_recolor_logo_preserves_alpha_and_remaps_hues(self):
        runtime_py = Path(os.environ.get("SKILL_VIDEO_RUNTIME", str(Path.home() / ".cache" / "skill-intro-video"))) / ".venv" / "bin" / "python"
        py = str(runtime_py) if runtime_py.is_file() else "python3"
        probe = subprocess.run([py, "-c", "import numpy, PIL"], capture_output=True)
        if probe.returncode != 0:
            self.skipTest("needs numpy and Pillow")
        src = SCRIPT.parents[1] / "references" / "template" / "logo.png"
        dst = self.base / "recolored.png"
        res = subprocess.run([py, str(RECOLOR_SCRIPT), str(src), str(dst)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(dst.is_file())
        check = subprocess.run(
            [
                py,
                "-c",
                f"from PIL import Image; import numpy as np; "
                f"a = np.asarray(Image.open({str(src)!r}).convert('RGBA')); "
                f"b = np.asarray(Image.open({str(dst)!r}).convert('RGBA')); "
                f"assert a.shape == b.shape; "
                f"assert np.array_equal(a[..., 3], b[..., 3]), 'alpha changed'; "
                f"assert not np.array_equal(a[..., :3], b[..., :3]), 'rgb unchanged'",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(check.returncode, 0, check.stderr)


if __name__ == "__main__":
    unittest.main()
