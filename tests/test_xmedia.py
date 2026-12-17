import io
import os
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault("LINX_DATA_DIR", _tmp.name)

from linx import bot  # noqa: E402
from linx.server_settings import ServerSettings  # noqa: E402
from linx import xmedia  # noqa: E402
from linx.xmedia import (  # noqa: E402
    CONTEXT_COLOR, EMBED_COLOR, Post, Rendered, XMedia, build_embeds, mp4_to_gif, parse_post, parse_status, post_id, short_number,
)

GIF_MP4 = "https://video.twimg.com/tweet_video/HZpUnldbcAAkQdf.mp4"


def api_answer(media_all=(), sensitive=False, code=200):
    return {
        "code": code,
        "message": "OK",
        "status": {
            "type": "status",
            "url": "https://x.com/someone/status/2133131447443566986",
            "id": "2133131447443566986",
            "text": "\nThis has to be best gif i encountered",
            "author": {
                "screen_name": "someone", "name": "Some One", "url": "https://x.com/someone",
                "avatar_url": "https://pbs.twimg.com/profile_images/1/a_200x200.jpg",
            },
            "replies": 48, "reposts": 765, "likes": 23505,
            "created_timestamp": 1797413143,
            "possibly_sensitive": sensitive,
            "media": {"all": list(media_all)},
        },
    }


GIF = {
    "type": "gif", "url": GIF_MP4,
    "formats": [{"url": GIF_MP4, "bitrate": 0, "container": "mp4", "codec": "h264"}],
}
VIDEO = {
    "type": "video", "url": "https://video.twimg.com/ext_tw_video/1/vid/720.mp4",
    "formats": [
        {"url": "https://video.twimg.com/x.m3u8", "container": "m3u8"},
        {"url": "https://video.twimg.com/ext_tw_video/1/vid/360.mp4", "bitrate": 832000, "container": "mp4"},
        {"url": "https://video.twimg.com/ext_tw_video/1/vid/720.mp4", "bitrate": 2176000, "container": "mp4"},
    ],
}


def photo(n):
    return {"type": "photo", "url": f"https://pbs.twimg.com/media/{n}.jpg"}


def status(id_, handle, text="post", media=(), quote=None, **extra):
    return {
        "id": id_, "text": text, "author": {"screen_name": handle, "name": handle.title()},
        "media": {"all": list(media)}, **({"quote": quote} if quote else {}), **extra,
    }


def answer(status_):
    return {"code": 200, "status": status_}


def fake_api(*statuses):
    """An XMedia whose API knows these posts, keyed by ID."""
    posts = {s["id"]: s for s in statuses}
    xm = XMedia()
    xm.fetch_post = AsyncMock(side_effect=lambda id_, lenient=False: (
        parse_post(answer(posts[id_]), lenient) if id_ in posts else None
    ))
    xm.download = AsyncMock(return_value=b"x" * 100)
    return xm


class PostIdTests(unittest.TestCase):
    def test_plain_fixvx_post_links(self):
        self.assertEqual(post_id("https://fixvx.com/someone/status/2133131447443566986"), "2133131447443566986")
        self.assertEqual(post_id("https://fixvx.com/i/web/status/123456"), "123456")
        self.assertEqual(post_id("https://fixvx.com/someone/status/123456/photo/1"), "123456")

    def test_other_links_ignored(self):
        for link in (
            "||https://fixvx.com/someone/status/123456||",  # spoilered: keep fixvx so the spoiler stays
            "<https://fixvx.com/someone/status/123456>",  # posted without an embed
            "https://x.com/someone/status/123456",
            "https://fixvx.com/someone",
            "https://example.com/someone/status/123456",
        ):
            self.assertIsNone(post_id(link), link)


