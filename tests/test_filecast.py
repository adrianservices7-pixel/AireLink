import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from airelink.filecast import command, describe, plans, subtitles

FILM = {
    "streams": [
        {
            "codec_type": "video",
            "width": 1920,
            "height": 1080,
            "avg_frame_rate": "24000/1001",
        },
        {"codec_type": "audio"},
    ],
    "format": {"duration": "60.0"},
}


class Films(unittest.TestCase):
    def test_describe(self):
        info = describe(FILM)
        self.assertEqual(info["fps"], Fraction(24000, 1001))
        self.assertTrue(info["audio"])
        self.assertFalse(info["hdr"])

    def test_silent_photo_gets_silence_and_duration(self):
        info = describe(FILM, photo=True)
        cmd = command(
            "a.jpg", info, (1280, 720), ("cpu", "libx264", False), False, (1, 2)
        )
        self.assertIn("anullsrc=r=44100:cl=stereo", cmd)
        self.assertEqual(info["duration"], 10)

    def test_captions_never_use_gpu_frames(self):
        info = describe(FILM)
        self.assertNotIn("gpu", [p[0] for p in plans(info, True, "h264_qsv")])
        self.assertEqual(plans(info, False, "h264_nvenc")[0][0], "gpu")

    def test_legacy_spanish_subtitles(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            tempfile.TemporaryDirectory() as out,
        ):
            film = Path(folder) / "f.mp4"
            film.with_suffix(".srt").write_bytes("¿Qué pasó?".encode("cp1252"))
            self.assertTrue(subtitles(film, out))
            text = (Path(out) / "captions.srt").read_text(encoding="utf-8")
            self.assertEqual(text, "¿Qué pasó?")


if __name__ == "__main__":
    unittest.main()
