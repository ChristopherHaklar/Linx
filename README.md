# Linx

![Linx](branding/banner.png)

Linx is a Discord bot that reads messages for links. It removes tracking parameters, such as `utm_*`, `fbclid`, `si` and `?s=20&t=...`. It also changes X and Instagram links to embed-fixer sites, so Discord shows a full embed for them.

When a message has a link that Linx can clean, Linx replies with the clean version. Linx can also hide the embed on the original message. To clean a link yourself, use the `/clean <link>` slash command. You can also right-click a message and select **Apps → Clean links**.

## What Linx does

- **Removes tracking** from links on about 20 sites, plus about 150 tracking parameters on all sites. Linx keeps parameters that it does not know. → [What Linx cleans](docs/cleaning.md)
- **Opens redirect wrappers and short links**, such as `google.com/url?q=` and `bit.ly`, and shows the real destination.
- **Makes its own X and Instagram embeds**, with each post's photos and videos. For X, the embed also shows the post that the linked post quotes, and a 🧵 reaction unrolls the whole conversation. → [X and Instagram embeds](docs/embeds.md)
- **Server settings, a ❌ delete reaction, a 🧵 unroll reaction and DM notifications** for replies and reactions to the links that Linx posts. → [Using Linx](docs/usage.md)

## Quick start

1. Create an application at https://discord.com/developers/applications. On its **Bot** page, copy the token and enable **Message Content Intent**.
2. On Windows, double-click **`start.bat`**. It installs the dependencies and asks for the token. With Docker, see [Setup](docs/setup.md#running-with-docker).
3. Open the invite link that Linx prints to add Linx to your server.

The full steps, Docker and the daily health check are in [Setup](docs/setup.md).

## Documentation

| Page | Contents |
|---|---|
| [What Linx cleans](docs/cleaning.md) | The tracking parameters that Linx removes, redirect wrappers, short links, and how to change the lists |
| [X and Instagram embeds](docs/embeds.md) | How Linx makes its own embeds, and when it posts the embed-fixer link instead |
| [Using Linx](docs/usage.md) | Server settings, deleting Linx's reply, using Linx where it is not installed, notifications |
| [Setup](docs/setup.md) | Running Linx on Windows or with Docker, and the health check |
| [Development](docs/development.md) | Repo layout, tests and branding |

## License

[MIT](LICENSE)
