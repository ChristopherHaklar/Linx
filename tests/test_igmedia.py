import io
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault("LINX_DATA_DIR", _tmp.name)

from linx import bot  # noqa: E402
from linx import igmedia  # noqa: E402
from linx.igmedia import EMBED_COLOR, IgMedia, parse_info, post_link  # noqa: E402
from linx.server_settings import ServerSettings  # noqa: E402
from linx.xmedia import Rendered  # noqa: E402

CDN = "https://scontent-sea5-1.cdninstagram.com/v/t51/"


def reel_info(**extra):
    return {
        "id": "CDUMkliABpa", "channel": "clippedinandfree", "uploader": "Alina Jäger",
        "description": "I definitely need a mountain lake close by", "like_count": 4131, "comment_count": 56,
        "timestamp": 1596218083, "http_headers": {"User-Agent": "yt-dlp"},
        "formats": [
            {"format_id": "dash-1a", "ext": "m4a", "url": CDN + "audio.m4a"},
            {"format_id": "dash-2v", "ext": "mp4", "url": CDN + "video-only.mp4"},
            {"format_id": "1", "ext": "mp4", "url": CDN + "whole-low.mp4"},
            {"format_id": "2", "ext": "mp4", "url": CDN + "whole-high.mp4"},
        ],
        **extra,
    }


def carousel_info(photos=4, videos=0):
    entries = [{"thumbnail": f"{CDN}{n}.jpg", "channel": "thegrio"} for n in range(photos)]
    entries += [{"formats": [{"format_id": "1", "ext": "mp4", "url": f"{CDN}v{n}.mp4"}]} for n in range(videos)]
    return {"_type": "playlist", "channel": "thegrio", "uploader": "theGrio", "description": "A new PAC",
            "like_count": 1594, "comment_count": 2011, "entries": entries}


def fake(info, sizes=None):
    """An IgMedia whose yt-dlp answers `info`, and whose downloads give `sizes[url]` bytes (100 by default)."""
    ig = IgMedia("kkinstagram.com")
    ig.download = AsyncMock(side_effect=lambda url, max_bytes, headers: (
        None if (n := (sizes or {}).get(url, 100)) is None or n > max_bytes else b"x" * n
    ))
    return ig, patch.object(igmedia, "extract", return_value=info)


class PostLinkTests(unittest.TestCase):
    def test_links(self):
        cases = {
            "https://kkinstagram.com/p/Df-OIYll1cj/": ("p", "Df-OIYll1cj"),
            "https://kkinstagram.com/reel/CDUMkliABpa": ("reel", "CDUMkliABpa"),
            "https://kkinstagram.com/reels/CDUMkliABpa/": ("reel", "CDUMkliABpa"),
            "https://kkinstagram.com/thegrio/p/Df-OIYll1cj/": ("p", "Df-OIYll1cj"),
            "https://www.instagram.com/tv/BkfuX9UB-eK/": ("tv", "BkfuX9UB-eK"),
            "https://kkinstagram.com/stories/someone/123/": None,
            "https://kkinstagram.com/someone/": None,
            "||https://kkinstagram.com/p/Df-OIYll1cj/||": None,  # spoilered
            "<https://kkinstagram.com/p/Df-OIYll1cj/>": None,  # posted without an embed
            "https://example.com/p/Df-OIYll1cj/": None,
        }
        for link, expected in cases.items():
            with self.subTest(link=link):
                self.assertEqual(post_link(link, "kkinstagram.com"), expected)


