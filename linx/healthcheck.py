"""Check that the embed-fixer sites still give Discord a preview, that yt-dlp can still read Instagram
for Linx's own Instagram embeds, and that ffmpeg is there for X GIFs. DM the bot's owner when one fails.

The unit tests never touch the network, so they can't notice a fixer site dying or Instagram blocking
yt-dlp. This asks each fixer for a known post the way Discord's preview bot does, and has yt-dlp read a
known post and reel. Run it on a schedule inside the running container:

    docker exec linx python -m linx.healthcheck            # DMs the app owner on failure
    docker exec linx python -m linx.healthcheck --no-alert # just print

When the check can't run at all (the container is down, the check hangs, or its DM fails), nothing in
the container can say so. So the systemd service that runs it has an OnFailure= handler that runs this
file on the host instead, with Linx's .env, to DM the owner what went wrong:

    python3 -m linx.healthcheck --failed-run               # from the repo root; DMs the owner that the check couldn't finish

Exit codes: 0 all checks passed, 2 a check failed (and the owner was DMed), anything else the check
couldn't finish.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass

from .cleaner import DEFAULT_INSTAGRAM_FIX_HOST, clean_url

DISCORD_UA = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
DISCORD_API = "https://discord.com/api/v10"
# Long-lived public posts. If one is ever deleted, swap in another.
X_SAMPLE = "https://x.com/jack/status/20"
INSTAGRAM_SAMPLE = "https://www.instagram.com/p/Df-OIYll1cj/"
INSTAGRAM_REEL_SAMPLE = "https://www.instagram.com/reel/Chunk8-jurw/"  # on Instagram's own account
CONTAINER = "linx"
SERVICE = "linx-healthcheck.service"
MAX_BYTES = 512 * 1024
PREVIEW_META_RE = re.compile(
    r"""<meta[^>]+(?:property|name)=["'](?:og|twitter):(?:title|description|image|video)["'][^>]*"""
    r"""content=["'][^"']+["']""",
    re.IGNORECASE,
)


@dataclass
class Fetched:
    status: int
    content_type: str
    body: str


def fetch(url: str) -> Fetched:
    request = urllib.request.Request(url, headers={"User-Agent": DISCORD_UA})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # follows redirects
            content_type = response.headers.get_content_type()
            body = response.read(MAX_BYTES) if content_type == "text/html" else b""
            return Fetched(response.status, content_type, body.decode("utf-8", "replace"))
    except urllib.error.HTTPError as error:
        return Fetched(error.code, error.headers.get_content_type(), "")


def gives_preview(page: Fetched) -> bool:
    """Discord previews a page with og/twitter tags, or media served directly (what kkinstagram does)."""
    if page.status != 200:
        return False
    if page.content_type.split("/")[0] in ("image", "video"):
        return True
    return page.content_type == "text/html" and bool(PREVIEW_META_RE.search(page.body))


def describe(page: Fetched) -> str:
    return f"HTTP {page.status}, {page.content_type or 'no content type'}"


def check(name: str, sample: str, fixed: str) -> str | None:
    """Return a problem description, or None when the fixer works."""
    try:
        page = fetch(fixed)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return f"{name}: {fixed} could not be reached ({error})."
    if gives_preview(page):
        return None
    try:
        original_ok = gives_preview(fetch(sample))
    except (urllib.error.URLError, TimeoutError, OSError):
        original_ok = True  # can't tell; blame the fixer, which is the usual culprit
    if not original_ok:
        return f"{name}: the sample post {sample} seems gone. Swap in another one in linx/healthcheck.py."
    return f"{name}: {fixed} gives Discord no preview ({describe(page)}). The fixer site may be down."


def check_instagram_reader(sample: str, video: bool) -> str | None:
    """Return a problem description, or None when yt-dlp reads `sample` with its photos (or, with
    video, a whole MP4 Linx can upload)."""
    from . import igmedia  # only here: the fixer checks don't need yt-dlp

    if igmedia.yt_dlp is None:
        return "Instagram embeds: yt-dlp isn't installed, so Linx posts the fixer link. Rebuild the image."
    version = igmedia.yt_dlp.version.__version__
    kind, code = igmedia.post_link(sample, None)
    try:
        post = igmedia.parse_info(igmedia.extract(sample), kind, code)
    except Exception as error:  # yt-dlp raises its own errors for blocked, private and deleted posts
        reason = str(error).splitlines()[0].removeprefix("ERROR: ")[:200]
        try:
            sample_ok = gives_preview(fetch(sample))
        except (urllib.error.URLError, TimeoutError, OSError):
            sample_ok = True  # can't tell; blame yt-dlp
        if not sample_ok:
            return f"Instagram embeds: the sample post {sample} seems gone. Swap in another one in linx/healthcheck.py."
        return (f"Instagram embeds: yt-dlp {version} can't read {sample} ({reason}). Instagram may be "
                f"blocking Linx, or yt-dlp needs an update: rebuild the image to get the latest one.")
    if post is None or not post.items or (video and not post.items[0].videos):
        what = "whole MP4 for the reel" if video else "photos in the post"
        return (f"Instagram embeds: yt-dlp {version} read {sample} but found no {what}. Instagram may have "
                f"changed its pages: rebuild the image to get the latest yt-dlp.")
    return None


