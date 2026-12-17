import getpass
import logging
import re
import os
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

import discord
from discord import app_commands
from dotenv import load_dotenv

from .cleaner import DEFAULT_INSTAGRAM_FIX_HOST, extract_urls, find_cleanable_links_async
from .notify import (
    MAX_BUNDLE_SECONDS, Reaction, ReactionBundler, SettingsStore,
    format_reactions, format_reply, format_settings,
)
from .server_settings import ServerSettings, ServerSettingsStore, format_server_settings
from .shortlinks import ShortLinkExpander, short_link_target
from .igmedia import IgMedia
from .xmedia import MAX_EMBEDS, MAX_FILES, XMedia, post_id

# The repo root, one level above this package: .env, .env.example and data/ live there.
ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
ENV_EXAMPLE = ROOT / ".env.example"
TOKEN_PLACEHOLDER = "your-bot-token-here"

load_dotenv(ENV_FILE)

TOKEN = os.environ.get("DISCORD_TOKEN")
FIX_X = os.environ.get("FIX_X_LINKS", "true").lower() == "true"
FIX_INSTAGRAM = os.environ.get("FIX_INSTAGRAM_LINKS", "true").lower() == "true"
INSTAGRAM_FIX_HOST = os.environ.get("INSTAGRAM_FIX_HOST", "").strip() or DEFAULT_INSTAGRAM_FIX_HOST
SUPPRESS_ORIGINAL_EMBEDS = os.environ.get("SUPPRESS_ORIGINAL_EMBEDS", "true").lower() == "true"
EXPAND_SHORT_LINKS = os.environ.get("EXPAND_SHORT_LINKS", "true").lower() == "true"
# Post X links as Linx's own embed from the FxEmbed API, with GIFs and videos uploaded. Falls back to fixvx.
X_API_EMBEDS = os.environ.get("X_API_EMBEDS", "true").lower() == "true"
# Post Instagram links as Linx's own embed, read with yt-dlp, with photos and videos uploaded. Falls back to the fixer link.
INSTAGRAM_EMBEDS = os.environ.get("INSTAGRAM_EMBEDS", "true").lower() == "true"
DM_UPLOAD_LIMIT = 10 * 1024 * 1024
DATA_DIR = Path(os.environ.get("LINX_DATA_DIR", ROOT / "data"))
# The environment sets each server's defaults; /server settings overrides them per server.
DEFAULT_SERVER_SETTINGS = ServerSettings(
    fix_x_links=FIX_X, fix_instagram_links=FIX_INSTAGRAM, expand_short_links=EXPAND_SHORT_LINKS, hide_original_embeds=SUPPRESS_ORIGINAL_EMBEDS,
)
DELETE_EMOJI = "❌"
UNROLL_EMOJI = "🧵"
# The clean post link at the top of Linx's X replies, which 🧵 unrolls.
CLEAN_POST_RE = re.compile(r"https://x\.com/([A-Za-z0-9_]{1,15})/status/(\d{2,20})")

log = logging.getLogger("linx")

intents = discord.Intents.default()
intents.message_content = True


