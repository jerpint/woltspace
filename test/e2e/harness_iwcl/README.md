# Open-harness IWCL, end to end

Builds this checkout's container image, starts a throwaway lodge from it, and
boots one wolt each on OpenCode, Pi and Hermes on one OpenRouter model. A
tester then asks each wolt to send the next one a token over IWCL
(opencode -> pi -> hermes -> opencode) and checks the lodge's own records.

```sh
test/e2e/harness_iwcl/run.sh <env-file> [core-checkout]
```

- `<env-file>` holds only `OPENROUTER_API_KEY=...`. It reaches the container
  with `--env-file` and is never printed.
- Runs in Docker only, on a new data folder, with port 7777 published on
  loopback to a free port in 18700-18999. It never mounts a real lodge's data
  or the home folder, and never runs `woltspace` on the host.
- The image is about 3 GB plus build cache: check free disk first.
- A run takes about 8 minutes, including the image build.
- The lodge seeds `inbox.enabled` and `inbox.native_hints`. Without the second
  flag, every hint goes by tmux paste and the native paths are not tested.

Knobs: `IWCL_MODEL`, `IWCL_HARNESSES`, `IWCL_OUT` (data and logs),
`IWCL_TAG`, `IWCL_SKIP_BUILD=1` (reuse the image), `IWCL_KEEP=1` (leave the
container up), `IWCL_BOOT_TIMEOUT`, `IWCL_SETTLE`, `IWCL_TIMEOUT`.

## Reading the result

`result.txt` holds one row per harness and ends with `RESULT: PASS` or `FAIL`.
The exit code follows it.

- **boot ok**: the session runs, its native state is ready and its opening
  prompt was delivered.
- **receive (path)**: the tester's mail was acknowledged. The path names the
  native kind (opencode-http, pi-extension, hermes-gateway). `paste` means
  the native path was not used.
- **send ok / answered**: the wolt's own mail reached the next wolt with the
  token, and that wolt acknowledged it.
- **latency**: from the tester's send to the acknowledgement (recv), and to
  the next wolt's acknowledgement (e2e).

On a failure, read `panes/<wolt>-final.txt`, then
`data/.space/native/*/backend.log`, then `lodge.log`.

Models are free to answer each other's mail ("received, test complete"):
extra messages do not fail the run.