class ParsePostTests(unittest.TestCase):
    def test_gif(self):
        post = parse_post(api_answer([GIF]))
        self.assertEqual(post.text, "This has to be best gif i encountered")
        self.assertEqual(post.author_handle, "someone")
        self.assertEqual([v.urls for v in post.videos], [[GIF_MP4]])
        self.assertEqual(post.photos, [])

    def test_post_link_is_clean(self):
        answer = api_answer()
        answer["status"]["url"] = "https://x.com/someone/status/2133131447443566986?s=20&t=abc"
        self.assertEqual(parse_post(answer).url, "https://x.com/someone/status/2133131447443566986")

    def test_post_link_without_handle(self):
        answer = api_answer()
        answer["status"]["author"] = {}
        self.assertEqual(parse_post(answer).url, "https://x.com/i/status/2133131447443566986")

    def test_post_without_id(self):
        answer = api_answer()
        del answer["status"]["id"]
        self.assertIsNone(parse_post(answer))

    def test_video_formats_best_mp4_first(self):
        post = parse_post(api_answer([VIDEO]))
        self.assertEqual(post.videos[0].urls, [
            "https://video.twimg.com/ext_tw_video/1/vid/720.mp4",
            "https://video.twimg.com/ext_tw_video/1/vid/360.mp4",
        ])

    def test_photos(self):
        self.assertEqual(len(parse_post(api_answer([photo(1), photo(2)])).photos), 2)

    def test_unknown_media_left_to_fixvx(self):
        self.assertIsNone(parse_post(api_answer([{"type": "broadcast", "url": "x"}])))
        self.assertIsNone(parse_post(api_answer([{"type": "video", "url": "https://v/x.m3u8", "formats": []}])))

    def test_errors(self):
        self.assertIsNone(parse_post({"code": 404, "message": "NOT_FOUND"}))
        self.assertIsNone(parse_post(api_answer(code=401)))
        self.assertIsNone(parse_post([]))


class EmbedTests(unittest.TestCase):
    def test_text_post(self):
        [embed] = build_embeds(parse_post(api_answer()))
        self.assertEqual(embed.author.name, "Some One (@someone)")
        self.assertEqual(embed.url, "https://x.com/someone/status/2133131447443566986")
        self.assertIn("23.5K", embed.footer.text)
        self.assertIsNone(embed.image.url)

    def test_photos_make_a_gallery(self):
        embeds = build_embeds(parse_post(api_answer([photo(n) for n in range(4)])))
        self.assertEqual(len(embeds), 4)
        self.assertEqual({e.url for e in embeds}, {"https://x.com/someone/status/2133131447443566986"})
        self.assertEqual([e.image.url for e in embeds], [f"https://pbs.twimg.com/media/{n}.jpg" for n in range(4)])

    def test_long_text_cut(self):
        data = api_answer()
        data["status"]["text"] = "a" * 5000
        self.assertEqual(len(build_embeds(parse_post(data))[0].description), 4096)

    def test_short_number(self):
        self.assertEqual([short_number(n) for n in (5, 1000, 23505, 1_250_000)], ["5", "1K", "23.5K", "1.2M"])


class TranslationTests(unittest.TestCase):
    def test_translated_text_and_note(self):
        post = parse_status(status("1", "ales", "Já prostě", translation={
            "text": "I just", "source_lang": "cs", "target_lang": "en"}))
        self.assertEqual((post.text, post.translated_from), ("I just", "cs"))
        [embed] = build_embeds(post)
        self.assertEqual(embed.description, "I just")
        self.assertTrue(embed.footer.text.startswith("Translated from Czech  •  💬"))

    def test_same_language_not_translated(self):
        post = parse_status(status("1", "a", "hi", translation={"text": "hi!", "source_lang": "en", "target_lang": "en"}))
        self.assertEqual((post.text, post.translated_from), ("hi", None))
        self.assertFalse(build_embeds(post)[0].footer.text.startswith("Translated"))


class QuoteTests(unittest.TestCase):
    def test_quote_shown_under_the_text(self):
        post = parse_status(status("1", "emma", "gotchu", quote=status("2", "frogan", "can somebody\ngive me the tldr")))
        self.assertEqual(post.quote_id, "2")
        [embed] = build_embeds(post)
        self.assertEqual(embed.description, "gotchu\n\n> **[Frogan (@frogan)](https://x.com/frogan/status/2)**\n"
                                            "> can somebody\n> give me the tldr")

    def test_quote_media_used_when_post_has_none(self):
        post = parse_status(status("1", "ales", quote=status("2", "sam", media=[photo(1)])))
        self.assertEqual(build_embeds(post)[0].image.url, "https://pbs.twimg.com/media/1.jpg")

    def test_own_media_wins(self):
        post = parse_status(status("1", "emma", media=[photo(1)], quote=status("2", "sam", media=[photo(2)])))
        self.assertEqual(build_embeds(post)[0].image.url, "https://pbs.twimg.com/media/1.jpg")

    def test_sensitive_quote_media_hidden(self):
        post = parse_status(status("1", "a", quote=status("2", "b", media=[photo(1)], possibly_sensitive=True)))
        self.assertIsNone(build_embeds(post)[0].image.url)

    def test_quote_with_unshowable_media_keeps_text(self):
        post = parse_status(status("1", "a", quote=status("2", "b", "live now", media=[{"type": "broadcast"}])))
        self.assertEqual((post.quote.text, post.quote.photos, post.quote.videos), ("live now", [], []))


