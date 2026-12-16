FROM node:22.23.4-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    TERM=xterm-256color \
    EDITOR=micro \
    PI_OFFLINE=1 \
    PI_SKIP_VERSION_CHECK=1 \
    PI_TELEMETRY=0

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tmux socat micro less jq ripgrep shellcheck rsync \
      python3-pip python3-venv python3-pytest python3-hypothesis \
      gdb strace ltrace netcat-openbsd \
 && rm -rf /var/lib/apt/lists/*

# Pi's find tool needs a newer fd than Debian ships (it passes --no-require-git).
RUN curl -fsSL https://github.com/sharkdp/fd/releases/download/v10.2.0/fd-v10.2.0-x86_64-unknown-linux-musl.tar.gz \
    | tar -xz -C /tmp \
 && mv /tmp/fd-v10.2.0-x86_64-unknown-linux-musl/fd /usr/local/bin/fd \
 && rm -rf /tmp/fd-v10.2.0-x86_64-unknown-linux-musl

RUN pip install --no-cache-dir --break-system-packages ruff==0.12.0 mypy==1.16.0

# Browser tests: Playwright for Python with its own Chromium, readable by every user (agent, gate, judge), and
# fonts so text and emoji render in screenshots. See docs/ARCHITECTURE.md, "Web projects".
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
RUN pip install --no-cache-dir --break-system-packages playwright==1.65.3 \
 && python3 -m playwright install --with-deps chromium \
 && apt-get install -y --no-install-recommends fonts-noto-color-emoji fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/* \
 && chmod -R a+rX /opt/ms-playwright

# three.js for 2.5D and 3D web games, vendored: the sealed sandbox has no CDN.
RUN npm install --prefix /opt/vendor three@0.187.0 \
 && npm cache clean --force \
 && chmod -R a+rX /opt/vendor

RUN npm install -g @mariozechner/pi-coding-agent@0.73.1 \
 && npm cache clean --force

# The judge: Claude Code, run by the orchestrator as user `judge` to review each task (see docs/ARCHITECTURE.md, "The judge").
RUN npm install -g @anthropic-ai/claude-code@2.1.337 \
 && npm cache clean --force

# agent = uid 1000, the usual first user on Linux and WSL, so the project files stay yours.
RUN usermod -l agent -d /home/agent -m node \
 && groupmod -n agent node \
 && useradd -u 1002 -m -d /var/gate -s /bin/bash gate \
 && useradd -u 1003 -m -d /var/judge -s /bin/bash judge \
 && git config --system user.name "Factory" \
 && git config --system user.email "factory@localhost" \
 && git config --system init.defaultBranch main \
 && git config --system --add safe.directory '*'

COPY core /opt/factory
COPY docker/tmux.conf /etc/tmux.conf
RUN echo /opt/factory/testkit > /usr/local/lib/python3.11/dist-packages/factory-testkit.pth
RUN chmod +x /opt/factory/bin/* \
 && ln -s /opt/factory/bin/factory /usr/local/bin/factory

WORKDIR /work
ENTRYPOINT ["/opt/factory/bin/entrypoint"]
