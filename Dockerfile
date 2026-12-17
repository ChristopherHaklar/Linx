FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# ffmpeg turns X's GIFs (stored as MP4s) back into looping GIFs.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY cleaner.py shortlinks.py notify.py server_settings.py xmedia.py bot.py healthcheck.py ./

RUN useradd --system --no-create-home linx && mkdir /data && chown linx /data
USER linx

# Per-user notification settings (SQLite). Mount a volume here to keep them across rebuilds.
ENV LINX_DATA_DIR=/data
VOLUME /data

# DISCORD_TOKEN, FIX_X_LINKS and SUPPRESS_ORIGINAL_EMBEDS come from the environment.
CMD ["python", "bot.py"]
