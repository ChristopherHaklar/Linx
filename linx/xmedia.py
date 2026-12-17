"""Build Linx's own embed for an X post from the FxEmbed API (api.fxtwitter.com).

fixvx gives Discord a link preview, but for GIFs it points Discord at an animated AVIF that it converts
on the fly, and Discord often shows nothing. Here Linx reads the post from the API, makes the embed
itself. Videos are uploaded as MP4 files, which Discord always plays. X keeps GIFs as MP4s too, but Discord
shows an MP4 as a video that doesn't loop, so Linx turns each GIF back into a .gif with ffmpeg and puts it
in the embed. When anything goes wrong, the caller posts the fixvx link as before.

Posts in another language show the API's English translation. When the post quotes another or replies to
one, the reply also gets a card for each post of that context, oldest first, so it reads like a
conversation: every card replies to or quotes a card above it, and the linked post's card comes last,
in X blue, while the context cards are grey.
"""

import asyncio
import io
import logging
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone

import aiohttp
import discord

log = logging.getLogger("linx.xmedia")

API = "https://api.fxtwitter.com/2/status/{id}"
# Language the API translates posts into ("" turns translation off). Posts already in it aren't translated.
TRANSLATE_TO = os.environ.get("X_TRANSLATE_TO", "en").strip().lower()
# Only fixvx links that Linx made from a post link: /<user>/status/<id>, /i/web/status/<id>, plus /photo/1 etc.
FIXVX_POST_RE = re.compile(r"https://fixvx\.com/(?:[^/\s]+|i/web)/status/(\d{2,20})(?:/[^\s]*)?", re.IGNORECASE)
API_TIMEOUT = aiohttp.ClientTimeout(total=6)
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=30, sock_read=10)
HEADERS = {"User-Agent": "Linx/1.0 (Discord link-cleaner bot)"}
# Only download media from X's own media hosts.
MEDIA_HOST_RE = re.compile(r"https://(?:video|pbs)\.twimg\.com/", re.IGNORECASE)
EMBED_COLOR = 0x1D9BF0  # the linked post
CONTEXT_COLOR = 0x4E5058  # the posts above it
MAX_EMBEDS = 10  # Discord's limit per message
MAX_FILES = 10
MAX_PHOTOS = 4  # Discord shows up to 4 images of embeds that share a URL as one gallery
DESCRIPTION_LIMIT = 4096
GIF_FPS = 15
GIF_MAX_WIDTH = 480
GIF_TIMEOUT = 30  # seconds for ffmpeg
FFMPEG = shutil.which("ffmpeg")
QUOTE_TEXT_LIMIT = 1000
MAX_PARENTS = 3  # replies shown above each post, nearest first, so one long thread can't fill the reply
# The @mentions X hides at the start of a reply.
LEADING_MENTIONS_RE = re.compile(r"^(?:@\w{1,15}\s+)+")
LANGUAGES = {
    "ar": "Arabic", "bg": "Bulgarian", "ca": "Catalan", "cs": "Czech", "da": "Danish", "de": "German", "el": "Greek",
    "en": "English", "es": "Spanish", "et": "Estonian", "fa": "Persian", "fi": "Finnish", "fr": "French",
    "he": "Hebrew", "hi": "Hindi", "hr": "Croatian", "hu": "Hungarian", "id": "Indonesian", "it": "Italian",
    "ja": "Japanese", "ko": "Korean", "lt": "Lithuanian", "lv": "Latvian", "nl": "Dutch", "no": "Norwegian",
    "pl": "Polish", "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sk": "Slovak", "sl": "Slovenian",
    "sr": "Serbian", "sv": "Swedish", "th": "Thai", "tl": "Tagalog", "tr": "Turkish", "uk": "Ukrainian",
    "ur": "Urdu", "vi": "Vietnamese", "zh": "Chinese",
}