class ParseInfoTests(unittest.TestCase):
    def test_reel_uses_whole_mp4s_best_first(self):
        post = parse_info(reel_info(), "reel", "CDUMkliABpa")
        self.assertEqual(post.url, "https://www.instagram.com/reel/CDUMkliABpa/")
        self.assertEqual((post.handle, post.author_name, post.likes, post.comments), ("clippedinandfree", "Alina Jäger", 4131, 56))
        self.assertEqual([i.videos for i in post.items], [[CDN + "whole-high.mp4", CDN + "whole-low.mp4"]])

    def test_video_with_only_separate_streams(self):
        info = reel_info(formats=[{"format_id": "dash-2v", "ext": "mp4", "url": CDN + "v.mp4"}])
        self.assertIsNone(parse_info(info, "reel", "CDUMkliABpa"))

    def test_photo_at_display_size(self):
        full = CDN + "a.jpg?stp=dst-jpg_e35_tt6&oh=1"
        shown = CDN + "a.jpg?stp=dst-jpg_e35_p1080x1080_tt6&oh=2"
        square = CDN + "a.jpg?stp=c0.504.3024.3024a_dst-jpg_e35_s1080x1080_tt6&oh=3"
        entry = {"thumbnail": full, "thumbnails": [{"url": square}, {"url": shown}, {"url": full}]}
        self.assertEqual(parse_info({"entries": [entry]}, "p", "abcde").items[0].photo, shown)
        self.assertEqual(parse_info({"entries": [{"thumbnail": full}]}, "p", "abcde").items[0].photo, full)

    def test_carousel(self):
        post = parse_info(carousel_info(photos=2, videos=1), "p", "Df-OIYll1cj")
        self.assertEqual([(i.photo, i.videos) for i in post.items],
                         [(CDN + "0.jpg", []), (CDN + "1.jpg", []), (None, [CDN + "v0.mp4"])])