class QuoteRenderTests(unittest.IsolatedAsyncioTestCase):
    LINK = "https://fixvx.com/ales/status/11"

    async def test_quoted_post_gets_its_own_card_above(self):
        xm = fake_api(status("11", "ales", "střechy", quote={"id": "12"}), status("12", "sam", "roofs", media=[VIDEO]))
        rendered = await xm.render(self.LINK, 1000)
        quote, linked = rendered.embeds
        self.assertEqual([f.filename for f in rendered.files], ["x-12-1.mp4"])
        self.assertIn("media from the quoted post", rendered.kind)
        self.assertIn("1 post of context", rendered.kind)
        self.assertEqual(linked.description, "*Quoting [@sam](https://x.com/sam/status/12)*\nstřechy")
        # The video is already uploaded, so the quote's card doesn't show it again.
        self.assertEqual((quote.description, quote.image.url), ("roofs", None))

    async def test_quote_inside_card_without_context(self):
        xm = fake_api(status("11", "ales", quote={"id": "12"}), status("12", "sam", "roofs", media=[VIDEO]))
        rendered = await xm.render(self.LINK, 1000, context=False)
        self.assertEqual(len(rendered.embeds), 1)
        self.assertIn("> roofs", rendered.embeds[0].description)

    async def test_embedded_quote_used_when_its_fetch_fails(self):
        xm = fake_api(status("11", "a", quote=status("12", "b", "from the first answer")))
        rendered = await xm.render(self.LINK, 1000, context=False)
        self.assertIn("> from the first answer", rendered.embeds[0].description)

    async def test_reply_says_what_it_answers(self):
        xm = fake_api(status("11", "tao", "@eloise @bob not the same", replying_to={"screen_name": "eloise", "status": "10"}))
        rendered = await xm.render(self.LINK, 1000)
        self.assertIn("replies to post 10", rendered.kind)
        self.assertEqual(rendered.embeds[-1].description,
                         "*Replying to [@eloise](https://x.com/eloise/status/10)*\nnot the same")
        self.assertEqual(rendered.more, "10")  # post 10 couldn't be fetched: link to it instead


def reply_to(id_):
    return {"replying_to": {"screen_name": f"u{id_}", "status": id_}}