async def mp4_to_gif(data: bytes) -> bytes | None:
    """A looping GIF of the MP4, or None when ffmpeg is missing or fails."""
    if FFMPEG is None:
        return None
    with tempfile.TemporaryDirectory(prefix="linx-gif-") as tmp:
        src, dst = f"{tmp}/in.mp4", f"{tmp}/out.gif"
        with open(src, "wb") as f:
            f.write(data)
        # One palette for the whole clip keeps colours stable from frame to frame. -loop 0 loops forever.
        graph = (
            f"fps={GIF_FPS},scale='min(iw,{GIF_MAX_WIDTH})':-2:flags=lanczos,split[a][b];"
            "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
        )
        proc = await asyncio.create_subprocess_exec(
            FFMPEG, "-nostdin", "-loglevel", "error", "-i", src, "-filter_complex", graph, "-loop", "0", "-y", dst,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, err = await asyncio.wait_for(proc.communicate(), GIF_TIMEOUT)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            log.info("ffmpeg took too long to make a GIF")
            return None
        if proc.returncode != 0:
            log.info("ffmpeg could not make a GIF: %s", err.decode(errors="replace").strip()[:300])
            return None
        with open(dst, "rb") as f:
            return f.read()


@dataclass
class Video:
    urls: list[str]  # mp4 variants, best first
    gif: bool = False  # X's GIFs are MP4s that should loop
    thumbnail: str | None = None


@dataclass
class Post:
    id: str
    url: str
    text: str
    author_name: str
    author_handle: str
    author_url: str
    avatar_url: str | None
    replies: int
    reposts: int
    likes: int
    created_timestamp: int | None
    sensitive: bool
    photos: list[str] = field(default_factory=list)
    videos: list[Video] = field(default_factory=list)
    translated_from: str | None = None  # language code, when the text is the API's translation
    quote_id: str | None = None  # the post this one quotes
    quote: "Post | None" = None
    reply_to_id: str | None = None  # the post this one replies to
    reply_to_handle: str | None = None


@dataclass
class Rendered:
    link: str  # the post's clean x.com link
    embeds: list[discord.Embed]
    files: list[discord.File]
    size: int  # bytes uploaded
    kind: str = "text"  # what Linx shows, for the log: "GIF 475 KB", "2 photos" ...
    more: str | None = None  # the first post of context left out, when there's more than fits


def human_size(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB" if n >= 1_000_000 else f"{max(1, round(n / 1000))} KB"


def language_name(code: str) -> str:
    return LANGUAGES.get(code.lower().split("-")[0], code)


def post_id(link: str) -> str | None:
    """The post ID when `link` is a plain fixvx post link (not spoilered, not wrapped in <...>)."""
    match = FIXVX_POST_RE.fullmatch(link)
    return match.group(1) if match else None


def parse_status(status: dict, lenient: bool = False) -> Post | None:
    """One post from the API. Media Linx can't show (broadcasts, HLS-only video) makes it None, so the
    caller posts fixvx; with lenient, such a post is kept without its media (used for quoted posts)."""
    if not isinstance(status, dict):
        return None
    author = status.get("author") or {}
    media = status.get("media") or {}
    photos, videos = [], []
    for item in media.get("all") or []:
        kind = item.get("type")
        if kind == "photo" and item.get("url"):
            photos.append(item["url"])
            continue
        urls = []
        if kind in ("video", "gif"):
            formats = [f for f in item.get("formats") or [] if f.get("container") == "mp4" and f.get("url")]
            formats.sort(key=lambda f: f.get("bitrate") or 0, reverse=True)
            urls = [f["url"] for f in formats] or ([item["url"]] if str(item.get("url", "")).endswith(".mp4") else [])
        if urls:
            videos.append(Video(urls, gif=kind == "gif", thumbnail=item.get("thumbnail_url")))
        elif lenient:
            photos, videos = [], []
            break
        else:
            return None  # broadcasts, mosaics, HLS-only video etc.: leave them to fixvx
    handle = author.get("screen_name") or ""
    id_ = str(status.get("id") or "")
    if not id_:
        return None
    text = (status.get("text") or "").strip()
    translated_from = None
    translation = status.get("translation")
    if isinstance(translation, dict) and translation.get("text") and translation.get("source_lang") \
            and translation.get("source_lang") != translation.get("target_lang"):
        text, translated_from = translation["text"].strip(), translation["source_lang"]
    replying_to = status.get("replying_to") if isinstance(status.get("replying_to"), dict) else {}
    reply_to_id = str(replying_to["status"]) if replying_to.get("status") else None
    if reply_to_id:
        text = LEADING_MENTIONS_RE.sub("", text)  # X shows who it replies to separately
    quoted = status.get("quote")
    return Post(
        id=id_,
        # Built from the handle and ID, so the link back to the post never carries tracking parameters.
        url=f"https://x.com/{handle}/status/{id_}" if handle else f"https://x.com/i/status/{id_}",
        text=text,
        author_name=author.get("name") or handle,
        author_handle=handle,
        author_url=author.get("url") or f"https://x.com/{handle}",
        avatar_url=author.get("avatar_url"),
        replies=int(status.get("replies") or 0),
        reposts=int(status.get("reposts") or 0),
        likes=int(status.get("likes") or 0),
        created_timestamp=status.get("created_timestamp"),
        sensitive=bool(status.get("possibly_sensitive")),
        photos=photos,
        videos=videos,
        translated_from=translated_from,
        quote_id=str(quoted["id"]) if isinstance(quoted, dict) and quoted.get("id") else None,
        # The API's copy of the quote; render() swaps in the quote's own answer, which is translated
        # and says whether it quotes another post.
        quote=parse_status(quoted, lenient=True) if isinstance(quoted, dict) else None,
        reply_to_id=reply_to_id,
        reply_to_handle=replying_to.get("screen_name") if reply_to_id else None,
    )


def parse_post(data: dict, lenient: bool = False) -> Post | None:
    """Read the API's answer. None when it isn't a post Linx can show."""
    if not isinstance(data, dict) or data.get("code") != 200:
        return None
    return parse_status(data.get("status"), lenient)


def short_number(n: int) -> str:
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if n >= size:
            return f"{n / size:.1f}".rstrip("0").rstrip(".") + suffix
    return str(n)


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


def media_post(post: Post) -> Post | None:
    """Whose photos and videos the card shows: the post's own, or else those of the post it quotes."""
    if post.photos or post.videos:
        return post
    quote = post.quote
    if quote is not None and not quote.sensitive and (quote.photos or quote.videos):
        return quote
    return None


def quote_block(quote: Post) -> str:
    lines = [f"**[{quote.author_name} (@{quote.author_handle})]({quote.url})**"]
    lines += cut(quote.text, QUOTE_TEXT_LIMIT).splitlines()
    return "\n".join(f"> {line}".rstrip() for line in lines)


def footer_text(post: Post) -> str:
    stats = f"💬 {short_number(post.replies)}   🔁 {short_number(post.reposts)}   ❤️ {short_number(post.likes)}"
    return f"Translated from {language_name(post.translated_from)}  •  {stats}" if post.translated_from else stats


def relation_line(post: Post, quoting: bool = False) -> str:
    """"Replying to @a", and with quoting "· Quoting @b": which posts this one answers."""
    parts = []
    if post.reply_to_id:
        handle = post.reply_to_handle or "i"
        parts.append(f"*Replying to [@{handle}](https://x.com/{handle}/status/{post.reply_to_id})*")
    if quoting and post.quote_id:
        handle = post.quote.author_handle if post.quote is not None and post.quote.author_handle else "i"
        parts.append(f"*Quoting [@{handle}](https://x.com/{handle}/status/{post.quote_id})*")
    return " · ".join(parts)


def base_embed(post: Post, description: str, quoting: bool = False, color: int = EMBED_COLOR) -> discord.Embed:
    line = relation_line(post, quoting)
    if line:
        description = cut(f"{line}\n{description}", DESCRIPTION_LIMIT)
    embed = discord.Embed(description=description or None, url=post.url, color=color)
    embed.set_author(name=f"{post.author_name} (@{post.author_handle})", url=post.author_url, icon_url=post.avatar_url)
    embed.set_footer(text=footer_text(post))
    if post.created_timestamp:
        embed.timestamp = datetime.fromtimestamp(post.created_timestamp, tz=timezone.utc)
    return embed


def build_embeds(post: Post, show_quote: bool = True) -> list[discord.Embed]:
    """One embed for the post, plus one per extra photo so Discord shows the photos as a gallery. With
    show_quote the post it quotes is shown inside the card; without, the card says "Quoting @b", for when
    the quoted post has a card of its own above."""
    if not show_quote:
        line = relation_line(post, quoting=True)
        embed = base_embed(post, cut(post.text, DESCRIPTION_LIMIT - (len(line) + 1 if line else 0)), quoting=True)
        return gallery(post, embed)
    block = quote_block(post.quote) if post.quote is not None else ""
    line = relation_line(post)
    room = DESCRIPTION_LIMIT - (len(block) + 2 if block else 0) - (len(line) + 1 if line else 0)
    description = "\n\n".join(part for part in (cut(post.text, room), block) if part)
    return gallery(post, base_embed(post, description))


def gallery(post: Post, embed: discord.Embed) -> list[discord.Embed]:
    embeds = [embed]
    source = media_post(post)
    for i, photo in enumerate(source.photos[:MAX_PHOTOS] if source else []):
        target = embed if i == 0 else discord.Embed(url=post.url, color=EMBED_COLOR)
        target.set_image(url=photo)
        if i:
            embeds.append(target)
    return embeds


def context_photos(post: Post, media_shown: bool = False) -> list[str]:
    """The photos a context card shows: up to 4, none when the post is sensitive or the reply already shows them."""
    return [] if post.sensitive or media_shown else post.photos[:MAX_PHOTOS]


def context_cards(post: Post, media_shown: bool = False) -> list[discord.Embed]:
    """A grey card for a post above the linked one: its text, with all its photos (up to 4, as a gallery)
    or its video's thumbnail. With media_shown its media is already in the reply (the linked post shows
    it), so the card leaves it out."""
    photos = context_photos(post, media_shown)
    extra = []
    if post.videos and not media_shown:
        extra.append(f"[▶ {'GIF' if post.videos[0].gif else 'Video'} on X]({post.url})")
    if len(post.photos) > len(photos) and photos:
        left = len(post.photos) - len(photos)
        extra.append(f"[+{left} more photo{'s' if left > 1 else ''} on X]({post.url})")
    tail = "\n\n" + "  ".join(extra) if extra else ""
    embed = base_embed(post, cut(post.text, DESCRIPTION_LIMIT - len(tail)) + tail, quoting=True, color=CONTEXT_COLOR)
    embeds = [embed]
    for i, photo in enumerate(photos):
        # Embeds that share the post's URL show as one gallery, like the linked post's photos.
        target = embed if i == 0 else discord.Embed(url=post.url, color=CONTEXT_COLOR)
        target.set_image(url=photo)
        if i:
            embeds.append(target)
    if not photos and post.videos and not post.sensitive and not media_shown and post.videos[0].thumbnail:
        embed.set_image(url=post.videos[0].thumbnail)
    return embeds


class XMedia:
    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(headers=HEADERS)
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def fetch_post(self, id_: str, lenient: bool = False) -> Post | None:
        url = API.format(id=id_) + (f"?lang={TRANSLATE_TO}" if TRANSLATE_TO else "")
        try:
            async with self.session().get(url, timeout=API_TIMEOUT) as response:
                if response.status != 200:
                    log.info("FxEmbed API gave HTTP %s for post %s", response.status, id_)
                    return None
                post = parse_post(await response.json(content_type=None), lenient)
                if post is None and not lenient:
                    log.info("Post %s: the API answer has nothing Linx can show (e.g. a broadcast), posting fixvx", id_)
                return post
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            log.info("FxEmbed API failed for post %s: %r", id_, exc)
            return None

    async def download(self, url: str, max_bytes: int) -> bytes | None:
        """The file, or None if it can't be fetched or is bigger than max_bytes."""
        if not MEDIA_HOST_RE.match(url):
            return None
        try:
            async with self.session().get(url, timeout=DOWNLOAD_TIMEOUT) as response:
                if response.status != 200 or (response.content_length or 0) > max_bytes:
                    return None
                body = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    body += chunk
                    if len(body) > max_bytes:
                        return None
                return bytes(body)
        except (aiohttp.ClientError, TimeoutError) as exc:
            log.info("Could not download %s: %r", url, exc)
            return None

    async def render(self, link: str, max_bytes: int, max_embeds: int = MAX_EMBEDS, max_files: int = MAX_FILES,
                     context: bool = True) -> Rendered | None:
        """Linx's own embed for a fixvx post link, with videos uploaded as MP4s and GIFs as GIFs. With context,
        grey cards for the posts it quotes and replies to go above it, oldest first. None means: post the link."""
        id_ = post_id(link)
        if id_ is None:
            return None
        post = await self.fetch_post(id_)
        if post is None:
            return None
        if post.sensitive:
            log.info("Post %s: marked sensitive, posting fixvx so Discord's content filter applies", id_)
            return None
        if post.quote_id:
            post.quote = await self.fetch_post(post.quote_id, lenient=True) or post.quote
        main = build_embeds(post)
        source = media_post(post)
        videos = source.videos if source else []
        if len(main) > max_embeds or len(videos) > max_files:
            log.info("Post %s: too many photos or videos for one reply, posting fixvx", id_)
            return None
        above, more = await self.context_posts(post, max_embeds - len(main), source) if context else ([], None)
        if post.quote is not None and any(p is post.quote for p in above):
            main = build_embeds(post, show_quote=False)  # the quote has a card of its own above
        embeds = [card for p in above for card in context_cards(p, media_shown=p is source)] + main
        files, size, kinds = [], 0, []
        for n, video in enumerate(videos, 1):
            data = None
            for url in video.urls:  # best quality that fits
                data = await self.download(url, max_bytes - size)
                if data is not None:
                    break
            if data is None:
                log.info("Post %s: video can't be downloaded within the %s upload limit, posting fixvx",
                         id_, human_size(max_bytes - size))
                return None
            name = f"x-{source.id}-{n}"
            gif = await mp4_to_gif(data) if video.gif else None
            if gif is not None and len(gif) <= max_bytes - size:
                data, name = gif, f"{name}.gif"
                kinds.append(f"GIF {human_size(len(data))}")
                if main[0].image.url is None:
                    # Shown inside the embed, where Discord loops it, rather than as a separate attachment.
                    main[0].set_image(url=f"attachment://{name}")
            else:
                # No ffmpeg, or the GIF is too big: the MP4 still plays, it just doesn't loop.
                if video.gif:
                    why = "no ffmpeg" if FFMPEG is None else "conversion failed" if gif is None else f"GIF too big ({human_size(len(gif))})"
                    log.info("Post %s: %s, uploading the GIF as an MP4 that won't loop", id_, why)
                name = f"{name}.mp4"
                kinds.append(f"{'GIF as MP4' if video.gif else 'video'} {human_size(len(data))}")
            size += len(data)
            files.append(discord.File(io.BytesIO(data), filename=name))
        if source and source.photos:
            kinds.append(f"{len(source.photos[:MAX_PHOTOS])} photo{'s' if len(source.photos) > 1 else ''}")
        if source is not None and source is not post:
            kinds.append("media from the quoted post")
        if post.translated_from:
            kinds.append(f"translated from {language_name(post.translated_from)}")
        if post.reply_to_id:
            kinds.append(f"replies to post {post.reply_to_id}")
        if post.quote is not None:
            further = ", which quotes another" if post.quote.quote_id else ", which is a reply" if post.quote.reply_to_id else ""
            kinds.append(f"quotes post {post.quote.id}{further}")
        if above:
            kinds.append(f"{len(above)} post{'s' if len(above) > 1 else ''} of context")
        if more:
            kinds.append(f"more on X from post {more}")
        return Rendered(post.url, embeds, files, size, ", ".join(kinds) or "text", more)

    async def context_posts(self, post: Post, room: int, shown: Post | None = None) -> tuple[list[Post], str | None]:
        """The posts to show above `post`, oldest first: the quote chain from its far end (each quoted post
        after the posts it replies to), then the posts `post` replies to. So every card replies to or quotes
        a card above it, and the linked post comes last.

        Returns posts that need at most `room` cards (a post with photos needs one per photo, except
        `shown`, whose media the linked post's card already shows), and the ID of the first post left out when there's more than fits.
        When room is short, the posts nearest to the linked post win. The quoted post is post.quote itself,
        so the caller can tell its card is there."""
        taken = 0
        more: str | None = None
        seen = {post.id}

        async def take(next_id: str, found: Post | None = None) -> Post | None:
            nonlocal taken, more
            if taken == room:
                more = more or next_id
                return None
            seen.add(next_id)
            found = found or await self.fetch_post(next_id, lenient=True)
            cards = 1 + max(0, len(context_photos(found, found is shown)) - 1) if found is not None else 0
            if found is None or taken + cards > room:
                more = more or next_id
                return None
            taken += cards
            return found

        async def parents(of: Post) -> list[Post]:
            """Up to MAX_PARENTS posts above `of`, nearest first."""
            nonlocal more
            found, next_id = [], of.reply_to_id
            while next_id and next_id not in seen:
                if len(found) == MAX_PARENTS:
                    more = more or next_id
                    break
                parent = await take(next_id)
                if parent is None:
                    break
                found.append(parent)
                next_id = parent.reply_to_id
            return found

        # Nearest first: the quoted post, then what the linked post replies to, then further out.
        chain: list[tuple[Post, list[Post]]] = []
        first = await take(post.quote_id, post.quote) if post.quote_id else None
        own_parents = await parents(post)
        if first is not None:
            chain.append((first, await parents(first)))
            next_id = first.quote_id
            while next_id and next_id not in seen:
                quoted = await take(next_id)
                if quoted is None:
                    break
                chain[-1][0].quote = quoted  # name it from its own answer in the "Quoting" line
                chain.append((quoted, await parents(quoted)))
                next_id = quoted.quote_id
        ordered: list[Post] = []
        for quoted, its_parents in reversed(chain):
            ordered += its_parents[::-1] + [quoted]
        return ordered + own_parents[::-1], more