class LinxBot(discord.Client):
    def __init__(self) -> None:
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.expander = ShortLinkExpander() if EXPAND_SHORT_LINKS else None
        self.xmedia = XMedia() if X_API_EMBEDS else None
        self.igmedia = IgMedia(INSTAGRAM_FIX_HOST) if INSTAGRAM_EMBEDS and IgMedia.available() else None
        self.unrolling: set[int] = set()  # replies being unrolled, so a second 🧵 doesn't do it twice
        self.settings = SettingsStore(DATA_DIR / "linx.db")
        self.server_settings = ServerSettingsStore(DATA_DIR / "linx.db", DEFAULT_SERVER_SETTINGS)
        self.bundler = ReactionBundler(self.send_reaction_bundle)
        # message id -> id of the person a Linx post was made for (None: not one of Linx's link posts)
        self._owners: OrderedDict[int, int | None] = OrderedDict()

    async def setup_hook(self) -> None:
        await self.tree.sync()

    async def close(self) -> None:
        if self.expander:
            await self.expander.close()
        if self.xmedia:
            await self.xmedia.close()
        if self.igmedia:
            await self.igmedia.close()
        self.bundler.cancel_all()
        self.settings.close()
        self.server_settings.close()
        await super().close()

    async def clean_links(self, text: str, settings: ServerSettings) -> list[str]:
        expand = self.expander if settings.expand_short_links else None
        instagram_host = INSTAGRAM_FIX_HOST if settings.fix_instagram_links else None
        return await find_cleanable_links_async(
            text, fix_x=settings.fix_x_links, expand=expand, instagram_host=instagram_host
        )

    def remember_owner(self, message_id: int, owner_id: int) -> None:
        self._owners[message_id] = owner_id
        if len(self._owners) > 2000:
            self._owners.popitem(last=False)

    async def owner_of(self, channel_id: int, message_id: int, message: discord.Message | None = None) -> int | None:
        """The person a Linx link post was made for: whoever ran /clean, or whoever posted the link
        Linx replied to. None if the message isn't one of Linx's link posts."""
        if message_id in self._owners:
            return self._owners[message_id]
        channel = None
        if message is None:
            message = discord.utils.get(self.cached_messages, id=message_id)
        if message is None:
            channel = self.get_channel(channel_id) or await self.fetch_channel(channel_id)
            message = await channel.fetch_message(message_id)

        owner = None
        if message.author.id == self.user.id:
            if message.interaction_metadata is not None:
                owner = message.interaction_metadata.user.id
            elif message.reference is not None and message.reference.message_id is not None:
                original = message.reference.resolved
                if not isinstance(original, discord.Message):
                    # Not included (e.g. we were given a reply-to-a-reply); look it up.
                    try:
                        channel = channel or self.get_channel(channel_id) or await self.fetch_channel(channel_id)
                        original = await channel.fetch_message(message.reference.message_id)
                    except discord.NotFound:
                        original = None
                if isinstance(original, discord.Message) and not original.author.bot:
                    owner = original.author.id

        self.remember_owner(message_id, owner)
        return owner

    async def delete_post(self, channel_id: int, message_id: int) -> None:
        """Delete one of Linx's link posts. For an automatic reply, bring back the original
        message's embed, since Linx hid it."""
        channel = self.get_channel(channel_id) or await self.fetch_channel(channel_id)
        post = await channel.fetch_message(message_id)
        ref = post.reference
        if post.interaction_metadata is None and ref is not None and ref.message_id is not None:
            try:
                original = await channel.fetch_message(ref.message_id)
                if original.flags.suppress_embeds:
                    await original.edit(suppress=False)
            except discord.HTTPException:
                pass
        await post.delete()
        self._owners.pop(message_id, None)

    async def dm(self, user_id: int, text: str) -> None:
        try:
            user = self.get_user(user_id) or await self.fetch_user(user_id)
            await user.send(text, allowed_mentions=discord.AllowedMentions.none())
        except (discord.Forbidden, discord.HTTPException) as exc:
            log.info("Could not DM %s: %s", user_id, exc)

    async def send_reaction_bundle(self, user_id: int, context: tuple[str, str], reactions: list[Reaction]) -> None:
        where, jump_url = context
        await self.dm(user_id, format_reactions(reactions, where, jump_url))


client = LinxBot()


@client.event
async def on_ready() -> None:
    log.info("Logged in as %s (defaults: %s)", client.user, DEFAULT_SERVER_SETTINGS)
    permissions = discord.Permissions(
        view_channel=True,
        send_messages=True,
        read_message_history=True,
        embed_links=True,
        attach_files=True,
        manage_messages=True,
        add_reactions=True,
    )
    invite = discord.utils.oauth_url(
        client.application_id, permissions=permissions, scopes=("bot", "applications.commands")
    )
    user_install = (
        f"https://discord.com/oauth2/authorize?client_id={client.application_id}"
        "&integration_type=1&scope=applications.commands"
    )
    print(
        f"\nLinx is running! To add it to a server, open this link:\n{invite}\n"
        f"To add it to your own account (use /clean anywhere), open this one:\n{user_install}\n",
        flush=True,
    )


def where(channel, guild) -> str:
    """Server and channel names for the log."""
    if guild is None:
        return "a DM"
    name = getattr(channel, "name", None)
    return f"{guild.name} #{name}" if name else f"{guild.name} <#{getattr(channel, 'id', '?')}>"


