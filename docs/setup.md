# Setup

## Running Linx on Windows

1. Create an application named **Linx** at https://discord.com/developers/applications.
2. On its **Bot** page, click **Reset Token** and copy the token. Then enable **Message Content Intent** and save.
3. Double-click **`start.bat`**. On the first run, it installs all dependencies and asks for the token. It saves the token to `.env`.
4. To add Linx to your server, open the invite link that Linx prints in the window.
5. Optional: let people use Linx in DMs and in servers that do not have Linx. On the app's **Installation** page, select **User Install** and add the `applications.commands` scope. Then open the second link that Linx prints. This link adds Linx to your own account.

Linx is online only while the window is open. If the token is wrong, Linx removes it from `.env` and asks for a new token on the next run.

## Running with Docker

To run Linx on a server all the time, build the image. Then give it the settings in an env file (see `.env.example`):

```sh
docker build -t linx .
docker run -d --name linx --restart unless-stopped --env-file .env -v linx-data:/data linx
```

`docker logs linx` shows the invite link. You must put the token in `.env`, because the container cannot ask for it.

With Docker Compose, use [`deploy/docker-compose.yml`](../deploy/docker-compose.yml). It keeps the settings in a volume and restarts Linx when it stops:

```sh
docker compose -f deploy/docker-compose.yml up -d --build
```

Rebuild the image every few weeks, even without changes to Linx. Each build installs the latest yt-dlp, which Linx needs to read Instagram.

## Health check

The tests never use the network, so they cannot notice when an embed-fixer site stops working or Instagram starts blocking yt-dlp. [`linx/healthcheck.py`](../linx/healthcheck.py) asks fixvx and the Instagram fixer for a known post, the same way Discord does. It also has yt-dlp read a known Instagram post and reel (for Linx's own Instagram embeds), and checks that ffmpeg is installed (for X GIFs). If a check fails, Linx sends a DM to the owner of the Discord app:

```sh
docker exec linx python -m linx.healthcheck             # sends a DM if a check fails
docker exec linx python -m linx.healthcheck --no-alert  # only prints the result
```

To run it every day, use the systemd units in [`deploy/systemd/`](../deploy/systemd/). `linx-healthcheck.timer` runs the check at 09:00. When the check cannot finish (for example, the container is down), `linx-healthcheck-failed.service` sends the DM from the host instead. Change the two paths in that file to your `.env` and your copy of this repo. Then install the units:

```sh
cp deploy/systemd/linx-healthcheck* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now linx-healthcheck.timer
```

If the DM says that a sample post is gone, put a different post in `X_SAMPLE`, `INSTAGRAM_SAMPLE` or `INSTAGRAM_REEL_SAMPLE`. If yt-dlp can't read Instagram, rebuild the image first: that installs the latest yt-dlp.
