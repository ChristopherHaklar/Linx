"""Build Linx's own embed for an Instagram post or reel, the way xmedia.py does for X.

Instagram has no free API, so Linx reads public posts with yt-dlp, which needs no login: the author,
caption, likes, comments, date, and each photo or video of the post. Reels come as ready-made MP4s with
sound, which Linx uploads so Discord always plays them. Photos are uploaded too and shown in the card, all of
them up to Discord's 10, in galleries of 4:
Instagram's image links are signed and expire within days, so linking them would leave old cards blank.

When yt-dlp fails (Instagram blocks clients that aren't logged in when they ask too often, and changes
its pages often enough that yt-dlp needs regular updates), the caller posts the embed-fixer link as before.
"""

import asyncio
import io
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

import aiohttp
import discord

from .xmedia import DESCRIPTION_LIMIT, MAX_PHOTOS, Rendered, cut, human_size, short_number

try:
    import yt_dlp
except ImportError:  # Linx still runs; Instagram links just stay embed-fixer links
    yt_dlp = None

log = logging.getLogger("linx")

EMBED_COLOR = 0xE1306C  # Instagram pink
FETCH_TIMEOUT = 20  # seconds for yt-dlp to read the post
DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=60, sock_read=15)
# Only download media from Instagram's own CDN.
MEDIA_HOST_RE = re.compile(r"https://[a-z0-9.-]+\.(?:cdninstagram\.com|fbcdn\.net)/", re.IGNORECASE)
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}
POST_PATH_RE = re.compile(r"/(?:[^/]+/)?(p|reels?|tv)/([A-Za-z0-9_-]{5,40})/?")
# The photo size Instagram itself shows: at most 1080px, uncropped. The original can be 2 MB or more.
DISPLAY_SIZE_RE = re.compile(r"[?&]stp=[^&]*_p1080x1080")


@dataclass
class Item:
    """One photo or video of a post. A video lists its MP4s best first."""
    photo: str | None = None
    videos: list[str] = field(default_factory=list)


@dataclass
class IgPost:
    code: str
    url: str  # the post's clean instagram.com link
    handle: str
    author_name: str
    caption: str
    likes: int | None
    comments: int | None
    timestamp: int | None
    items: list[Item]
    headers: dict[str, str] = field(default_factory=dict)  # what yt-dlp sends, for the downloads


def post_link(link: str, fix_host: str | None) -> tuple[str, str] | None:
    """(path kind, shortcode) when `link` is a plain Instagram post or reel link (not spoilered, not
    wrapped in <...>), on instagram.com or the embed-fixer site."""
    parts = urlsplit(link)
    hosts = INSTAGRAM_HOSTS | ({fix_host.lower()} if fix_host else set())
    if parts.scheme != "https" or (parts.hostname or "") not in hosts or parts.query or parts.fragment:
        return None
    match = POST_PATH_RE.fullmatch(parts.path)
    if match is None:
        return None
    kind = "reel" if match.group(1).startswith("reel") else match.group(1)
    return kind, match.group(2)


def parse_info(info: dict, kind: str, code: str) -> IgPost | None:
    """A post from yt-dlp's answer, or None when it has a video Linx can't upload as one file (only
    separate video and audio streams)."""
    entries = info.get("entries") or [info]
    items = []
    for entry in entries:
        formats = entry.get("formats") or []
        if formats:
            # Instagram's DASH streams (dash-…) are video or audio only; the others are whole MP4s.
            whole = [f["url"] for f in formats
                     if f.get("url") and f.get("ext") == "mp4" and not str(f.get("format_id", "")).startswith("dash-")]
            if not whole:
                return None
            items.append(Item(videos=whole[::-1]))  # yt-dlp lists worst first
        elif entry.get("thumbnail"):
            sizes = [t["url"] for t in entry.get("thumbnails") or [] if DISPLAY_SIZE_RE.search(t.get("url", ""))]
            items.append(Item(photo=sizes[0] if sizes else entry["thumbnail"]))
    handle = info.get("channel") or entries[0].get("channel") or ""
    return IgPost(
        code=code,
        url=f"https://www.instagram.com/{kind}/{code}/",
        handle=handle,
        author_name=info.get("uploader") or handle,
        caption=(info.get("description") or "").strip(),
        likes=info.get("like_count"),
        comments=info.get("comment_count"),
        timestamp=info.get("timestamp"),
        items=items,
        headers=dict(info.get("http_headers") or {}),
    )


class QuietLogger:
    """yt-dlp prints its errors to stderr even when quiet; Linx logs its own one-line reason instead."""

    def debug(self, msg: str) -> None:
        pass

    info = warning = error = debug


def extract(url: str) -> dict:
    options = {
        "quiet": True, "no_warnings": True, "skip_download": True, "ignore_no_formats_error": True,
        "socket_timeout": 10, "logger": QuietLogger(),
    }
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