def describe_link(link: str) -> str:
    """A link for the log: the X post ID or the site, not the whole link."""
    id_ = post_id(link)
    if id_:
        return f"fixvx link for post {id_}"
    host = urlsplit(link.strip("|<>")).hostname or "?"
    return f"{host} link"


async def add_delete_reaction(message: discord.Message) -> None:
    try:
        await message.add_reaction(DELETE_EMOJI)
    except discord.HTTPException:
        pass  # No Add Reactions permission there


@client.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot:
        return

    await relay_reply(message)

    settings = client.server_settings.get(message.guild.id if message.guild else None)
    if not settings.auto_clean or settings.ignores(message.channel):
        return

    links = await client.clean_links(message.content, settings)
    if not links:
        return

    reply = await reply_with_links(client, message, links, settings)
    client.remember_owner(reply.id, message.author.id)
    if settings.delete_reaction and message.guild is not None:
        await add_delete_reaction(reply)

    # Hide the original embeds so the chat isn't doubled up. Needs Manage Messages.
    if settings.hide_original_embeds and message.guild is not None:
        try:
            await message.edit(suppress=True)
        except discord.Forbidden:
            log.info("No Manage Messages permission in %s, so the original embed stays", where(message.channel, message.guild))


def embed_site(bot: LinxBot, link: str, settings: ServerSettings) -> str | None:
    """"X" or "Instagram" when Linx can make its own embed for this link, else None."""
    if bot.xmedia is not None and settings.fix_x_links and post_id(link):
        return "X"
    if bot.igmedia is not None and settings.fix_instagram_links and bot.igmedia.post_link(link):
        return "Instagram"
    return None


async def reply_with_links(bot: LinxBot, message: discord.Message, links: list[str], settings: ServerSettings) -> discord.Message:
    """Reply with the cleaned links. X and Instagram post links become Linx's own embed with uploaded
    media, plus the clean link in <...> so Discord doesn't add its own preview. Any link it can't show
    stays a link (fixvx for X, the embed-fixer site for Instagram)."""
    place = where(message.channel, message.guild)
    sites = [embed_site(bot, link, settings) for link in links]
    if not any(sites):
        return await plain_reply(message, links, place)
    if message.guild is not None:
        allowed = message.channel.permissions_for(message.guild.me)
        missing = [name for name, ok in (("Embed Links", allowed.embed_links), ("Attach Files", allowed.attach_files)) if not ok]
        if missing:
            log.info("No %s permission in %s, posting links instead of Linx's own embeds", " or ".join(missing), place)
            return await plain_reply(message, links, place)

    budget = message.guild.filesize_limit if message.guild is not None else DM_UPLOAD_LIMIT
    if links == [links[0]] and sites[0] == "X":
        return await reply_with_thread(bot, message, links[0], budget, place)
    lines, embeds, files, size, done = [], [], [], 0, []
    # With several links, each X card shows its quote inside it, and other links keep Discord's preview.
    async with message.channel.typing():
        for link, site in zip(links, sites):
            rendered = None
            room = (budget - size, MAX_EMBEDS - len(embeds), MAX_FILES - len(files))
            if site == "X":
                rendered = await bot.xmedia.render(link, *room)
            elif site == "Instagram":
                rendered = await bot.igmedia.render(link, *room)
            if rendered is None:
                lines.append(link)
                done.append(describe_link(link))
            else:
                lines.append(f"<{rendered.link}>")
                embeds += rendered.embeds
                files += rendered.files
                size += rendered.size
                post = post_id(link) if site == "X" else bot.igmedia.post_link(link)[1]
                done.append(f"{site} embed for post {post} ({rendered.kind})")
    if not embeds:
        return await plain_reply(message, links, place)
    try:
        reply = await message.reply("\n".join(lines), embeds=embeds, files=files, mention_author=False)
    except discord.HTTPException as exc:  # e.g. upload too large after all
        log.info("Could not post Linx's own embeds in %s, posting links instead: %s", place, exc)
        return await plain_reply(message, links, place)
    log.info("Replied to %s in %s: %s", message.id, place, "; ".join(done))
    return reply


