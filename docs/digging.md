# Dig into another machine

Digging lets a wolt work on another of your machines for a while: a spare laptop, a home server, a rented box. It goes in over SSH, does the job you asked for, leaves a note there about what it did, and comes home to report.

The wolt doesn't move. Its memory, sessions and settings stay in your lodge, and the other machine doesn't need Woltspace. Setting Woltspace up there is a good first job, though.

## Before you start

You need SSH access to the other machine that works without typing anything. Your wolt uses that same access. Woltspace doesn't create accounts or keys.

1. Give the machine a short name in `~/.ssh/config`:

   ```text
   Host newbox
     HostName 192.168.1.20
     User sam
   ```

2. Connect once yourself. Check the fingerprint it shows and accept it. A wolt can't do this for you: digging refuses a machine you haven't accepted.

   ```bash
   ssh newbox
   ```

3. Check that it now works with no questions asked:

   ```bash
   ssh -o BatchMode=yes newbox hostname
   ```

If the last step fails, SSH still wants a password or a key's passphrase. Set up a key, and load it with `ssh-add` if it has a passphrase.

This is for a lodge that runs directly on your machine. A [container lodge](containers.md) doesn't see your `~/.ssh`.

## Ask your wolt

Say what you want done and use the short name:

> Dig into newbox and install Woltspace there. Leave notes for whoever wakes up on it.

> Dig into newbox and tell me what's filling the disk. Don't change anything.

Your wolt records an approval for that machine, shows you the exact `user@host:port` and what it plans to do, and asks before it connects. When it's done, it reports what it changed and checked.

The notes it leaves are in `.woltspace/bootstrap`, in the home folder of the user it signed in as.

## What it can do there

**Everything that SSH user can do.** The approval says which wolt may dig to which machine, and keeps a small record of visits. It is not a wall around the wolt:

- To limit what a wolt can do, give it an SSH user with limited rights on that machine.
- A wolt runs as you on your own machine, so it could also use `ssh` directly. The approval is there to keep things clear, not to lock your keys away.

What Woltspace does check, on every connection:

- The short name still leads to the same host, user and port you approved. If you edit them in `~/.ssh/config`, the dig is refused until you approve it again.
- The machine still shows the same fingerprint.
- A wolt that connects is the one you approved.

## The commands

Your wolt runs these for you, but you can too:

| Command | What it does |
|---|---|
| `woltspace dig grant newbox newbox --wolt mossy` | Lets the wolt `mossy` dig to `newbox`. The first name is the dig's, the second is the SSH name |
| `woltspace dig list` | Shows what is approved |
| `woltspace dig connect newbox -- df -h` | Runs one command there |
| `woltspace dig connect newbox` | Opens a shell there |
| `woltspace dig revoke newbox` | Removes the approval |

## Take access away

`woltspace dig revoke newbox` removes the approval only. Your SSH access still works, for you and for anything that runs as you. To close it for real, remove the key from `~/.ssh/authorized_keys` on the other machine, or remove that user.

## When it doesn't connect

| Message | What to do |
|---|---|
| `Host key verification failed` | Connect once yourself with `ssh newbox`. If the fingerprint **changed**, find out why before you accept it |
| `Permission denied` | SSH wants a password or passphrase. See [before you start](#before-you-start) |
| `SSH destination no longer resolves to the approved host, user, and port` | The SSH settings changed. If that was you, revoke and grant again |
| `dig belongs to wolt …` | Another wolt has the approval. Ask that one, or grant a dig under a new name |

## What it isn't

Digging doesn't connect two lodges, and wolts on the two machines don't start talking to each other. Those are ideas for later, in the [design note](digging-v0.md).
