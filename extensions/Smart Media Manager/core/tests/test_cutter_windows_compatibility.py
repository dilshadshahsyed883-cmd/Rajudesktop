"""Regression tests for Windows-compatible Smart Media Manager cutter exports."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from smart_media_manager.cutter_queue import (
    cut_source,
    probe_video_stream,
    windows_fast_copy_compatible,
)


class WindowsCompatibilityUnitTests(unittest.TestCase):
    def test_fast_copy_is_limited_to_h264_8bit_420(self):
        self.assertTrue(windows_fast_copy_compatible({
            "codec_name": "h264", "pix_fmt": "yuv420p",
        }))
        self.assertTrue(windows_fast_copy_compatible({
            "codec_name": "h264", "pix_fmt": "yuvj420p",
        }))
        for stream in (
            {"codec_name": "av1", "pix_fmt": "yuv420p"},
            {"codec_name": "hevc", "pix_fmt": "yuv420p"},
            {"codec_name": "vp9", "pix_fmt": "yuv420p"},
            {"codec_name": "h264", "pix_fmt": "yuv420p10le"},
            {"codec_name": "h264", "pix_fmt": "yuv422p"},
            {"codec_name": "mpeg4", "pix_fmt": "yuv420p"},
        ):
            with self.subTest(stream=stream):
                self.assertFalse(windows_fast_copy_compatible(stream))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "FFmpeg and FFprobe are required for real-media integration tests")
class WindowsCompatibilityMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ffmpeg = shutil.which("ffmpeg")
        cls.ffprobe = shutil.which("ffprobe")
        encoders = subprocess.run(
            [cls.ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True, text=True, check=True, timeout=30,
        ).stdout
        cls.has_av1_encoder = "libaom-av1" in encoders

    def _make_source(self, folder: Path, codec: str) -> Path:
        source = folder / f"source-{codec}.mp4"
        command = [
            self.ffmpeg, "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24",
            "-t", "2", "-an",
        ]
        if codec == "av1":
            command += ["-c:v", "libaom-av1", "-cpu-used", "8",
                        "-crf", "35", "-b:v", "0"]
        else:
            command += ["-c:v", "libx264", "-preset", "ultrafast",
                        "-g", "24", "-keyint_min", "24", "-sc_threshold", "0"]
        command += ["-pix_fmt", "yuv420p", str(source)]
        subprocess.run(command, capture_output=True, text=True, check=True, timeout=120)
        return source

    def _run_cut(self, folder: Path, source: Path, keyword: str):
        output = folder / f"out-{keyword.replace(' ', '-')}"
        job = {
            "id": keyword.replace(" ", "") + "123456",
            "source": str(source),
            "kind": "Local",
            "keyword": keyword,
            "duration": "1",
            "quality": "720p",
            "output": str(output),
            "output_layout": "shared",
            "status": "Queued",
            "progress": 0,
            "attempt": 0,
        }
        events = []
        with tempfile.TemporaryDirectory(prefix="smm-localappdata-") as local:
            old = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = local
            try:
                result = cut_source(job, source, threading.Event(),
                                    lambda *event: events.append(event))
            finally:
                if old is None:
                    os.environ.pop("LOCALAPPDATA", None)
                else:
                    os.environ["LOCALAPPDATA"] = old
        return output, result, events

    def _stream_info(self, path: Path):
        result = subprocess.run(
            [self.ffprobe, "-v", "error", "-show_entries",
             "stream=codec_name,pix_fmt,codec_type,width,height",
             "-of", "json", str(path)],
            capture_output=True, text=True, check=True, timeout=30,
        )
        return json.loads(result.stdout)["streams"]

    def test_av1_source_is_transcoded_to_silent_h264_for_windows(self):
        if not self.has_av1_encoder:
            self.skipTest("This FFmpeg build has no libaom-av1 encoder")
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            source = self._make_source(folder, "av1")
            self.assertEqual(probe_video_stream(source)["codec_name"], "av1")
            output, result, events = self._run_cut(folder, source, "AV1 conversion")
            self.assertEqual(result[0], 2)
            self.assertTrue(any("Converting AV1" in event[2] for event in events))
            clips = sorted(output.glob("*.mp4"))
            self.assertEqual(len(clips), 2)
            for clip in clips:
                streams = self._stream_info(clip)
                video = next(s for s in streams if s["codec_type"] == "video")
                self.assertEqual(video["codec_name"], "h264")
                self.assertEqual(video["pix_fmt"], "yuv420p")
                self.assertEqual((video["width"], video["height"]), (320, 180))
                self.assertFalse(any(s["codec_type"] == "audio" for s in streams))

    def test_compatible_h264_source_stays_on_fast_copy_path(self):
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            source = self._make_source(folder, "h264")
            self.assertTrue(windows_fast_copy_compatible(probe_video_stream(source)))
            output, result, events = self._run_cut(folder, source, "H264 copy")
            self.assertEqual(result[0], 2)
            self.assertTrue(any("Fast Copy" in event[2] for event in events))
            clips = sorted(output.glob("*.mp4"))
            self.assertEqual(len(clips), 2)
            for clip in clips:
                video = next(s for s in self._stream_info(clip)
                             if s["codec_type"] == "video")
                self.assertEqual(video["codec_name"], "h264")
                self.assertEqual(video["pix_fmt"], "yuv420p")


if __name__ == "__main__":
    unittest.main()
