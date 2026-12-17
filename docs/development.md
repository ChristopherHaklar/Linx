# Development

## Layout

| Path | Contents |
|---|---|
| `linx/` | The bot. `bot.py` handles Discord, `cleaner.py` and `shortlinks.py` clean links, `xmedia.py` and `igmedia.py` make the X and Instagram embeds, `notify.py` and `server_settings.py` keep the settings, and `healthcheck.py` is the daily check. |
| `tests/` | Unit tests. They never use the network. |
| `deploy/` | Docker Compose file and systemd units for running Linx on a server. |
| `docs/` | These pages. |
| `branding/` | Avatar and banner. |

Run Linx from the repo root with `python -m linx`.

## Tests

```powershell
.venv\Scripts\python -m unittest
```

To run the tests with Docker, use this command. It runs as your user, so the tests can read `.env`:

```sh
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD":/src -w /src linx python -m unittest
```

## Branding

[`branding/`](../branding/) contains the avatar (`logo.png`, 1024×1024) and the profile banner (`banner.png`, 1500×600). It also contains the SVG sources and `generate.py`, which makes the images again from the SVG sources.
