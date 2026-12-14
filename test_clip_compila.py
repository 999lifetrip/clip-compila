"""Integration test using local synthetic clips, without a media download."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CLI = [sys.executable, Path(__file__).with_name("clip_compila.py")]
FFMPEG = ["ffmpeg", "-hide_banner", "-v", "error", "-nostdin"]
HAS_FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


def probe(path):
    text = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path,
    ], text=True, encoding="utf-8")
    return json.loads(text)


def digest(path):
    return hashlib.sha256(path.read_bytes()).digest()


@unittest.skipUnless(HAS_FFMPEG, "FFmpeg e ffprobe precisam estar no PATH")
class ClipCompilationTest(unittest.TestCase):
    def test_mixed_clips_keep_duration_and_handle_the_size_limit(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "vídeos com espaço e '"
            root.mkdir()
            portrait = root / "vertical.mp4"
            landscape = root / "horizontal.webm"
            subprocess.run([
                *FFMPEG, "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=4",
                "-f", "lavfi", "-i", "sine=frequency=550:sample_rate=44100:duration=2.5",
                "-c:v", "libx264", "-threads", "2", "-c:a", "aac", portrait,
            ], check=True)
            subprocess.run([
                *FFMPEG, "-f", "lavfi", "-i", "testsrc2=size=800x450:rate=25:duration=4",
                "-c:v", "libvpx-vp9", "-threads", "2", "-an", landscape,
            ], check=True)
            originals = [digest(portrait), digest(landscape)]

            output = root / "compilação.mp4"
            subprocess.run([
                *CLI, "compilar", output, portrait, landscape, "--height", "720",
            ], check=True)
            result = probe(output)
            self.assertAlmostEqual(float(result["format"]["duration"]), 8.0, delta=0.10)
            video, audio = result["streams"]
            self.assertEqual((video["width"], video["height"], video["codec_name"]), (1280, 720, "h264"))
            self.assertEqual((audio["codec_name"], audio["channels"], audio["sample_rate"]), ("aac", 2, "48000"))

            cover = root / "capa.jpg"
            subprocess.run([*CLI, "miniatura", output, "--second", "3", "-o", cover], check=True)
            image = probe(cover)["streams"][0]
            self.assertEqual((image["width"], image["height"]), (1280, 720))

            limited = root / "reduzido.mp4"
            max_mb = 1.2
            self.assertGreater(output.stat().st_size, int(max_mb * 1e6))
            subprocess.run([
                *CLI, "compilar", limited, portrait, landscape, "--height", "720",
                "--max-mb", str(max_mb),
            ], check=True)
            self.assertLessEqual(limited.stat().st_size, int(max_mb * 1e6))
            self.assertAlmostEqual(float(probe(limited)["format"]["duration"]), 8.0, delta=0.10)

            existing = digest(output)
            collision = subprocess.run([
                *CLI, "compilar", output, portrait, "--height", "720",
            ], capture_output=True)
            self.assertEqual(collision.returncode, 1)
            self.assertEqual(digest(output), existing)

            infeasible = root / "inviável.mp4"
            failure = subprocess.run([
                *CLI, "compilar", infeasible, portrait, "--height", "720", "--max-mb", "0.01",
            ], capture_output=True)
            self.assertEqual(failure.returncode, 1)
            self.assertFalse(infeasible.exists())
            self.assertEqual([digest(portrait), digest(landscape)], originals)
            self.assertEqual(list(root.glob(".clip-compila-*")), [])


if __name__ == "__main__":
    unittest.main()

