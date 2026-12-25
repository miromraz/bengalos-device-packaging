FROM debian:forky
RUN dpkg --add-architecture arm64 && apt-get update -qq && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        gcc gcc-aarch64-linux-gnu libc6-dev:arm64 libc6-dev meson pkg-config \
        libglib2.0-dev libgudev-1.0-dev libpolkit-gobject-1-dev libssc-dev \
        libglib2.0-dev:arm64 libgudev-1.0-dev:arm64 libpolkit-gobject-1-dev:arm64 libssc-dev:arm64 \
        python3-psutil python3-dbusmock python3-gi gir1.2-umockdev-1.0 umockdev dbus git ca-certificates && \
    rm -rf /var/lib/apt/lists/*