class RenderTests(unittest.IsolatedAsyncioTestCase):
    REEL = "https://kkinstagram.com/reel/CDUMkliABpa/"
    POST = "https://kkinstagram.com/p/Df-OIYll1cj/"

    async def test_reel_uploaded(self):
        ig, patched = fake(reel_info())
        with patched:
            rendered = await ig.render(self.REEL, 1000, 10, 10)
        self.assertEqual(rendered.link, "https://www.instagram.com/reel/CDUMkliABpa/")
        self.assertEqual([f.filename for f in rendered.files], ["ig-CDUMkliABpa-1.mp4"])
        [embed] = rendered.embeds
        self.assertEqual(embed.author.name, "Alina Jäger (@clippedinandfree)")
        self.assertEqual(embed.author.url, "https://www.instagram.com/clippedinandfree/")
        self.assertEqual(embed.description, "I definitely need a mountain lake close by")
        self.assertEqual(embed.footer.text, "Instagram   ❤️ 4.1K   💬 56")
        self.assertEqual(embed.color.value, EMBED_COLOR)
        self.assertEqual(rendered.kind, "video 1 KB")

    async def test_lower_quality_when_best_too_big(self):
        ig, patched = fake(reel_info(), {CDN + "whole-high.mp4": 5000})
        with patched:
            rendered = await ig.render(self.REEL, 1000, 10, 10)
        self.assertEqual(ig.download.await_args_list[-1].args[0], CDN + "whole-low.mp4")
        self.assertEqual(rendered.size, 100)

    async def test_all_photos_in_galleries_of_four(self):
        ig, patched = fake(carousel_info(photos=10))
        with patched:
            rendered = await ig.render(self.POST, 10_000, 10, 10)
        self.assertEqual([e.image.url for e in rendered.embeds],
                         [f"attachment://ig-Df-OIYll1cj-{n}.jpg" for n in range(1, 11)])
        url = "https://www.instagram.com/p/Df-OIYll1cj/"
        self.assertEqual([e.url for e in rendered.embeds], [url] * 4 + [url + "?img_index=5"] * 4 + [url + "?img_index=9"] * 2)
        self.assertEqual(rendered.embeds[0].description, "A new PAC")  # nothing left out
        self.assertEqual(rendered.kind, "10 photos 1 KB")

    async def test_photos_past_ten_link_to_instagram(self):
        ig, patched = fake(carousel_info(photos=12))
        with patched:
            rendered = await ig.render(self.POST, 10_000, 10, 10)
        self.assertEqual(len(rendered.embeds), 10)
        self.assertTrue(rendered.embeds[0].description.endswith(
            "\n\n[+2 more on Instagram](https://www.instagram.com/p/Df-OIYll1cj/)"))
        self.assertEqual(rendered.kind, "10 photos 1 KB, 2 more on Instagram")

    async def test_carousel_video_and_photos(self):
        ig, patched = fake(carousel_info(photos=1, videos=1))
        with patched:
            rendered = await ig.render(self.POST, 10_000, 10, 10)
        self.assertEqual([f.filename for f in rendered.files], ["ig-Df-OIYll1cj-1.jpg", "ig-Df-OIYll1cj-2.mp4"])
        self.assertEqual(rendered.embeds[0].image.url, "attachment://ig-Df-OIYll1cj-1.jpg")

    async def test_nothing_fits_posts_link(self):
        ig, patched = fake(reel_info(), {CDN + "whole-high.mp4": 5000, CDN + "whole-low.mp4": 5000})
        with patched, self.assertLogs("linx", "INFO") as logs:
            self.assertIsNone(await ig.render(self.REEL, 1000, 10, 10))
        self.assertIn("doesn't fit the 1 KB upload limit", logs.output[0])

    async def test_ytdlp_error_posts_link(self):
        ig = IgMedia("kkinstagram.com")
        error = Exception("ERROR: [Instagram] CDUMkliABpa: Requested content is not available, rate-limit reached or login required")
        with patch.object(igmedia, "extract", side_effect=error), self.assertLogs("linx", "INFO") as logs:
            self.assertIsNone(await ig.render(self.REEL, 1000, 10, 10))
        self.assertEqual(logs.output, [
            "INFO:linx:Instagram post CDUMkliABpa: yt-dlp failed ([Instagram] CDUMkliABpa: Requested content is not "
            "available, rate-limit reached or login required), posting the embed-fixer link"
        ])

    async def test_text_only_post(self):
        ig, patched = fake(carousel_info(photos=0))
        with patched:
            rendered = await ig.render(self.POST, 1000, 10, 10)
        self.assertEqual((rendered.files, rendered.kind), ([], "text"))


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    IG = "https://kkinstagram.com/reel/CDUMkliABpa/"
    CLEAN = "https://www.instagram.com/reel/CDUMkliABpa/"

    def setUp(self):
        typing = MagicMock()
        typing.__aenter__ = AsyncMock()
        typing.__aexit__ = AsyncMock(return_value=False)
        self.message = SimpleNamespace(
            id=99, reply=AsyncMock(return_value="reply"),
            guild=SimpleNamespace(me="me", filesize_limit=10_000, name="Server"),
            channel=SimpleNamespace(name="general", typing=lambda: typing,
                                    permissions_for=lambda me: SimpleNamespace(embed_links=True, attach_files=True)),
        )
        self.embed = discord.Embed(title="reel")
        self.file = discord.File(io.BytesIO(b"mp4"), filename="ig.mp4")
        self.igmedia = IgMedia("kkinstagram.com")
        self.igmedia.render = AsyncMock(return_value=Rendered(self.CLEAN, [self.embed], [self.file], 100, "video 1 KB"))
        self.bot = SimpleNamespace(xmedia=None, igmedia=self.igmedia)

    async def reply(self, links, **settings):
        await bot.reply_with_links(self.bot, self.message, links, ServerSettings(**settings))
        return self.message.reply.await_args

    async def test_instagram_post_becomes_embed(self):
        with self.assertLogs("linx", "INFO") as logs:
            call = await self.reply([self.IG])
        self.assertEqual(call.args, (f"<{self.CLEAN}>",))
        self.assertEqual((call.kwargs["embeds"], call.kwargs["files"]), ([self.embed], [self.file]))
        self.assertEqual(logs.output, ["INFO:linx:Replied to 99 in Server #general: Instagram embed for post CDUMkliABpa (video 1 KB)"])

    async def test_render_failure_posts_fixer_link(self):
        self.igmedia.render.return_value = None
        with self.assertLogs("linx", "INFO") as logs:
            call = await self.reply([self.IG])
        self.assertEqual(call.args, (self.IG,))
        self.assertEqual(logs.output, ["INFO:linx:Replied to 99 in Server #general: kkinstagram.com link"])

    async def test_plain_link_when_instagram_fixing_off(self):
        call = await self.reply([self.IG], fix_instagram_links=False)
        self.assertEqual(call.args, (self.IG,))
        self.igmedia.render.assert_not_called()


if __name__ == "__main__":
    unittest.main()