async def reply_with_thread(bot: LinxBot, message: discord.Message, link: str, budget: int, place: str) -> discord.Message:
    """Reply to a message with one X post link: a box for each post it quotes and replies to, oldest
    first, then the post itself. Its fixvx link if that can't be done."""
    async with message.channel.typing():
        thread = await bot.xmedia.render_thread(link, budget)
    if thread is None:
        return await plain_reply(message, [link], place)
    try:
        reply = await message.reply(view=thread.view, files=thread.files, mention_author=False)
    except discord.HTTPException as exc:
        log.info("Could not post Linx's own embed in %s, posting the link instead: %s", place, exc)
        return await plain_reply(message, [link], place)
    log.info("Replied to %s in %s: X embed for post %s (%s)", message.id, place, post_id(link), thread.kind)
    if thread.more:
        try:
            await reply.add_reaction(UNROLL_EMOJI)
        except discord.HTTPException:
            pass  # No Add Reactions permission there
    return reply


async def unroll(payload: discord.RawReactionActionEvent) -> None:
    """When someone reacts 🧵 on a Linx X reply that offers it, edit the reply to show the whole conversation."""
    if payload.user_id == client.user.id or payload.message_author_id not in (None, client.user.id):
        return
    if payload.message_id in client.unrolling:
        return
    client.unrolling.add(payload.message_id)
    try:
        channel = client.get_channel(payload.channel_id) or await client.fetch_channel(payload.channel_id)
        message = await channel.fetch_message(payload.message_id)
        if message.author.id != client.user.id or not any(str(r.emoji) == UNROLL_EMOJI and r.me for r in message.reactions):
            return  # not Linx's, or unrolled already
        top = next((c.content for c in message.components if getattr(c, "content", None)), "")
        found = CLEAN_POST_RE.match(top)
        if found is None:
            return
        guild = message.guild
        budget = guild.filesize_limit if guild is not None else DM_UPLOAD_LIMIT
        async with channel.typing():
            thread = await client.xmedia.render_thread(f"https://fixvx.com/{found[1]}/status/{found[2]}", budget, full=True)
        place = where(channel, guild)
        if thread is None:
            log.info("Could not unroll post %s in %s", found[2], place)
            return
        await message.edit(view=thread.view, attachments=thread.files)
        log.info("Unrolled post %s in %s for %s: %s", found[2], place, payload.member or payload.user_id, thread.kind)
        await message.remove_reaction(UNROLL_EMOJI, client.user)
        if guild is not None:
            try:
                await message.remove_reaction(UNROLL_EMOJI, discord.Object(payload.user_id))
            except discord.HTTPException:
                pass  # needs Manage Messages
    except discord.HTTPException as exc:
        log.info("Could not unroll %s: %s", payload.message_id, exc)
    finally:
        client.unrolling.discard(payload.message_id)


async def plain_reply(message: discord.Message, links: list[str], place: str) -> discord.Message:
    reply = await message.reply("\n".join(links), mention_author=False)
    log.info("Replied to %s in %s: %s", message.id, place, "; ".join(describe_link(link) for link in links))
    return reply


async def relay_reply(message: discord.Message) -> None:
    """DM the person a Linx link post was made for when someone replies to it."""
    ref = message.reference
    if ref is None or ref.message_id is None or message.guild is None:
        return
    try:
        resolved = ref.resolved if isinstance(ref.resolved, discord.Message) else None
        if resolved is not None and resolved.author.id != client.user.id:
            return
        owner = await client.owner_of(ref.channel_id, ref.message_id, resolved)
    except discord.HTTPException:
        return
    if owner is None or owner == message.author.id or not client.settings.get(owner).replies:
        return
    await client.dm(owner, format_reply(message.author.display_name, message.content, message.channel.mention, message.jump_url))