def build_embed(post: IgPost, note: str) -> discord.Embed:
    description = cut(post.caption, DESCRIPTION_LIMIT - (len(note) + 2 if note else 0))
    description = "\n\n".join(part for part in (description, note) if part)
    embed = discord.Embed(description=description or None, url=post.url, color=EMBED_COLOR)
    name = f"{post.author_name} (@{post.handle})" if post.author_name != post.handle else f"@{post.handle}"
    embed.set_author(name=name, url=f"https://www.instagram.com/{post.handle}/" if post.handle else post.url)
    stats = [f"❤️ {short_number(post.likes)}"] if post.likes is not None else []
    stats += [f"💬 {short_number(post.comments)}"] if post.comments is not None else []
    embed.set_footer(text="   ".join(["Instagram", *stats]) if stats else "Instagram")
    if post.timestamp:
        embed.timestamp = datetime.fromtimestamp(post.timestamp, tz=timezone.utc)
    return embed


class IgMedia:
    def __init__(self, fix_host: str | None = None) -> None:
        self.fix_host = fix_host
        self._session: aiohttp.ClientSession | None = None

    @staticmethod
    def available() -> bool:
        return yt_dlp is not None

    def post_link(self, link: str) -> tuple[str, str] | None:
        return post_link(link, self.fix_host)

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def fetch_post(self, kind: str, code: str) -> IgPost | None:
        url = f"https://www.instagram.com/{kind}/{code}/"
        try:
            info = await asyncio.wait_for(asyncio.to_thread(extract, url), FETCH_TIMEOUT)
        except TimeoutError:
            log.info("Instagram post %s: yt-dlp took over %ss, posting the embed-fixer link", code, FETCH_TIMEOUT)
            return None
        except Exception as exc:  # yt-dlp raises its own errors for private, deleted and blocked posts
            reason = str(exc).splitlines()[0].removeprefix("ERROR: ")[:200]
            log.info("Instagram post %s: yt-dlp failed (%s), posting the embed-fixer link", code, reason)
            return None
        post = parse_info(info, kind, code)
        if post is None:
            log.info("Instagram post %s: its video only comes as separate video and audio, posting the embed-fixer link", code)
        return post

    async def download(self, url: str, max_bytes: int, headers: dict[str, str]) -> bytes | None:
        """The file, or None if it can't be fetched or is bigger than max_bytes."""
        if not MEDIA_HOST_RE.match(url) or max_bytes <= 0:
            return None
        try:
            async with self.session().get(url, headers=headers, timeout=DOWNLOAD_TIMEOUT) as response:
                if response.status != 200 or (response.content_length or 0) > max_bytes:
                    return None
                body = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    body += chunk
                    if len(body) > max_bytes:
                        return None
                return bytes(body)
        except (aiohttp.ClientError, TimeoutError) as exc:
            log.info("Could not download %s: %r", url.split("?")[0], exc)
            return None

    async def render(self, link: str, max_bytes: int, max_embeds: int, max_files: int) -> Rendered | None:
        """Linx's own card for an Instagram post or reel link, with its photos and videos uploaded. Photos
        show in galleries of 4, up to max_embeds of them. What doesn't fit is linked instead. None means:
        post the link."""
        found = self.post_link(link)
        if found is None or yt_dlp is None or max_embeds < 1:
            return None
        kind, code = found
        post = await self.fetch_post(kind, code)
        if post is None:
            return None
        files: list[discord.File] = []
        photos: list[str] = []  # attachment:// names, in order
        size, left, kinds = 0, 0, []
        photo_bytes = 0
        for n, item in enumerate(post.items, 1):
            data = name = None
            room = max_bytes - size
            if len(files) < max_files and (item.videos or len(photos) < max_embeds):  # one card per photo
                for url in item.videos or [item.photo]:  # best quality that fits
                    data = await self.download(url, room, post.headers)
                    if data is not None:
                        break
            if data is None:
                left += 1
                continue
            name = f"ig-{code}-{n}.{'mp4' if item.videos else 'jpg'}"
            files.append(discord.File(io.BytesIO(data), filename=name))
            size += len(data)
            if item.videos:
                kinds.append(f"video {human_size(len(data))}")
            else:
                photos.append(name)
                photo_bytes += len(data)
        if post.items and not files:
            log.info("Instagram post %s: its media doesn't fit the %s upload limit, posting the embed-fixer link",
                     code, human_size(max_bytes))
            return None
        if photos:
            kinds.append(f"{len(photos)} photo{'s' if len(photos) > 1 else ''} {human_size(photo_bytes)}")
        note = f"[+{left} more on Instagram]({post.url})" if left else ""
        if left:
            kinds.append(f"{left} more on Instagram")
        embed = build_embed(post, note)
        embeds = [embed]
        for i, name in enumerate(photos):
            # Discord shows up to 4 images of embeds that share a URL as one gallery, so each next 4 photos
            # get a URL of their own (the post's, pointing at that photo) and form the next gallery.
            group = i // MAX_PHOTOS
            url = post.url if group == 0 else f"{post.url}?img_index={group * MAX_PHOTOS + 1}"
            target = embed if i == 0 else discord.Embed(url=url, color=EMBED_COLOR)
            target.set_image(url=f"attachment://{name}")
            if i:
                embeds.append(target)
        return Rendered(post.url, embeds, files, size, ", ".join(kinds) or "text")