class ContextTests(unittest.IsolatedAsyncioTestCase):
    LINK = "https://fixvx.com/kb/status/1"

    async def render(self, statuses, **kwargs):
        with patch.object(xmedia, "post_id", lambda link: "1"):  # short IDs keep the expected text readable
            rendered = await fake_api(*statuses).render(self.LINK, 1000, **kwargs)
        return rendered, [e.author.name.split(" ")[0] for e in rendered.embeds if e.author.name]

    async def test_like_x_oldest_first(self):
        # Knowing Better quotes alex, who quotes Tao Lin's reply to eloïse. Read top to bottom, every card
        # answers the one above it, and the linked post (Knowing Better) comes last.
        posts = [status("1", "kb", "cotton gin", quote={"id": "2"}), status("2", "alex", quote={"id": "3"}),
                 status("3", "tao", **reply_to("4")), status("4", "eloise")]
        rendered, names = await self.render(posts)
        self.assertEqual(names, ["Eloise", "Tao", "Alex", "Kb"])
        self.assertEqual([e.description.split("\n")[0] for e in rendered.embeds], [
            "post",
            "*Replying to [@u4](https://x.com/u4/status/4)*",
            "*Quoting [@tao](https://x.com/tao/status/3)*",
            "*Quoting [@alex](https://x.com/alex/status/2)*",
        ])
        self.assertIsNone(rendered.more)

    async def test_linked_post_highlighted(self):
        posts = [status("1", "kb", quote={"id": "2"}), status("2", "alex")]
        rendered, _ = await self.render(posts)
        self.assertEqual([e.color.value for e in rendered.embeds], [CONTEXT_COLOR, EMBED_COLOR])

    async def test_own_parents_right_above_linked_post(self):
        posts = [status("1", "c", **reply_to("2"), quote={"id": "9"}), status("2", "b", **reply_to("3")),
                 status("3", "a"), status("9", "q")]
        self.assertEqual((await self.render(posts))[1], ["Q", "A", "B", "C"])

    async def test_long_quote_chain(self):
        chain = [status(str(n), f"u{n}", quote={"id": str(n + 1)}) for n in range(1, 5)] + [status("5", "u5")]
        self.assertEqual((await self.render(chain))[1], ["U5", "U4", "U3", "U2", "U1"])

    async def test_short_room_keeps_nearest(self):
        chain = [status(str(n), f"u{n}", quote={"id": str(n + 1)}) for n in range(1, 5)] + [status("5", "u5")]
        rendered, names = await self.render(chain, max_embeds=3)
        self.assertEqual((names, rendered.more), (["U3", "U2", "U1"], "4"))
        self.assertIn("more on X from post 4", rendered.kind)

    async def test_parents_capped_per_post(self):
        posts = [status(str(n), f"u{n}", **reply_to(str(n + 1))) for n in range(1, 7)] + [status("7", "u7")]
        rendered, names = await self.render(posts)
        self.assertEqual((names, rendered.more), (["U4", "U3", "U2", "U1"], "5"))

    async def test_context_card_links_video(self):
        posts = [status("1", "a", quote={"id": "2"}), status("2", "b", quote={"id": "3"}),
                 status("3", "c", "clip", media=[dict(VIDEO, thumbnail_url="https://pbs.twimg.com/t.jpg")])]
        rendered, _ = await self.render(posts)
        self.assertEqual(rendered.embeds[0].description, "clip\n\n[▶ Video on X](https://x.com/c/status/3)")
        self.assertEqual(rendered.embeds[0].image.url, "https://pbs.twimg.com/t.jpg")
        self.assertEqual(rendered.files, [])  # only the linked post's own media is uploaded

    async def test_context_card_shows_all_photos(self):
        posts = [status("1", "kb", **reply_to("2")), status("2", "alex", media=[photo(n) for n in range(3)])]
        rendered, _ = await self.render(posts)
        *gallery, linked = rendered.embeds
        self.assertEqual([e.image.url for e in gallery], [f"https://pbs.twimg.com/media/{n}.jpg" for n in range(3)])
        self.assertEqual({e.url for e in gallery}, {"https://x.com/alex/status/2"})  # one gallery in Discord
        self.assertNotIn("more photo", gallery[0].description)
        self.assertEqual(linked.author.name, "Kb (@kb)")

    async def test_photos_past_four_link_to_x(self):
        posts = [status("1", "kb", **reply_to("2")), status("2", "alex", media=[photo(n) for n in range(5)])]
        rendered, _ = await self.render(posts)
        self.assertEqual(len(rendered.embeds), 5)
        self.assertIn("[+1 more photo on X](https://x.com/alex/status/2)", rendered.embeds[0].description)

    async def test_quoted_photos_shown_once(self):
        # The linked post has no photos of its own, so its card shows the quoted post's; the quote's card doesn't repeat them.
        posts = [status("1", "kb", quote={"id": "2"}), status("2", "alex", media=[photo(n) for n in range(3)])]
        rendered, names = await self.render(posts)
        self.assertEqual(names, ["Alex", "Kb"])
        self.assertEqual([e.image.url is not None for e in rendered.embeds], [False, True, True, True])

    async def test_photos_count_against_the_card_limit(self):
        # Two photos need two cards; with room for one, the post is left for X.
        posts = [status("1", "kb", **reply_to("2")), status("2", "b", media=[photo(1), photo(2)])]
        rendered, names = await self.render(posts, max_embeds=2)
        self.assertEqual((names, rendered.more), (["Kb"], "2"))

    async def test_no_context_when_asked(self):
        posts = [status("1", "kb", **reply_to("2"), quote={"id": "3"}), status("2", "b"), status("3", "q")]
        rendered, names = await self.render(posts, context=False)
        self.assertEqual((names, rendered.more), (["Kb"], None))


