FROM debian:trixie-slim

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates curl patch python3-venv qemu-system-misc \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/compiler \
    && /opt/compiler/bin/pip install --no-cache-dir Pillow==12.1.1

RUN curl -fL --retry 3 https://github.com/espressif/crosstool-NG/releases/download/esp-14.2.0_20250730/xtensa-esp-elf-14.2.0_20250730-x86_64-linux-gnu.tar.gz -o /tmp/xtensa.tar.gz \
    && echo '2031cbec81edf5f863afcaba44ce8d05d2a570c48ad514f0d43be7f9419198d8  /tmp/xtensa.tar.gz' | sha256sum -c - \
    && tar -xzf /tmp/xtensa.tar.gz -C /opt \
    && rm /tmp/xtensa.tar.gz \
    && test -x /opt/xtensa-esp-elf/bin/xtensa-esp32-elf-gcc

ENV PLAYWRIGHT_BROWSERS_PATH=/opt/chromium
RUN /opt/compiler/bin/pip install --no-cache-dir playwright==1.60.0 \
    && /opt/compiler/bin/playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*

COPY project /project
CMD ["/opt/compiler/bin/python", "-uB", "/project/tools/firmware_worker.py", "--tool-prefix", "/opt/xtensa-esp-elf/bin/xtensa-esp32-elf"]