def check_ffmpeg() -> str | None:
    if shutil.which("ffmpeg") is None:
        return "X embeds: ffmpeg is missing, so X GIFs are uploaded as MP4s that don't loop. Rebuild the image."
    return None


def run_checks() -> list[str]:
    # Same settings bot.py reads; importing bot would start a second client.
    checks = []
    if os.environ.get("FIX_X_LINKS", "true").lower() == "true":
        checks.append(("X", X_SAMPLE, clean_url(X_SAMPLE)))
    if os.environ.get("FIX_INSTAGRAM_LINKS", "true").lower() == "true":
        host = os.environ.get("INSTAGRAM_FIX_HOST", "").strip() or DEFAULT_INSTAGRAM_FIX_HOST
        checks.append(("Instagram", INSTAGRAM_SAMPLE, clean_url(INSTAGRAM_SAMPLE, instagram_host=host)))
    problems = [check(*c) for c in checks]
    if os.environ.get("FIX_X_LINKS", "true").lower() == "true" and os.environ.get("X_API_EMBEDS", "true").lower() == "true":
        problems.append(check_ffmpeg())
    if (os.environ.get("FIX_INSTAGRAM_LINKS", "true").lower() == "true"
            and os.environ.get("INSTAGRAM_EMBEDS", "true").lower() == "true"):
        problems.append(check_instagram_reader(INSTAGRAM_SAMPLE, video=False))
        problems.append(check_instagram_reader(INSTAGRAM_REEL_SAMPLE, video=True))
    return [problem for problem in problems if problem]


def discord_api(token: str, method: str, path: str, payload: dict | None = None) -> dict:
    request = urllib.request.Request(
        DISCORD_API + path, method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bot {token}", "Content-Type": "application/json",
                 "User-Agent": "DiscordBot (https://github.com/ChristopherHaklar/Linx, 1.0)"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def alert_owner(token: str, problems: list[str], title: str = "Linx health check failed") -> None:
    app = discord_api(token, "GET", "/oauth2/applications/@me")
    owner_id = (app.get("team") or {}).get("owner_user_id") or app["owner"]["id"]
    channel = discord_api(token, "POST", "/users/@me/channels", {"recipient_id": owner_id})
    text = f"**{title}**\n" + "\n".join(f"- {p}" for p in problems)
    discord_api(token, "POST", f"/channels/{channel['id']}/messages", {"content": text[:2000]})


def output(command: list[str]) -> str:
    """What a host command prints, or why it couldn't run."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"({command[0]} failed: {error})"
    return (done.stdout or done.stderr).strip()


def failed_run_report() -> list[str]:
    """Why the last scheduled check didn't finish: the container's state and the run's last log lines."""
    state = output(["docker", "inspect", "-f", "{{.State.Status}}", CONTAINER]) or "unknown"
    lines = output(["journalctl", "--user", "-u", SERVICE, "-n", "6", "-o", "cat", "--no-pager"])
    report = [f"Container `{CONTAINER}` is {state}." if "No such object" not in state
              else f"Container `{CONTAINER}` doesn't exist."]
    if lines:
        report.append("Last log lines:\n```\n" + lines[-1500:] + "\n```")
    return report


def main() -> int:
    if "--failed-run" in sys.argv:
        report = failed_run_report()
        print("\n".join(report), file=sys.stderr)
        if "--no-alert" not in sys.argv:
            alert_owner(os.environ["DISCORD_TOKEN"], report, "Linx health check couldn't finish")
        return 0
    problems = run_checks()
    if not problems:
        print("All checks passed: the embed fixers give Discord a preview, and Linx's own embeds have what they need.")
        return 0
    print("\n".join(problems), file=sys.stderr)
    if "--no-alert" not in sys.argv:
        alert_owner(os.environ["DISCORD_TOKEN"], problems)
    # 2, not 1: a check failed and the owner was told. A crash exits 1, which the systemd service treats
    # as a run that couldn't finish and reports with --failed-run.
    return 2


if __name__ == "__main__":
    sys.exit(main())