class RenderTests(unittest.IsolatedAsyncioTestCase):
    LINK = "https://fixvx.com/someone/status/2133131447443566986"

    def xmedia(self, answer, files):
        xm = XMedia()
        xm.fetch_post = AsyncMock(return_value=parse_post(answer) if answer else None)
        xm.download = AsyncMock(side_effect=lambda url, max_bytes: (
            files.get(url) if files.get(url) is not None and len(files[url]) <= max_bytes else None
        ))
        return xm

    async def test_gif_shown_as_gif_in_embed(self):
        with patch("linx.xmedia.mp4_to_gif", AsyncMock(return_value=b"G" * 300)):
            rendered = await self.xmedia(api_answer([GIF]), {GIF_MP4: b"x" * 100}).render(self.LINK, 1000)
        self.assertEqual(len(rendered.embeds), 1)
        self.assertEqual([f.filename for f in rendered.files], ["x-2133131447443566986-1.gif"])
        self.assertEqual(rendered.embeds[0].image.url, "attachment://x-2133131447443566986-1.gif")
        self.assertEqual(rendered.size, 300)
        self.assertEqual(rendered.link, "https://x.com/someone/status/2133131447443566986")
        self.assertEqual(rendered.kind, "GIF 1 KB")

    async def test_gif_stays_mp4_when_conversion_fails(self):
        with patch("linx.xmedia.mp4_to_gif", AsyncMock(return_value=None)), self.assertLogs("linx.xmedia", "INFO") as logs:
            rendered = await self.xmedia(api_answer([GIF]), {GIF_MP4: b"x" * 100}).render(self.LINK, 1000)
        self.assertIn("won't loop", logs.output[0])
        self.assertEqual(rendered.kind, "GIF as MP4 1 KB")
        self.assertEqual([f.filename for f in rendered.files], ["x-2133131447443566986-1.mp4"])
        self.assertIsNone(rendered.embeds[0].image.url)
        self.assertEqual(rendered.size, 100)

    async def test_gif_stays_mp4_when_gif_too_big(self):
        with patch("linx.xmedia.mp4_to_gif", AsyncMock(return_value=b"G" * 2000)):
            rendered = await self.xmedia(api_answer([GIF]), {GIF_MP4: b"x" * 100}).render(self.LINK, 1000)
        self.assertEqual([f.filename for f in rendered.files], ["x-2133131447443566986-1.mp4"])

    async def test_video_not_converted(self):
        convert = AsyncMock(return_value=b"G")
        with patch("linx.xmedia.mp4_to_gif", convert):
            rendered = await self.xmedia(api_answer([VIDEO]), {VIDEO["formats"][2]["url"]: b"x" * 100}).render(self.LINK, 1000)
        convert.assert_not_called()
        self.assertEqual([f.filename for f in rendered.files], ["x-2133131447443566986-1.mp4"])

    async def test_lower_quality_when_best_too_big(self):
        files = {VIDEO["formats"][2]["url"]: b"x" * 2000, VIDEO["formats"][1]["url"]: b"x" * 500}
        rendered = await self.xmedia(api_answer([VIDEO]), files).render(self.LINK, 1000)
        self.assertEqual(rendered.size, 500)

    async def test_falls_back_to_link(self):
        cases = {
            "api failed": (None, {}, None),
            "too big": (api_answer([GIF]), {GIF_MP4: b"x" * 2000}, "upload limit"),
            "sensitive": (api_answer([GIF], sensitive=True), {GIF_MP4: b"x"}, "sensitive"),
        }
        for name, (answer, files, logged) in cases.items():
            with self.subTest(name):
                if logged is None:
                    self.assertIsNone(await self.xmedia(answer, files).render(self.LINK, 1000))
                    continue
                with self.assertLogs("linx.xmedia", "INFO") as logs:
                    self.assertIsNone(await self.xmedia(answer, files).render(self.LINK, 1000))
                self.assertIn(logged, logs.output[0])

    async def test_kind_for_photos_and_text(self):
        self.assertEqual((await self.xmedia(api_answer([photo(1), photo(2)]), {}).render(self.LINK, 1000)).kind, "2 photos")
        self.assertEqual((await self.xmedia(api_answer(), {}).render(self.LINK, 1000)).kind, "text")

    async def test_not_a_post_link(self):
        xm = self.xmedia(api_answer(), {})
        self.assertIsNone(await xm.render("https://example.com/a", 1000))
        xm.fetch_post.assert_not_called()

    async def test_embed_limit(self):
        xm = self.xmedia(api_answer([photo(n) for n in range(4)]), {})
        self.assertIsNone(await xm.render(self.LINK, 1000, max_embeds=3))


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Mp4ToGifTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_conversion_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=1",
                 "-pix_fmt", "yuv420p", f"{tmp}/clip.mp4"], check=True,
            )
            with open(f"{tmp}/clip.mp4", "rb") as f:
                gif = await mp4_to_gif(f.read())
        self.assertTrue(gif.startswith(b"GIF89a"))
        self.assertIn(b"NETSCAPE2.0", gif)  # the loop block
        self.assertEqual(int.from_bytes(gif[6:8], "little"), 480)  # scaled to GIF_MAX_WIDTH

    async def test_bad_input(self):
        self.assertIsNone(await mp4_to_gif(b"not a video"))

    async def test_no_ffmpeg(self):
        with patch.object(xmedia, "FFMPEG", None):
            self.assertIsNone(await mp4_to_gif(b"anything"))


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    X = "https://fixvx.com/someone/status/2133131447443566986"
    OTHER = "https://example.com/page"
    CLEAN = "https://x.com/someone/status/2133131447443566986"

    def setUp(self):
        typing = MagicMock()
        typing.__aenter__ = AsyncMock()
        typing.__aexit__ = AsyncMock(return_value=False)
        self.message = SimpleNamespace(
            id=99,
            reply=AsyncMock(return_value="reply"),
            guild=SimpleNamespace(me="me", filesize_limit=10_000, name="Server"),
            channel=SimpleNamespace(
                name="general",
                permissions_for=lambda me: SimpleNamespace(embed_links=True, attach_files=True),
                typing=lambda: typing,
            ),
        )
        self.embed = discord.Embed(title="post")
        self.file = discord.File(io.BytesIO(b"mp4"), filename="x.mp4")
        self.xmedia = SimpleNamespace(render=AsyncMock(return_value=Rendered(self.CLEAN, [self.embed], [self.file], 100, "GIF 1 KB")))
        self.bot = SimpleNamespace(xmedia=self.xmedia, igmedia=None)

    async def reply(self, links, **settings):
        await bot.reply_with_links(self.bot, self.message, links, ServerSettings(**settings))
        return self.message.reply.await_args

    async def test_x_post_becomes_embed_other_links_stay(self):
        with self.assertLogs("linx", "INFO") as logs:
            call = await self.reply([self.X, self.OTHER])
        self.assertEqual(logs.output, [
            "INFO:linx:Replied to 99 in Server #general: X embed for post 2133131447443566986 (GIF 1 KB); example.com link"
        ])
        self.assertEqual(call.args, (f"<{self.CLEAN}>\n{self.OTHER}",))
        self.assertEqual(call.kwargs["embeds"], [self.embed])
        self.assertEqual(call.kwargs["files"], [self.file])
        self.xmedia.render.assert_awaited_once_with(self.X, 10_000, 10, 10, True)

    async def test_x_post_links_back_to_clean_post(self):
        call = await self.reply([self.X])
        self.assertEqual(call.args, (f"<{self.CLEAN}>",))

    async def test_notes_more_context_on_x(self):
        self.xmedia.render.return_value = Rendered(self.CLEAN, [self.embed], [], 0, "text", more="42")
        call = await self.reply([self.X])
        self.assertEqual(call.args, (f"<{self.CLEAN}>\n-# More context on X: <https://x.com/i/status/42>",))

    async def test_no_context_with_several_x_posts(self):
        await self.reply([self.X, "https://fixvx.com/b/status/12345"])
        self.assertEqual([c.args[-1] for c in self.xmedia.render.await_args_list], [False, False])

    async def test_render_failure_posts_fixvx_link(self):
        self.xmedia.render.return_value = None
        with self.assertLogs("linx", "INFO") as logs:
            call = await self.reply([self.X])
        self.assertEqual(logs.output, ["INFO:linx:Replied to 99 in Server #general: fixvx link for post 2133131447443566986"])
        self.assertEqual(call.args, (self.X,))
        self.assertNotIn("embeds", call.kwargs)

    async def test_plain_links_when_x_fixing_off(self):
        call = await self.reply([self.X], fix_x_links=False)
        self.assertEqual(call.args, (self.X,))
        self.xmedia.render.assert_not_called()

    async def test_plain_links_without_upload_permission(self):
        self.message.channel.permissions_for = lambda me: SimpleNamespace(embed_links=True, attach_files=False)
        with self.assertLogs("linx", "INFO") as logs:
            call = await self.reply([self.X])
        self.assertIn("No Attach Files permission in Server #general", logs.output[0])
        self.assertEqual(call.args, (self.X,))
        self.xmedia.render.assert_not_called()

    async def test_upload_rejected_posts_links(self):
        self.message.reply.side_effect = [discord.HTTPException(MagicMock(status=413), "too large"), "reply"]
        call = await self.reply([self.X, self.OTHER])
        self.assertEqual(call.args, (f"{self.X}\n{self.OTHER}",))


if __name__ == "__main__":
    unittest.main()
