# Run a lodge in a container

A container lodge keeps your wolts in a box. They work without asking you first, and of your machine they see one folder. They can still use the internet.

This page is how to use one. For how it works inside, and how it compares with a native lodge, see [native and container](native-and-container.md).

## Start

You need Docker and a copy of the repository. The launcher builds the image on your machine.

```bash
git clone https://github.com/jerpint/woltspace.git
cd woltspace
./woltspace init
```

`init` builds the image, starts the container and prints the address, `http://localhost:7777`. Open it to sign in to Claude Code and make your first wolt.

- It asks **"enable public link?"** and Enter means yes. Answer `n` to keep the lodge on your own computer. For your phone, [Tailscale](tailscale.md) is the private way.
- It also offers to put `woltspace` on your `PATH`. The rest of this page assumes you said yes; otherwise type `./woltspace` in the checkout.
- If you also have the native `woltspace` installed, `./woltspace` in the checkout is always the container one.
- Run only one of the two on the same folder. Run `woltspace stop` on one before you start the other.

Everything your wolts are lives in `~/.woltspace/wolts` on your machine. The container is disposable: delete it, and the next `start` brings the same lodge back.

## Every day

| Command | What it does |
|---|---|
| `woltspace start` | Starts the lodge, or shows its address when it is already up |
| `woltspace stop` | Stops and removes the container. Your data stays |
| `woltspace logs` | Follows the lodge's log |
| `woltspace shell` | Opens a shell in the container |
| `woltspace session list` | Lists sessions |
| `woltspace chat --session <name>` | Opens a live session in your terminal. `Ctrl-b d` leaves it running |

Stopping or rebuilding ends the running sessions. Their conversations are kept in your data folder.

## Update

```bash
git pull
woltspace rebuild --latest
```

This stays on your release line: 0.6.x moves to a newer 0.6.x. For another line, read its [release notes](release-notes.md) and name the version: `woltspace rebuild --version X.Y.Z`. `woltspace update` is for native installs.

## Choose the engines

The image carries six engines. If you use only some, leave the others out:

```bash
WOLTSPACE_ENGINES=claude woltspace rebuild      # Claude Code only
WOLTSPACE_ENGINES=codex,pi woltspace rebuild    # Claude Code, Codex and Pi
WOLTSPACE_ENGINES=all woltspace rebuild         # everything again
```

Claude Code is always in. Later rebuilds keep your choice. Claude Code alone takes about 2.8 GB, all six about 5 GB.

## Settings

There are two places, and they do different jobs.

- **Settings for the lodge** (channels, keys, the public link) go in `~/.woltspace/wolts/.env`.
- **Settings for the container** go in your shell, before the command:

  ```bash
  WOLTSPACE_PORT=8080 WOLTSPACE_DOCKER_MEMORY=4g woltspace start
  ```

A container keeps the settings it was made with. To change them, run `woltspace stop` first, then `start`. Put them in your shell's startup file if you want them every time.

All of them are in [environment variables](environment.md).

## Run more than one lodge

Each lodge needs its own folder, container, image and port. Put them in a small script per lodge, so you never mix them up. Save this as `lodge-b`, with the path to your checkout in the last line, and run `chmod +x lodge-b`:

```bash
#!/bin/bash
export WOLTSPACE_WOLTS_DIR="$HOME/lodge-b"
export WOLTSPACE_CONTAINER=lodge-b
export WOLTSPACE_IMAGE=lodge-b
export WOLTSPACE_PORT=7778
exec "$HOME/woltspace/woltspace" "$@"
```

Then use it like the normal command:

```bash
./lodge-b init
./lodge-b stop
WOLTSPACE_ENGINES=codex ./lodge-b rebuild    # this lodge only
```

- **They share nothing.** Each has its own wolts, sessions, sign-ins and settings, and you can update, rebuild or stop one while the other runs. Wolts in one lodge don't see the wolts in another.
- **Disk:** Docker stores the parts that are the same once. With the same engines and version, a second image adds about 0.8 GB, not another full one.
- **Memory:** an idle lodge takes about 0.3 GB. Sessions come on top. `WOLTSPACE_DOCKER_MEMORY=4g` in the script caps a lodge.
- **Bots:** give each lodge its own bot token. Only one lodge can listen on a token.
- Don't use `woltspace stop --all` to stop one lodge: it removes every container whose name starts with `woltspace`.

To lock a lodge down further, see [a second, hardened lodge](environment.md#a-second-hardened-lodge).

## Try a branch in a throwaway lodge

Give the trial its own folder, image, container and port. It then cannot touch your real lodge. **Never point a trial at your real folder:** unreleased code can change its database, and your real lodge may then refuse to start.

In a checkout of the branch:

```bash
export WOLTSPACE_WOLTS_DIR="$HOME/lodge-trial"
export WOLTSPACE_IMAGE=lodge-trial
export WOLTSPACE_CONTAINER=lodge-trial
export WOLTSPACE_PORT=7790
export WOLTSPACE_ENGINES=claude          # a smaller, faster build

WOLTSPACE_NONINTERACTIVE=true WOLTSPACE_INIT_WOLT_NAME=trial ./woltspace init --local
```

`--local` builds from the checkout instead of the published release. It makes one wolt, `trial`, because `rebuild` wants a lodge with at least one. Nothing is made public. Open `http://localhost:7790`. After a change, run `./woltspace rebuild --local`.

The trial starts signed out. Sign in there as in a new lodge; don't copy sign-in files from your real one, because two copies of one sign-in can log each other out. Don't reuse a bot token either: only one lodge can listen on it.

When you're done, in the same terminal:

```bash
./woltspace stop
docker rmi "$WOLTSPACE_IMAGE"
rm -rf "$HOME/lodge-trial"
```

Then close that terminal, so the settings don't reach your real lodge. To keep two lodges for good, see [run more than one lodge](#run-more-than-one-lodge).

## Get disk space back

Rebuilds leave old layers behind, and Docker does not clean them up by itself.

```bash
docker system df          # what uses the space
docker image prune        # images that lost their name, such as the one before a rebuild
docker builder prune      # build leftovers; the next build is slower
```

These apply to everything you use Docker for, not only Woltspace. They don't touch your wolts, which live in your own folder and not in Docker.

- An image shared by several containers is stored once. Ten containers from one image cost little more than one.
- Avoid `docker system prune --volumes`. It also deletes other projects' data if their containers are stopped.
- On a Mac, the free space can take a while to show, or need a Docker Desktop restart.

## Back up

Back up the folder, not the container: see [backup and restore](backup.md).
