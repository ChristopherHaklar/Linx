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
    CONTEXT_COLOR, EMBED_COLOR, Post, Rendered, Thread, Video, XMedia, build_embeds, mp4_to_gif, parse_post, parse_status,
    post_id, short_number, stream_url,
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

    async def test_quote_inside_card(self):
        xm = fake_api(status("11", "ales", quote={"id": "12"}), status("12", "sam", "roofs", media=[VIDEO]))
        rendered = await xm.render(self.LINK, 1000)
        self.assertEqual(len(rendered.embeds), 1)
        self.assertIn("> roofs", rendered.embeds[0].description)
        self.assertEqual([f.filename for f in rendered.files], ["x-12-1.mp4"])
        self.assertIn("media from the quoted post", rendered.kind)

    async def test_embedded_quote_used_when_its_fetch_fails(self):
        xm = fake_api(status("11", "a", quote=status("12", "b", "from the first answer")))
        rendered = await xm.render(self.LINK, 1000)
        self.assertIn("> from the first answer", rendered.embeds[0].description)

    async def test_reply_says_what_it_answers(self):
        xm = fake_api(status("11", "tao", "@eloise @bob not the same", replying_to={"screen_name": "eloise", "status": "10"}))
        rendered = await xm.render(self.LINK, 1000)
        self.assertIn("replies to post 10", rendered.kind)
        self.assertEqual(rendered.embeds[-1].description,
                         "*Replying to [@eloise](https://x.com/eloise/status/10)*\nnot the same")


def reply_to(id_):
    return {"replying_to": {"screen_name": f"u{id_}", "status": id_}}


def boxes(thread):
    """(name, relation line, gallery URLs, colour) for each post's box, and the text lines between boxes."""
    out = []
    for item in thread.view.children:
        if isinstance(item, discord.ui.TextDisplay):
            out.append(item.content)
            continue
        top = item.children[0]
        lines = (top.children[0] if isinstance(top, discord.ui.Section) else top).content.split("\n")
        relation = lines[1] if len(lines) > 1 and lines[1].startswith("-# ") else ""
        gallery = [i.media.url for c in item.children if isinstance(c, discord.ui.MediaGallery) for i in c.items]
        colour = item.accent_colour.value if hasattr(item.accent_colour, "value") else item.accent_colour
        out.append((lines[0].split("**")[1], relation, gallery, colour))
    return out


