# Switching a wolt's engine and model

A wolt runs on a **harness** (the engine — Claude Code, Codex, …) and a **model**
(the specific model that engine uses). Both are chosen when a session spawns and are
**frozen for that session's life** — switching changes the *next* session, never a
running one.

This is a per-wolt setting: change it and every new session for that wolt picks it up.

## How to switch

Ask the wolt, or run:

```bash
woltspace wolt set NAME --harness codex --model gpt-5.6-sol
```

Give either option or both. The lodge checks the pair and refuses a model the engine does
not offer. Changing only the engine also moves the wolt to that engine's default model for
its size. An empty value (`--harness ""`, `--model ""`) goes back to the lodge's default.

The Lodge app has the same choice on a wolt's card, under Settings.

The engines are `claude` (Claude Code), `codex`, `opencode`, `pi`, `hermes` and
`antigravity`. The last four are experimental: see `adding-a-harness.md`, "Experimental
harnesses: known limits". The engine's own program has to be installed and logged in.

The setting lives in the wolt's `wolt/wolt.json` as `"harness"` and `"model"`. Both are
optional: without them the wolt follows the lodge's default engine and that engine's
default model for the wolt's size. `"type"`, the creature, is not how you switch models.

**One session only.** `woltspace session spawn NAME` takes `--harness` and `--model` too,
and leaves the wolt's own setting alone.

**The lodge's defaults** are in Settings in the Lodge app (`/`): the engine for wolts that
have no choice of their own, and the model for each size on the engines that offer that choice.

## Which ids are valid?

Never hardcode a model list — it drifts. Ask the platform:

```
GET /harnesses
```

Returns, per engine: its `label`, the default `models` per tier, and the full selectable
`catalog` of `{id, label}`. For Claude Code and Codex, the `model` you pin must be an `id`
from that catalog. The other engines take ids outside it (`freeform_model`); Pi and Hermes
only ones that start with `openrouter/`.

## The one rule worth knowing

A model pin is **engine-scoped** — `opus` means nothing to Codex, `gpt-5.6-sol` means
nothing to Claude. If a wolt's pinned model isn't valid for its resolved engine (e.g. you
switched engines but left an old model pin), the platform silently falls back to the tier
default at spawn. So switching engines never strands a wolt on an invalid model, and
removing a model from the catalog can never leave a wolt pinned to something that's gone.

## Where the catalog comes from

The selectable models live as data, not code:

- **Built-in seed** — `container/lib/harnesses.py`, each harness's `model_catalog`. Ships
  sensible defaults so a fresh install works with no config. For Codex the lodge also asks
  the engine itself which models it has.
- **Overlay** — `woltspace.json` `harness.models.<engine>` can override or extend it
  without touching code (survives rebuilds, UI-writable):
  ```jsonc
  "harness": {
    "models": {
      "claude": { "catalog": ["opus", "sonnet", "haiku", "fable"],  // add / hide models
                  "tiers":   { "otter": "fable" } }                 // override a tier default
    }
  }
  ```
  The overlay `catalog` replaces the seed list, so hiding a model is just leaving it out.
  Adding one only needs its id; the label falls back to the seed's (then to the id).

See also `adding-a-harness.md` for adding a whole new engine.
