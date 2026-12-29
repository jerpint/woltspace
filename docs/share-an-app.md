# Let someone open your app

Invite a person by email, and they can open one of your apps from anywhere.

## What it opens, and what it never opens

An invitation opens **that one app only: never your Lodge, and never your other private apps**. The person signs in at Cloudflare with the email you invited, and the lodge checks that email again before it shows the app.

This needs a lodge with its own Cloudflare address and a sign-in in front of its apps. If yours has none yet, ask a wolt: "set up my lodge at Cloudflare so I can share apps". The steps are in [Wildcard subdomain setup](wildcard-subdomain-setup.md).

## Once: turn on emailed codes

A new Cloudflare account lets only its own members sign in. Your guests need **One-time PIN**, a code sent to their email. You turn it on yourself, in the [Cloudflare dashboard](https://dash.cloudflare.com/): the lodge's API token may not add a login method (Cloudflare answers 403).

1. **First, limit your other sign-ins.** One-time PIN turns on for every Access application that does not limit its login methods, your Lodge included. Open **Zero Trust → Access → Applications**. For the Lodge, and for any other application you want to keep as it is, choose the login method you use now, for example Cloudflare, instead of all of them. Make sure you can sign in to the Lodge with that method.
2. **Turn it on.** **Zero Trust → Integrations → Identity providers → Add new identity provider → One-time PIN** (older dashboards: **Settings → Authentication → Login methods → Add new → One-time PIN**). Save if it asks.
3. **Allow it for your apps.** If the application for `*.<your domain>` limits its login methods, tick One-time PIN there too.

The email rules of each application still decide who gets in. One-time PIN is only a way to prove an email address.

## Invite the person

```bash
woltspace app share <app> --to sam@example.com
```

Or in the Lodge app: **Apps**, the app's ⋯, **Shared**, type the email, **Invite**. Or ask a wolt: "share my recipes app with sam@example.com". To invite everyone with an address at one domain, use `--to @team.org`. Do that only for a domain whose addresses all belong to people you trust, never `@gmail.com`.

This lets them in at the lodge and at Cloudflare in one step, and prints the link to send. The app has to be running when they open it. If something is missing, nobody is invited and the message says what to do.

## What your guest sees

1. They open the link.
2. They enter the email you invited.
3. Cloudflare emails them a code, good for 10 minutes.
4. They enter the code, and the app opens.

They need no password and no Cloudflare account.

## Remove access

```bash
woltspace app share <app> --revoke sam@example.com
```

Or tap the × next to their email in the Lodge app. The lodge stops letting them in at once, then takes them off at Cloudflare. If Cloudflare fails, they are still out of the app, and the command says what is left: run `woltspace app share <app> --sync` later. `woltspace app share <app> --list` shows who is invited.

Ending a public link (`woltspace app access <app> --private`) does not take invited people off.

## If they can't get in

Start with `woltspace app access <app>`: it says who can open the app, what is in the way, and the fix.

- **No code arrives.** Cloudflare always says a code was sent, but it sends one only to an invited address. Check the spelling with `--list`, and ask them to look in their spam folder.
- **"Restricted to members of the account".** One-time PIN is off, or not allowed for the application `*.<your domain>`: see "Once: turn on emailed codes".
- **They are on the list, but Cloudflare refuses them.** The two are out of step: `woltspace app share <app> --sync`.
- **The invitation says the login methods could not be checked.** The API token may not read them. The guest is invited all the same: check in the dashboard that One-time PIN is on, or give the token **Access: Organizations, Identity Providers, and Groups: Read**.
