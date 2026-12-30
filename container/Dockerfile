# Woltspace container — environment provisioning + isolation, nothing more.
#
# The image does NOT bake the source tree any more. It installs the same two
# published artifacts a native install uses:
#
#   PyPI  woltspace==<WOLTSPACE_PYPI_VERSION>   → the control plane,
#         whose wheel carries the whole runtime in its `_bundle` (server,
#         container/lib, container/bin, skills, templates)
#   npm   @woltspace/tui@<WOLTSPACE_TUI_VERSION>            → the optional
#         terminal cockpit. The browser PTY bridge lives in the Python wheel.
#         The tui declares the minimum woltspace it needs and checks it at
#         startup, so the wheel never pins a tui version
#
# So what is left here is what a container is actually for: the OS, the harness
# CLIs, tmux, the tunnel binary, a non-root user, and one mount point. The
# supervisor that runs inside is byte-for-byte the one a native user runs.
#
# Dev builds: --build-arg USE_LOCAL=true installs a wheel BUILT FROM THE COPIED
# TREE (and the local tui/), never runs from the raw checkout — one code path.

# Which engines the image carries: "all" (the default), or a comma-separated
# list of codex, opencode, pi, hermes, antigravity. Claude Code is always in.
# A stage left out hands over an empty folder, so the COPY lines never change.
ARG WOLTSPACE_ENGINES=all

# --- Stage: claude ---
# Isolated stage so the download is cached independently of app source.
# Normal build: uses cache. Update Claude: docker build --no-cache-filter=claude ...
FROM node:22-slim AS claude
RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*
USER node
RUN curl -fsSL https://claude.ai/install.sh | bash

# --- Stage: codex ---
# Same pattern. Update Codex: docker build --no-cache-filter=codex ...
FROM node:22-slim AS codex
ARG WOLTSPACE_ENGINES
RUN case ",${WOLTSPACE_ENGINES:-all}," in \
      *,all,*|*,codex,*) npm install -g @openai/codex ;; \
      *) mkdir -p /usr/local/lib/node_modules/@openai/codex ;; \
    esac

# --- Stage: opencode ---
# OpenCode 2 ships on npm as `@opencode/cli` (`opencode-ai` only carries 1.x).
# Pinned: 2.x moved its server API and CLI flags between releases, and core
# drives both (harnesses.py, native/launch.py, native_adapters.py). Bump the
# pin together with test/e2e/harness_iwcl. The package pulls a
# prebuilt native binary through a per-platform optional dependency, so it is
# installed into its own --prefix and the whole tree is copied.
# Update: docker build --no-cache-filter=opencode ...
FROM node:22-slim AS opencode
ARG WOLTSPACE_ENGINES
RUN case ",${WOLTSPACE_ENGINES:-all}," in \
      *,all,*|*,opencode,*) npm install -g --prefix /opt/opencode @opencode/cli@2.4.5 ;; \
      *) mkdir -p /opt/opencode ;; \
    esac

# --- Stage: pi ---
# Pinned for the same reason as opencode: core drives its CLI flags and its
# extension API (wpi, harnesses.py, native/pi_hint.js). Benched on 1.8.0.
# Update: bump the pin and run test/e2e/harness_iwcl.
FROM node:22-slim AS pi
ARG WOLTSPACE_ENGINES
RUN case ",${WOLTSPACE_ENGINES:-all}," in \
      *,all,*|*,pi,*) npm install -g --prefix /opt/pi @earendil-works/pi-coding-agent@1.8.0 ;; \
      *) mkdir -p /opt/pi ;; \
    esac

# --- Stage: antigravity ---
# Google's installer verifies the SHA-512 of the native build. Only the binary
# is copied out; its shell-profile edits stay in this stage.
# Update agy: docker build --no-cache-filter=antigravity ...
FROM node:22-slim AS antigravity
ARG WOLTSPACE_ENGINES
RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*
USER node
RUN case ",${WOLTSPACE_ENGINES:-all}," in \
      *,all,*|*,antigravity,*) curl -fsSL https://antigravity.google/cli/install.sh | bash ;; \
      *) mkdir -p /home/node/.local/bin ;; \
    esac

# --- Stage: main ---
FROM node:22-slim

