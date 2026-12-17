import unittest
from unittest.mock import patch

from linx import healthcheck
from linx import igmedia
from linx.healthcheck import Fetched, check, check_ffmpeg, check_instagram_reader, failed_run_report, gives_preview

TAGGED = '<html><head><meta property="og:title" content="jack (@jack)" /></head></html>'
EMPTY_TAGS = '<html><head><meta property="og:image" content="" /></head></html>'


class GivesPreviewTests(unittest.TestCase):
    def test_previews(self):
        self.assertTrue(gives_preview(Fetched(200, "text/html", TAGGED)))
        self.assertTrue(gives_preview(Fetched(200, "image/jpeg", "")))
        self.assertTrue(gives_preview(Fetched(200, "video/mp4", "")))

    def test_no_preview(self):
        self.assertFalse(gives_preview(Fetched(404, "text/html", TAGGED)))
        self.assertFalse(gives_preview(Fetched(200, "text/html", EMPTY_TAGS)))
        self.assertFalse(gives_preview(Fetched(200, "text/html", "<html></html>")))
        self.assertFalse(gives_preview(Fetched(200, "application/json", "")))


class CheckTests(unittest.TestCase):
    def check_with(self, pages):
        with patch.object(healthcheck, "fetch", side_effect=lambda url: pages[url]):
            return check("Instagram", "https://instagram.com/p/a/", "https://fixer.example/p/a/")

    def test_working_fixer(self):
        self.assertIsNone(self.check_with({"https://fixer.example/p/a/": Fetched(200, "image/jpeg", "")}))

    def test_dead_fixer_is_blamed(self):
        problem = self.check_with({"https://fixer.example/p/a/": Fetched(404, "", ""),
                                   "https://instagram.com/p/a/": Fetched(200, "text/html", TAGGED)})
        self.assertIn("fixer site may be down", problem)

    def test_deleted_sample_is_blamed(self):
        problem = self.check_with({"https://fixer.example/p/a/": Fetched(404, "", ""),
                                   "https://instagram.com/p/a/": Fetched(404, "", "")})
        self.assertIn("sample post", problem)



PHOTO_INFO = {"entries": [{"thumbnail": "https://scontent.cdninstagram.com/a.jpg"}], "channel": "thegrio"}
REEL_INFO = {"channel": "instagram", "formats": [{"format_id": "1", "ext": "mp4", "url": "https://scontent.cdninstagram.com/v.mp4"}]}
POST = "https://www.instagram.com/p/Df-OIYll1cj/"
REEL = "https://www.instagram.com/reel/Chunk8-jurw/"


class InstagramReaderTests(unittest.TestCase):
    def reader(self, sample, video, info=None, error=None, sample_page=Fetched(200, "text/html", TAGGED)):
        extract = patch.object(igmedia, "extract", return_value=info, side_effect=error)
        with extract, patch.object(healthcheck, "fetch", return_value=sample_page):
            return check_instagram_reader(sample, video)

    def test_reads_post_and_reel(self):
        self.assertIsNone(self.reader(POST, False, PHOTO_INFO))
        self.assertIsNone(self.reader(REEL, True, REEL_INFO))

    def test_blocked(self):
        problem = self.reader(POST, False, error=Exception("ERROR: [Instagram] Df-OIYll1cj: rate-limit reached or login required"))
        self.assertIn("can't read", problem)
        self.assertIn("rate-limit reached or login required", problem)
        self.assertIn("rebuild the image", problem)

    def test_deleted_sample_is_blamed(self):
        problem = self.reader(POST, False, error=Exception("ERROR: not found"), sample_page=Fetched(404, "", ""))
        self.assertIn("sample post", problem)

    def test_reel_without_whole_mp4(self):
        dash_only = {"formats": [{"format_id": "dash-1v", "ext": "mp4", "url": "https://scontent.cdninstagram.com/v.mp4"}]}
        self.assertIn("found no whole MP4 for the reel", self.reader(REEL, True, dash_only))

    def test_no_ytdlp(self):
        with patch.object(igmedia, "yt_dlp", None):
            self.assertIn("isn't installed", check_instagram_reader(POST, False))


class FfmpegTests(unittest.TestCase):
    def test_missing(self):
        with patch.object(healthcheck.shutil, "which", return_value=None):
            self.assertIn("ffmpeg is missing", check_ffmpeg())
        with patch.object(healthcheck.shutil, "which", return_value="/usr/bin/ffmpeg"):
            self.assertIsNone(check_ffmpeg())



class FailedRunTests(unittest.TestCase):
    def report(self, state, lines):
        answers = {"docker": state, "journalctl": lines}
        with patch.object(healthcheck, "output", side_effect=lambda command: answers[command[0]]):
            return failed_run_report()

    def test_container_down(self):
        report = self.report("exited", "Error response from daemon: container linx is not running")
        self.assertEqual(report[0], "Container `linx` is exited.")
        self.assertIn("container linx is not running", report[1])

    def test_container_gone(self):
        self.assertEqual(self.report("Error: No such object: linx", "")[0], "Container `linx` doesn't exist.")


if __name__ == "__main__":
    unittest.main()