class ThreadTests(unittest.IsolatedAsyncioTestCase):
    LINK = "https://fixvx.com/kb/status/1"

    async def thread(self, statuses, max_bytes=1000, full=True):
        with patch.object(xmedia, "post_id", lambda link: "1"):  # short IDs keep the expected text readable
            return await fake_api(*statuses).render_thread(self.LINK, max_bytes, full=full)

    async def test_first_reply_shows_the_post_and_its_quote(self):
        posts = [status("1", "kb", quote={"id": "2"}, **reply_to("5")), status("2", "alex", quote={"id": "3"}),
                 status("3", "tao"), status("5", "eloise")]
        thread = await self.thread(posts, full=False)
        self.assertEqual(boxes(thread)[1:], [
            ("Alex", "-# Quoting [@i](https://x.com/i/status/3)", [], CONTEXT_COLOR),
            ("Kb", "-# Replying to [@u5](https://x.com/u5/status/5) · Quoting @alex", [], EMBED_COLOR),
        ])
        self.assertTrue(thread.more)
        self.assertIn("1 post of context, more to unroll", thread.kind)

    async def test_nothing_to_unroll(self):
        thread = await self.thread([status("1", "kb", quote={"id": "2"}), status("2", "alex")], full=False)
        self.assertEqual([b[0] for b in boxes(thread)[1:]], ["Alex", "Kb"])
        self.assertFalse(thread.more)
        self.assertFalse((await self.thread([status("1", "kb")], full=False)).more)

    async def test_unrolled_offers_nothing_more(self):
        posts = [status("1", "kb", **reply_to("2")), status("2", "eloise")]
        self.assertFalse((await self.thread(posts)).more)

    async def test_like_x_oldest_first(self):
        # Knowing Better quotes alex, who quotes Tao Lin's reply to eloïse. Read top to bottom, every box
        # answers one above it, and the linked post (Knowing Better) comes last, in X's blue.
        posts = [status("1", "kb", "cotton gin", quote={"id": "2"}), status("2", "alex", quote={"id": "3"}),
                 status("3", "tao", **reply_to("4")), status("4", "eloise")]
        thread = await self.thread(posts)
        self.assertEqual(boxes(thread), [
            "https://x.com/kb/status/1",
            ("Eloise", "", [], CONTEXT_COLOR),
            ("Tao", "-# Replying to @u4", [], CONTEXT_COLOR),
            ("Alex", "-# Quoting @tao", [], CONTEXT_COLOR),
            ("Kb", "-# Quoting @alex", [], EMBED_COLOR),
        ])
        self.assertEqual(thread.kind, "3 posts of context")

    async def test_posts_in_time_order(self):
        # The linked post replies to b and quotes q; q is older, so it comes first.
        posts = [status("1", "c", **reply_to("2"), quote={"id": "9"}, created_timestamp=400),
                 status("2", "b", **reply_to("3"), created_timestamp=300), status("3", "a", created_timestamp=200),
                 status("9", "q", created_timestamp=100)]
        self.assertEqual([b[0] for b in boxes(await self.thread(posts))[1:]], ["Q", "A", "B", "C"])

    async def test_whole_self_thread_and_what_it_quotes(self):
        # Like Tony Dinh's thread: five replies to himself, the first of which quotes the post it calls BS.
        posts = [status(str(n), "tony", **reply_to(str(n + 1))) for n in range(1, 6)]
        posts += [status("6", "tony", "I'd call this BS", quote={"id": "7"}), status("7", "aaron", "the claim")]
        names = [b[0] for b in boxes(await self.thread(posts))[1:]]
        self.assertEqual(names, ["Aaron"] + ["Tony"] * 6)

    async def test_long_thread_keeps_its_start_and_nearest(self):
        # 12 posts above the linked one, each with a photo: 8 fit. The thread's first post stays, then
        # the nearest, with a link to the 4 in between.
        posts = [status(str(n), f"u{n}", media=[photo(n)], **reply_to(str(n + 1))) for n in range(1, 13)]
        posts.append(status("13", "u13", media=[photo(13)]))
        thread = await self.thread(posts)
        out = boxes(thread)
        self.assertEqual([b if isinstance(b, str) else b[0] for b in out[1:]], [
            "U13", "-# ⋯ [4 more posts on X](https://x.com/i/status/9)", "U8", "U7", "U6", "U5", "U4", "U3", "U2", "U1",
        ])
        self.assertLessEqual(thread.view.total_children_count, 40)
        self.assertIn("8 posts of context, 4 left for X", thread.kind)

    async def test_unfetched_post_linked(self):
        thread = await self.thread([status("1", "kb", **reply_to("2"))])
        self.assertEqual(boxes(thread)[1:], [
            "-# ⋯ [More posts on X](https://x.com/i/status/2)",
            ("Kb", "-# Replying to [@u2](https://x.com/u2/status/2)", [], EMBED_COLOR),
        ])

    async def test_videos_stay_in_their_own_box(self):
        posts = [status("1", "kb", media=[photo(1)], **reply_to("2")), status("2", "alex", "clip", media=[VIDEO])]
        thread = await self.thread(posts)
        _, alex, kb = boxes(thread)
        self.assertEqual(alex[2], ["https://video.twimg.com/ext_tw_video/1/vid/720.mp4"])  # streamed from X
        self.assertEqual(kb[2], ["https://pbs.twimg.com/media/1.jpg"])
        self.assertEqual((thread.files, thread.kind), ([], "1 photo, 1 post of context"))

    async def test_quote_media_stays_with_the_quote(self):
        posts = [status("1", "kb", quote={"id": "2"}), status("2", "alex", media=[photo(n) for n in range(5)])]
        _, alex, kb = boxes(await self.thread(posts))
        self.assertEqual(len(alex[2]), 5)
        self.assertEqual(kb[2], [])

    async def test_gif_uploaded_so_it_loops(self):
        posts = [status("1", "kb", media=[GIF], **reply_to("2")), status("2", "alex", media=[GIF])]
        with patch("linx.xmedia.mp4_to_gif", AsyncMock(return_value=b"g" * 400)):
            thread = await self.thread(posts, max_bytes=600)
        _, alex, kb = boxes(thread)
        self.assertEqual(kb[2], ["attachment://x-1-1.gif"])
        self.assertEqual(alex[2], [GIF_MP4])  # no room left to upload a second GIF: it streams, without looping
        self.assertEqual([f.filename for f in thread.files], ["x-1-1.gif"])
        self.assertTrue(thread.kind.startswith("GIF 1 KB"))

    async def test_sensitive_context_media_hidden(self):
        posts = [status("1", "kb", **reply_to("2")), status("2", "alex", media=[photo(1)], possibly_sensitive=True)]
        thread = await self.thread(posts)
        self.assertEqual(boxes(thread)[1][2], [])
        footer = thread.view.children[1].children[-1].content
        self.assertIn("media hidden: marked sensitive", footer)

    async def test_sensitive_linked_post_left_to_fixvx(self):
        self.assertIsNone(await self.thread([status("1", "kb", possibly_sensitive=True)]))


