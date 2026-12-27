# `aether serve`

The dashboard's data as read-only JSON over HTTP, for the Android app ([`ANDROID-APP-PLAN.md`](ANDROID-APP-PLAN.md),
and the contract in the Android repo's design docs) or anything else on your tailnet. No Qt, standard library only, so it
runs on a laptop, on `desktop` and in Termux.

```bash
aether serve                                   # this machine only, port 8767
aether serve --tailscale                       # on this machine's Tailscale address
aether serve --host 100.64.0.7 --allow-host laptop.your-tailnet.ts.net
aether serve --dump-fixtures DIR               # sample JSON for every route, from invented data, then exit
```

Run one on each machine you want to watch (the laptop, `desktop`); the phone keeps one profile per machine.

## In a browser

Open `http://ADDRESS:8767/` on any device that can reach the server, such as the phone. Paste the token once
(`cat ~/.config/aether/server-token` on the serving machine). The browser keeps it until you press **Forget token**.
The page is read-only, reloads every minute while it is visible, and shows the same data as the routes below.

## What it serves

`GET /api/aether/{health,fleet,skills,skillsets,repos,activity,checkpoints}`. Each data route returns
`{"ok", "data", "error", "fetched_at"}`: the same `Result` the dashboard uses, so a source that fails says so with
`ok: false` and the others still answer. `?ci=1` on `repos` and `?remotes=1` on `checkpoints` contact GitHub and
remotes and are answered at most once a minute.

Security and Agents are not served: the phone talks to Mímir and Hexmind directly.

## The rules

In the order a request meets them:

1. **Host header** must be this machine's address, a loopback name, or one given with `--allow-host`: otherwise 421.
2. **Only GET.** Anything else is 405. There is no write route and none will be added here.
3. **Bearer token** (every route except the page at `/`, which holds no data): `AETHER_TOKEN`, else `~/.config/aether/server-token`, created with mode 600 on first run. Wrong or
   missing is 401. The token is never printed or logged.
4. **120 requests a minute**, all clients together: then 429.
5. **8 MiB** cap on a response; a bigger one becomes `ok: false`.

It refuses to listen on every address (`0.0.0.0`, `::`). Give it an address, or use `--tailscale`. Anyone who can reach
the port and has the token can read your repo names, branches, commit subjects and skill inventory, so keep it on a
network you control. For HTTPS, put `tailscale serve` in front.

No absolute path leaves: repo paths become folder names (`parent/name` only where two share one), the home folder is
written `~`, and error messages keep only the last part of any path.

## Differences from the draft contract

`skillsets[].summary` is a map from each tool or host to `{present, total, differs}` (what `tally()` returns for that
place), not a single triple, because the counts only make sense per place.