# System deps
RUN apt-get update && apt-get install -y \
    curl \
    git \
    gosu \
    openssh-client \
    sudo \
    tini \
    tmux \
    python3 \
    make \
    g++ \
    procps \
    jq \
    less \
    unzip \
    vim-tiny \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg \
    && chmod go+r /usr/share/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y gh \
    && rm -rf /var/lib/apt/lists/*

# Allow node user to install packages at runtime. WOLTSPACE_NODE_SUDO=false
# leaves node no way back to root: no sudoers rule and no sudo binary (sudo
# refuses its own removal without SUDO_FORCE_REMOVE). Boot is unaffected: the
# root phase runs before gosu, not through sudo.
ARG WOLTSPACE_NODE_SUDO=true
LABEL woltspace.node_sudo="${WOLTSPACE_NODE_SUDO:-true}"
RUN case "$WOLTSPACE_NODE_SUDO" in \
      ""|true) echo "node ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/node \
               && chmod 0440 /etc/sudoers.d/node ;; \
      false) SUDO_FORCE_REMOVE=yes apt-get purge -y sudo && rm -rf /etc/sudoers.d ;; \
      *) echo "WOLTSPACE_NODE_SUDO must be true or false" >&2; exit 1 ;; \
    esac

# Install uv (fast Python package manager)
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh

# Install cloudflared
RUN curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$(dpkg --print-architecture) -o /usr/local/bin/cloudflared \
    && chmod +x /usr/local/bin/cloudflared

# Install bun (for worktui — the tui itself now comes from npm)
RUN curl -fsSL https://bun.sh/install | bash && mv /root/.bun/bin/bun /usr/local/bin/bun

# Create workspace + ssh dirs
RUN mkdir -p /workspace/wolts /home/node/.ssh \
    && chmod 700 /home/node/.ssh

# Copy everything the Claude installer created (binary, launcher, shell integration)
COPY --from=claude /home/node/ /home/node/
ENV PATH="/home/node/.local/bin:${PATH}"

# A list that is not exact (unknown name, space, empty entry) stops the build
# here. The label is what the launcher reads to keep a lodge's choice on rebuild;
# the file is what the lodge reads to say an engine is not in this image. A file
# and not an ENV, which `docker run --env-file` could contradict. Declared this
# late so images with different engines still share every layer above.
ARG WOLTSPACE_ENGINES
RUN engines="${WOLTSPACE_ENGINES:-all}"; \
    case "$engines" in *[!a-z,]*|,*|*,|*,,*) \
      echo "WOLTSPACE_ENGINES: not a comma-separated list without spaces: '$engines'" >&2; exit 1 ;; esac; \
    for e in $(echo "$engines" | tr ',' ' '); do \
      case "$e" in all|claude|codex|opencode|pi|hermes|antigravity) ;; \
        *) echo "WOLTSPACE_ENGINES: unknown engine '$e'" >&2; exit 1 ;; esac; \
    done; \
    mkdir -p /etc/woltspace && echo "$engines" > /etc/woltspace/engines
LABEL woltspace.engines="${WOLTSPACE_ENGINES:-all}"

# Antigravity CLI. Its state — including the OAuth token file
# (no keyring in the container) — lives in the mount so it survives rebuilds.
COPY --from=antigravity --chown=node /home/node/.local/bin/ /home/node/.local/bin/
RUN ln -s /workspace/wolts/.gemini /home/node/.gemini \
    && mkdir -p /home/node/.config \
    && ln -s /workspace/wolts/.gemini/antigravity-config /home/node/.config/antigravity \
    && chown -h node:node /home/node/.config /home/node/.config/antigravity

# Copy the Codex CLI (npm global package + bin symlink)
COPY --from=codex /usr/local/lib/node_modules/@openai/codex /usr/local/lib/node_modules/@openai/codex
RUN ln -s ../lib/node_modules/@openai/codex/bin/codex.js /usr/local/bin/codex
# Default CODEX_HOME is the shared seed in the mount — durable across
# rebuilds, and where `codex login` lands. wcodex overrides this per-wolt
# at session launch. (Dir is created at boot; mount shadows build-time mkdir.)
ENV CODEX_HOME=/workspace/wolts/.codex

# Copy the opencode install (native binary + relative bin symlink) as one tree.
COPY --from=opencode /opt/opencode /opt/opencode
ENV PATH="/opt/opencode/bin:${PATH}"
# No global XDG/data ENV: wopencode sets HOME + XDG_DATA_HOME/XDG_CONFIG_HOME
# per-wolt at launch. The shared auth seed lives at
# /workspace/wolts/.local/share/opencode/auth.json (in the mount, durable across
# rebuilds; created by `opencode auth login` or copied in). wopencode self-heals
# a per-wolt copy from it, mirroring the codex/claude seed pattern.

# Copy the pi install as one tree, like opencode. wpi sets its per-wolt
# PI_CODING_AGENT_DIR at launch.
COPY --from=pi /opt/pi /opt/pi
ENV PATH="/opt/pi/bin:${PATH}"

# Install worktui (worktree + Claude session manager)
RUN git clone https://github.com/jerpint/worktui.git /home/node/worktui \
    && cd /home/node/worktui && bun install
ENV WORKTUI_DIR="/workspace/wolts/.worktui"

# uv's tool store lives somewhere predictable and node-owned, and the console
# scripts land straight on PATH.
# UV_NO_CACHE: an installed-once image has nothing to reinstall, and the wheel
# cache would otherwise be a second copy of every dependency in the layer.
ENV UV_TOOL_DIR=/opt/woltspace/tools \
    UV_TOOL_BIN_DIR=/usr/local/bin \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1

# woltspace runs on a uv-managed CPython, not Debian's python3: 3.11.2 lacks
# tarfile's filter= (3.11.4+), so `woltspace restore` crashed in a container
# lodge. Debian's python3 stays for whatever calls it directly. The install dir
# is a stage ARG, so every RUN below sees it but the running container does
# not: a session's own uv keeps its default dirs. The managed Python is
# root-owned and only root writes it (uv's lock file comes 0666); the build
# proves that, and that node can run it.
ARG WOLTSPACE_PYTHON_VERSION=3.13
ARG UV_PYTHON_INSTALL_DIR=/opt/woltspace/python
RUN set -eux; \
    uv python install --no-bin "$WOLTSPACE_PYTHON_VERSION"; \
    chmod -R go-w "$UV_PYTHON_INSTALL_DIR"; \
    test -z "$(find "$UV_PYTHON_INSTALL_DIR" ! -type l \( ! -user root -o -perm /022 \))"; \
    gosu node "$(uv python find --managed-python --no-python-downloads "$WOLTSPACE_PYTHON_VERSION")" \
      -c 'import tarfile; tarfile.data_filter'

# Hermes Agent, pinned (benched on 0.19.0). A uv tool like woltspace itself.
# Above the version args on purpose: a RUN below an ARG is rebuilt whenever that
# arg changes, so down there every release would reinstall it. whermes and
# native/launch.py find it on PATH and read its interpreter from the shebang.
RUN case ",${WOLTSPACE_ENGINES:-all}," in \
      *,all,*|*,hermes,*) uv tool install --python "$(command -v python3)" hermes-agent==0.19.0 ;; \
    esac

# --- The woltspace runtime, from the registries ---
ARG WOLTSPACE_PYPI_VERSION=0.6.9
# Both pins match this checkout's release (scripts/verify-packages.py). The two
# artifacts are versioned independently. Pass a version to build another one.
ARG WOLTSPACE_TUI_VERSION=0.6.0
# --build-arg USE_LOCAL=true installs a wheel built from the build context
# instead of PyPI (and the context's tui/ instead of npm). Same install shape,
# same code path — only the source of the artifact differs.
ARG USE_LOCAL=false
# Changing CACHE_BUST invalidates the install layer (and everything after it)
# but keeps the heavy layers above (node, claude, apt, uv, cloudflared) cached.
ARG CACHE_BUST=
# A path inside the build context. When set, that file becomes Claude Code's
# managed settings, root-owned 0644: they outrank every user and project
# settings file, and node cannot edit them. Unset: no managed settings.
ARG WOLTSPACE_CLAUDE_MANAGED_SETTINGS=

# Boot is a long-lived python process writing to docker's pipe, which is not a
# tty: block buffering would hold "scaffolded new wolt", "setup complete" and
# the tunnel URL until the container exits. Set for every python in the image,
# the entrypoint and its children alike.
ENV PYTHONUNBUFFERED=1
# Every process in the image is a container lodge's, a bare `docker exec` shell
# included: `woltspace update` reads this and leaves the update to host tooling.
ENV WOLTSPACE_ISOLATION=external

# Local source (only read when USE_LOCAL=true). Last COPY in the file so the
# layers above stay cached.
COPY . /tmp/local-src/

# Claude refuses to start on an unparseable managed settings file, so a bad one
# fails the build here rather than every session later.
RUN if [ -n "$WOLTSPACE_CLAUDE_MANAGED_SETTINGS" ]; then \
      f="/tmp/local-src/$WOLTSPACE_CLAUDE_MANAGED_SETTINGS"; \
      python3 -m json.tool "$f" > /dev/null \
      && install -D -o root -g root -m 0644 "$f" /etc/claude-code/managed-settings.json; \
    fi

# One RUN, on purpose. The wheel's bundle is the install root — `server/`,
# `container/lib`, `container/bin`, skills and templates all live inside it —
# and its path carries the interpreter's version, so it is resolved here through
# the CLI's own answer and pinned behind the stable /workspace/woltspace name
# that every skill, wolt CLAUDE.md and bin script in the colony already knows.
# Splitting that off into its own layer (or adding a `chown -R`) copies the
# whole venv a second time: a quarter of a gigabyte for a symlink.
#
# The local path packs the tui tarball first: `npm install -g <dir>` only links
# the directory, and this build deletes it.
# It also builds the Lodge page (lodge/) before the wheel, as the release build
# does: the page is not committed, and the wheel carries what that build writes.
RUN set -eux; \
    if [ "$USE_LOCAL" = "true" ]; then \
      echo "installing woltspace from the local tree"; \
      (cd /tmp/local-src/lodge && npm ci --no-audit --no-fund && npm run build); \
      rm -rf /tmp/local-src/lodge/node_modules; \
      uv tool install --managed-python --no-python-downloads --python "$WOLTSPACE_PYTHON_VERSION" "/tmp/local-src"; \
      (cd /tmp/local-src/tui && npm pack --pack-destination /tmp); \
      npm install -g /tmp/woltspace-tui-*.tgz; \
      rm -f /tmp/woltspace-tui-*.tgz; \
    else \
      echo "installing woltspace==${WOLTSPACE_PYPI_VERSION} + @woltspace/tui@${WOLTSPACE_TUI_VERSION}"; \
      uv tool install --managed-python --no-python-downloads --python "$WOLTSPACE_PYTHON_VERSION" "woltspace==${WOLTSPACE_PYPI_VERSION}"; \
      npm install -g "@woltspace/tui@${WOLTSPACE_TUI_VERSION}"; \
    fi; \
    install -m 0755 /tmp/local-src/container/config/woltspace-python /usr/local/bin/woltspace-python; \
    npm cache clean --force; \
    rm -rf /tmp/local-src /root/.npm; \
    BUNDLE="$(/usr/local/bin/woltspace paths --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["install_root"])')"; \
    test -d "$BUNDLE/container/lib"; \
    ln -s "$BUNDLE" /workspace/woltspace; \
    chmod +x "$BUNDLE"/container/bin/*; \
    /usr/local/bin/woltspace --version | awk '{print $2}' > "$BUNDLE/.version"; \
    gosu node /usr/local/bin/woltspace --version; \
    ln -sf /workspace/woltspace/container/config/tmux.conf /etc/tmux.conf

# container/bin ahead of the installed console scripts, exactly as before: inside
# the container `woltspace` is the thin HTTP client (session list/send/spawn) and
# the packaged CLI is reached by absolute path from the entrypoint. ENV covers
# processes that inherit it; a login shell (`bash -lc`, which is how codex runs
# model commands) rebuilds PATH from /etc/profile, hence profile.d as well.
ENV PATH="/workspace/woltspace/container/bin:${PATH}"
RUN echo 'export PATH="/workspace/woltspace/container/bin:$PATH"' > /etc/profile.d/woltspace-path.sh

WORKDIR /workspace

EXPOSE 7777

# Boot is a subcommand of the installed CLI — the wheel ships no bash. The
# command runs twice: once as root (uid/gid fixup) and once as node, which it
# re-execs itself as through gosu.
# tini is PID 1 and collects orphaned processes; it passes stop signals on.
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/woltspace", "container-entrypoint"]
