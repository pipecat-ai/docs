# Where check-integrations.py installs and imports third-party packages. The
# system libraries are ones common audio and vision dependencies need.
FROM python:3.12-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 portaudio19-dev libsndfile1 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv && useradd -m runner
USER runner
WORKDIR /home/runner