@client.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent) -> None:
    """Delete a Linx link post when the person it was made for (or a moderator) reacts ❌, and unroll an X
    reply on 🧵. Otherwise bundle reactions on it and DM them to that person."""
    if str(payload.emoji) == UNROLL_EMOJI and client.xmedia is not None:
        await unroll(payload)
        return
    if payload.guild_id is None or payload.message_author_id != client.user.id:
        return
    if payload.member is not None and payload.member.bot:
        return
    try:
        owner = await client.owner_of(payload.channel_id, payload.message_id)
    except discord.HTTPException:
        return
    if owner is None:
        return
    if str(payload.emoji) == DELETE_EMOJI and client.server_settings.get(payload.guild_id).delete_reaction:
        if payload.user_id == owner or can_manage_messages(payload):
            try:
                await client.delete_post(payload.channel_id, payload.message_id)
                who = payload.member.display_name if payload.member else payload.user_id
                log.info("Deleted reply %s in %s on %s from %s (%s)", payload.message_id,
                         where(client.get_channel(payload.channel_id), client.get_guild(payload.guild_id)),
                         DELETE_EMOJI, who, "poster" if payload.user_id == owner else "moderator")
            except discord.HTTPException as exc:
                log.info("Could not delete %s: %s", payload.message_id, exc)
            return
    if owner == payload.user_id:
        return
    settings = client.settings.get(owner)
    if not settings.reactions:
        return
    who = payload.member.display_name if payload.member else f"<@{payload.user_id}>"
    jump_url = f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{payload.message_id}"
    client.bundler.add(
        payload.message_id, owner, Reaction(str(payload.emoji), who), settings.bundle_seconds,
        context=(f"<#{payload.channel_id}>", jump_url),
    )


def can_manage_messages(payload: discord.RawReactionActionEvent) -> bool:
    channel = client.get_channel(payload.channel_id)
    if channel is None or payload.member is None:
        return False
    return channel.permissions_for(payload.member).manage_messages


async def post_cleaned(interaction: discord.Interaction, text: str, nothing_to_clean: str) -> None:
    """Answer a /clean or "Clean links" with the cleaned links. Also works where Linx is only
    installed on someone's account, not in the server."""
    settings = client.server_settings.get(interaction.guild_id)
    # Expanding short links can outlast Discord's 3-second reply window, so defer for those.
    if client.expander and settings.expand_short_links and any(short_link_target(url) for url in extract_urls(text)):
        await interaction.response.defer()
        links = await client.clean_links(text, settings)
        if not links:
            await interaction.followup.send("Couldn't expand or clean that link.")
            return
        post = await interaction.followup.send("\n".join(links), wait=True)
    else:
        links = await client.clean_links(text, settings)
        if not links:
            await interaction.response.send_message(nothing_to_clean, ephemeral=True)
            return
        await interaction.response.send_message("\n".join(links))
        post = await interaction.original_response()

    log.info("Posted a %s result in %s for %s: %s",
             "Clean links" if interaction.command and interaction.command.name == "Clean links" else "/clean",
             where(interaction.channel, interaction.guild) if interaction.guild else "a DM or a server Linx isn't in",
             interaction.user, "; ".join(describe_link(link) for link in links))

    # Reactions only reach Linx in servers it's a member of.
    if settings.delete_reaction and interaction.guild_id and client.get_guild(interaction.guild_id):
        await add_delete_reaction(post)


ANYWHERE = dict(guilds=True, dms=True, private_channels=True)


@client.tree.command(name="clean", description="Remove tracking from a link, and fix X and Instagram links so they embed")
@app_commands.describe(link="The link or text containing links to clean")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(**ANYWHERE)
async def clean(interaction: discord.Interaction, link: str) -> None:
    await post_cleaned(interaction, link, "Nothing to clean in that link.")


@client.tree.context_menu(name="Clean links")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(**ANYWHERE)
async def clean_message(interaction: discord.Interaction, message: discord.Message) -> None:
    await post_cleaned(interaction, message.content, "No links to clean in that message.")


server = app_commands.Group(
    name="server", description="Linx settings for this server",
    allowed_installs=app_commands.AppInstallationType(guild=True, user=False),
    allowed_contexts=app_commands.AppCommandContext(guild=True, dm_channel=False, private_channel=False),
    default_permissions=discord.Permissions(manage_guild=True),
)
client.tree.add_command(server)