class StreamUrlTests(unittest.TestCase):
    def test_best_up_to_720p(self):
        sizes = ["3840x2160", "1920x1080", "1280x720", "640x360"]
        urls = [f"https://video.twimg.com/amplify_video/1/vid/avc1/{s}/a.mp4" for s in sizes]
        self.assertEqual(stream_url(Video(urls)), urls[2])
        self.assertEqual(stream_url(Video(urls[:2])), urls[1])  # all bigger: the smallest
        self.assertEqual(stream_url(Video([GIF_MP4])), GIF_MP4)  # no size in the URL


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
            reply=AsyncMock(return_value=SimpleNamespace(add_reaction=AsyncMock())),
            guild=SimpleNamespace(me="me", filesize_limit=10_000, name="Server"),
            channel=SimpleNamespace(
                name="general",
                permissions_for=lambda me: SimpleNamespace(embed_links=True, attach_files=True),
                typing=lambda: typing,
            ),
        )
        self.embed = discord.Embed(title="post")
        self.file = discord.File(io.BytesIO(b"mp4"), filename="x.mp4")
        self.view = discord.ui.LayoutView()
        self.xmedia = SimpleNamespace(
            render=AsyncMock(return_value=Rendered(self.CLEAN, [self.embed], [self.file], 100, "GIF 1 KB")),
            render_thread=AsyncMock(return_value=Thread(self.CLEAN, self.view, [self.file], 100, "video, 2 posts of context")),
        )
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
        self.xmedia.render.assert_awaited_once_with(self.X, 10_000, 10, 10)
        self.xmedia.render_thread.assert_not_called()

    async def test_one_x_post_laid_out_as_a_thread(self):
        with self.assertLogs("linx", "INFO") as logs:
            call = await self.reply([self.X])
        self.assertEqual(logs.output, [
            "INFO:linx:Replied to 99 in Server #general: X embed for post 2133131447443566986 (video, 2 posts of context)"
        ])
        self.assertEqual(call.args, ())
        self.assertEqual((call.kwargs["view"], call.kwargs["files"]), (self.view, [self.file]))
        self.xmedia.render_thread.assert_awaited_once_with(self.X, 10_000)
        self.message.reply.return_value.add_reaction.assert_not_called()

    async def test_thread_offers_to_unroll(self):
        self.xmedia.render_thread.return_value = Thread(self.CLEAN, self.view, [], 0, "text", more=True)
        await self.reply([self.X])
        self.message.reply.return_value.add_reaction.assert_awaited_once_with("🧵")

    async def test_several_x_posts_get_cards(self):
        await self.reply([self.X, "https://fixvx.com/b/status/12345"])
        self.assertEqual(self.xmedia.render.await_count, 2)
        self.xmedia.render_thread.assert_not_called()

    async def test_render_failure_posts_fixvx_link(self):
        self.xmedia.render_thread.return_value = None
        with self.assertLogs("linx", "INFO") as logs:
            call = await self.reply([self.X])
        self.assertEqual(logs.output, ["INFO:linx:Replied to 99 in Server #general: fixvx link for post 2133131447443566986"])
        self.assertEqual(call.args, (self.X,))
        self.assertNotIn("embeds", call.kwargs)

    async def test_plain_links_when_x_fixing_off(self):
        call = await self.reply([self.X], fix_x_links=False)
        self.assertEqual(call.args, (self.X,))
        self.xmedia.render_thread.assert_not_called()

    async def test_plain_links_without_upload_permission(self):
        self.message.channel.permissions_for = lambda me: SimpleNamespace(embed_links=True, attach_files=False)
        with self.assertLogs("linx", "INFO") as logs:
            call = await self.reply([self.X])
        self.assertIn("No Attach Files permission in Server #general", logs.output[0])
        self.assertEqual(call.args, (self.X,))
        self.xmedia.render_thread.assert_not_called()

    async def test_upload_rejected_posts_links(self):
        self.message.reply.side_effect = [discord.HTTPException(MagicMock(status=413), "too large"), "reply"]
        call = await self.reply([self.X, self.OTHER])
        self.assertEqual(call.args, (f"{self.X}\n{self.OTHER}",))


