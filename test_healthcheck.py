import unittest
from unittest.mock import patch

import healthcheck
from healthcheck import Fetched, check, gives_preview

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


if __name__ == "__main__":
    unittest.main()
