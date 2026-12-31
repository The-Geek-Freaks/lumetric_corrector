# Headless OBS Studio for script tests: Xvfb + Mesa llvmpipe (OpenGL, the
# renderer OBS uses on Linux and macOS) + obs-websocket.
#
#   docker build -t obs-rig dev/rig
#   docker run --rm -v "$PWD":/work obs-rig dev/tests/obs_live_check.py
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends software-properties-common ca-certificates gnupg \
 && add-apt-repository -y ppa:obsproject/obs-studio \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      obs-studio xvfb x11-utils x11-xserver-utils libgl1-mesa-dri libegl1 libglx-mesa0 fonts-dejavu-core \
      python3 python3-pip python3-pil \
 && pip3 install --break-system-packages --no-cache-dir obsws-python lupa \
 && rm -rf /var/lib/apt/lists/*
COPY entrypoint.sh rig_helper.lua rig_py_helper.py obsrig.py /rig/
RUN chmod +x /rig/entrypoint.sh
ENV PYTHONPATH=/rig PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
ENTRYPOINT ["/rig/entrypoint.sh"]
