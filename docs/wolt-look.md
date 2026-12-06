# A wolt's look

A wolt can wear something: a hat, for now. The look is flair, never behaviour:
it changes how a surface draws the wolt, nothing about how it runs.

It lives in the wolt's own `wolt/wolt.json`, so it travels with the wolt when it
is shared or shipped:

```json
{
  "name": "commie",
  "type": "raccoon",
  "look": { "hat": "beret" }
}
```

- **Read it** from `GET /wolts` (every wolt's `wolt.json` fields, `look` included)
  or `GET /wolts/{name}/settings`.
- **Change it** with `PATCH /wolts/{name}/settings` and `{"look": {"hat": "beret"}}`.
  It applies at once (no new session needed). `{"hat": ""}` or `null` takes the
  hat off; `{"look": null}` clears the whole look.
- A value is a short lowercase id (`[a-z0-9][a-z0-9-]{0,31}`). The lodge does not
  keep a list of hats: each surface (the Lodge app, a site, a deck) has its own
  pictures and draws the plain sprite for an id it does not know. So hats can be
  added or retired on one surface without touching the others.
- Only `hat` is accepted today. New keys get added here on purpose, one at a time.