class UnrollTests(unittest.IsolatedAsyncioTestCase):
    CLEAN = "https://x.com/kb/status/2133131447443566986"

    def setUp(self):
        self.me = SimpleNamespace(id=1)
        self.thread = Thread(self.CLEAN, discord.ui.LayoutView(), [], 0, "6 posts of context")
        typing = MagicMock()
        typing.__aenter__ = AsyncMock()
        typing.__aexit__ = AsyncMock(return_value=False)
        self.message = SimpleNamespace(
            author=self.me, guild=None, edit=AsyncMock(), remove_reaction=AsyncMock(),
            components=[SimpleNamespace(content=self.CLEAN)],
            reactions=[SimpleNamespace(emoji="🧵", me=True)],
        )
        self.channel = SimpleNamespace(fetch_message=AsyncMock(return_value=self.message), typing=lambda: typing)
        self.client = SimpleNamespace(
            user=self.me, unrolling=set(), get_channel=lambda id_: self.channel,
            xmedia=SimpleNamespace(render_thread=AsyncMock(return_value=self.thread)),
        )
        self.payload = SimpleNamespace(user_id=7, member=None, message_author_id=None, message_id=5, channel_id=3)

    async def unroll(self):
        with patch.object(bot, "client", self.client), patch.object(bot, "where", lambda c, g: "a DM"):
            await bot.unroll(self.payload)

    async def test_unrolls_in_place(self):
        await self.unroll()
        self.client.xmedia.render_thread.assert_awaited_once_with(
            "https://fixvx.com/kb/status/2133131447443566986", bot.DM_UPLOAD_LIMIT, full=True)
        self.message.edit.assert_awaited_once_with(view=self.thread.view, attachments=[])
        self.message.remove_reaction.assert_awaited_once_with("🧵", self.me)

    async def test_only_once(self):
        self.message.reactions = [SimpleNamespace(emoji="🧵", me=False)]  # Linx took its 🧵 away: unrolled already
        await self.unroll()
        self.message.edit.assert_not_called()

    async def test_ignores_linx_own_reaction(self):
        self.payload.user_id = 1
        await self.unroll()
        self.channel.fetch_message.assert_not_called()


if __name__ == "__main__":
    unittest.main()
