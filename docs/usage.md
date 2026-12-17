# Using Linx

## Server settings

People with the **Manage Server** permission control Linx in their server. Linx shows the settings in private replies, so other people do not see them.

- `/server settings` shows the current settings. To change a setting, give its option:
  - `auto_clean`: reply to links that people post. When this is off, Linx answers only `/clean` and **Clean links**.
  - `fix_x_links`: change X links to fixvx.
  - `fix_instagram_links`: change Instagram post and reel links to the embed-fixer site.
  - `expand_short_links`: expand short links such as `bit.ly`.
  - `hide_original_embeds`: hide the embed on the original message after Linx replies.
  - `delete_reaction`: the ❌ reaction. See [Deleting Linx's reply](#deleting-linxs-reply).
- `/server ignore-channel` stops automatic cleaning in a channel or in a full category. Threads use the setting of their channel. `/clean` still works in an ignored channel.
- `/server watch-channel` starts automatic cleaning again in an ignored channel.

`FIX_X_LINKS`, `FIX_INSTAGRAM_LINKS`, `EXPAND_SHORT_LINKS` and `SUPPRESS_ORIGINAL_EMBEDS` set the default for each server that did not change that setting. `EXPAND_SHORT_LINKS=false` disables expansion in all servers.

## Deleting Linx's reply

Linx adds a ❌ reaction to each link that it posts in a server. These people can click it:

- the person that Linx posted the link for
- people with the **Manage Messages** permission in that channel

When one of them clicks ❌, Linx deletes its post. Linx also restores the embed on the original message.

Linx needs the **Add Reactions** permission for this. Servers that added Linx before this release must give Linx this permission. Or they can invite Linx again with the new invite link.

## Unrolling an X conversation

When an X post is part of a longer conversation (it replies to a post, or the post it quotes quotes or replies to another), Linx adds a 🧵 reaction to its reply. Anyone can click it. Linx then edits its reply to show the whole conversation, oldest post first, with the linked post last. Then Linx removes the 🧵, so each reply unrolls only once. See [X and Instagram embeds](embeds.md#x--twitter).

The 🧵 also works in DMs with Linx. To remove the 🧵 of the person who clicked it, Linx needs the **Manage Messages** permission. In DMs, only Linx's own 🧵 goes away.

## Using Linx where it is not installed

When Linx is on your account ([Setup](setup.md) step 5), `/clean` and **Clean links** work in all servers and in DMs. Linx is not a member of those servers, so Linx cannot do these things there:

- clean links automatically
- hide embeds
- add the ❌ and 🧵 reactions
- send notifications

Some servers do not let outside apps post public messages. In those servers, Linx sends a private reply that only you can see.

## Reply and reaction notifications

When Linx posts a clean link for a person, replies and reactions to the post go to Linx, not to that person. So Linx sends them to that person by DM:

- For `/clean` and **Clean links**, notifications go to the person who used the command.
- For automatic replies, notifications go to the person who posted the original link.

Linx sends the two types of notification differently:

- **Replies:** Linx sends each reply immediately, with the reply text and a link to it.
- **Reactions:** Linx collects reactions into a bundle. After the first reaction, Linx waits 30 seconds. Then it sends all reactions from that period in one DM. A reaction after that starts a new bundle.

Each person controls their own notifications with `/notifications`. Without options, it shows the current settings.

- `/notifications replies:False` disables reply notifications. `/notifications reactions:False` disables reaction notifications. To disable all notifications, set both to `False`.
- `/notifications bundle_seconds:120` changes the bundle period. The range is 0 to 3600 seconds. With 0, Linx sends each reaction immediately.

Linx stores the settings in `data/linx.db` (or `$LINX_DATA_DIR/linx.db`). People who block DMs from server members do not get notifications.