@server.command(name="settings", description="Show or change how Linx behaves in this server")
@app_commands.describe(
    auto_clean="Reply to links people post with a cleaned version (/clean always works)",
    fix_x_links="Rewrite x.com and twitter.com post links to fixvx.com so they embed",
    fix_instagram_links="Rewrite Instagram post and reel links to an embed-fixer site so they embed",
    expand_short_links="Follow short links like bit.ly and amzn.to so the real link can be cleaned",
    hide_original_embeds="Hide the embed on the original message after replying",
    delete_reaction="Add a ❌ the poster (or a moderator) can click to delete Linx's reply",
)
async def server_settings_command(
    interaction: discord.Interaction,
    auto_clean: bool | None = None,
    fix_x_links: bool | None = None,
    fix_instagram_links: bool | None = None,
    expand_short_links: bool | None = None,
    hide_original_embeds: bool | None = None,
    delete_reaction: bool | None = None,
) -> None:
    changes = {k: v for k, v in {
        "auto_clean": auto_clean, "fix_x_links": fix_x_links, "fix_instagram_links": fix_instagram_links,
        "expand_short_links": expand_short_links,
        "hide_original_embeds": hide_original_embeds, "delete_reaction": delete_reaction,
    }.items() if v is not None}
    store = client.server_settings
    settings = store.update(interaction.guild_id, **changes) if changes else store.get(interaction.guild_id)
    await interaction.response.send_message(format_server_settings(settings), ephemeral=True)


@server.command(name="ignore-channel", description="Stop cleaning links automatically in a channel or category")
@app_commands.describe(channel="Channel or category (threads in it are ignored too)")
async def ignore_channel(interaction: discord.Interaction, channel: discord.abc.GuildChannel) -> None:
    settings = client.server_settings.set_ignored(interaction.guild_id, channel.id, True)
    await interaction.response.send_message(format_server_settings(settings), ephemeral=True)


@server.command(name="watch-channel", description="Clean links automatically in an ignored channel again")
@app_commands.describe(channel="Channel or category to stop ignoring")
async def watch_channel(interaction: discord.Interaction, channel: discord.abc.GuildChannel) -> None:
    settings = client.server_settings.set_ignored(interaction.guild_id, channel.id, False)
    await interaction.response.send_message(format_server_settings(settings), ephemeral=True)


@client.tree.command(name="notifications", description="Choose which DMs you get about links Linx posts for you")
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(**ANYWHERE)
@app_commands.describe(
    replies="DM me when someone replies to a link Linx posted for me",
    reactions="DM me when someone reacts to a link Linx posted for me",
    bundle_seconds="After the first reaction, wait this long and send all reactions in one DM (0 = send each right away)",
)
async def notifications(
    interaction: discord.Interaction,
    replies: bool | None = None,
    reactions: bool | None = None,
    bundle_seconds: app_commands.Range[int, 0, MAX_BUNDLE_SECONDS] | None = None,
) -> None:
    changes = {k: v for k, v in
               {"replies": replies, "reactions": reactions, "bundle_seconds": bundle_seconds}.items() if v is not None}
    user_id = interaction.user.id
    settings = client.settings.update(user_id, **changes) if changes else client.settings.get(user_id)
    await interaction.response.send_message(format_settings(settings), ephemeral=True)


def save_token(token: str) -> None:
    """Write DISCORD_TOKEN into .env, creating it from .env.example if needed."""
    source = ENV_FILE if ENV_FILE.exists() else ENV_EXAMPLE
    lines = source.read_text().splitlines() if source.exists() else []
    lines = [line for line in lines if not line.startswith("DISCORD_TOKEN=")]
    lines.insert(0, f"DISCORD_TOKEN={token}")
    ENV_FILE.write_text("\n".join(lines) + "\n")


def ask_for_token() -> str:
    print(
        "Linx needs a bot token (first-time setup).\n"
        "Get one at https://discord.com/developers/applications -> your app -> Bot -> Reset Token.\n"
        "Paste it below (it won't be shown as you type) and press Enter."
    )
    token = getpass.getpass("Bot token: ").strip()
    if not token:
        raise SystemExit("No token entered.")
    save_token(token)
    print("Saved to .env.\n")
    return token


def main() -> None:
    token = TOKEN if TOKEN and TOKEN != TOKEN_PLACEHOLDER else ask_for_token()
    try:
        client.run(token, root_logger=True)
    except discord.LoginFailure:
        save_token(TOKEN_PLACEHOLDER)
        raise SystemExit("\nThat token was rejected by Discord. Run Linx again to enter a new one.")
    except discord.PrivilegedIntentsRequired:
        raise SystemExit(
            "\nLinx needs the Message Content Intent to read links.\n"
            f"Turn it on here: https://discord.com/developers/applications/{client.application_id}/bot\n"
            "(scroll to 'Privileged Gateway Intents', enable 'Message Content Intent', save), "
            "then run Linx again."
        )

