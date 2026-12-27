# Aether on Termux

The window needs PySide6, which Termux does not have, so on a phone Aether is a **read-only text
dashboard**. It changes nothing.

```bash
pkg install python git
git clone https://github.com/DaRipper91/aether-suite && cd aether-suite
pip install --no-deps -e .                                     # --no-deps: skip PySide6 and pyte
aether dashboard                                               # everything once
aether dashboard repos activity --watch 30                     # two sections, redrawn every 30 seconds
```

What it can show depends on what the phone has:

| section | comes from |
|---|---|
| fleet, skills, sets | `armory/` and `agentic/` in the clone, as of the last `git pull` |
| repos, activity | git repositories under `~/Projects` (set `AETHER_PROJECTS_DIR` for another folder) |
| security, agents | Mímir and Hexmind servers running **on the phone**; otherwise "unavailable" |

The `sets` section's tool columns are the phone's own `~/.claude`, `~/.codex` and so on.

## The Termux:GUI screen

`aether-termux` draws the same sections as an Android screen: a scrolling column of cards, pull down or press
**Refresh** to reload, and it reloads by itself every minute. It is read only.

```bash
pkg install termux-gui-package        # and install the Termux:GUI app (F-Droid), then open it once
pip install termuxgui
aether-termux                         # all sections; or: aether-termux fleet repos
```

The Termux:GUI app must be signed with the **same key as your Termux**, because the two share a user ID. Android
refuses a mismatch (`INSTALL_FAILED_SHARED_USER_INCOMPATIBLE`). On 2026-12-20 the Pixel's Termux 0.118.3 took
F-Droid's Termux:GUI 0.1.6 (`com.termux.gui_7.apk` from f-droid.org); the 0.1.6 file on the project's GitHub
releases page was refused. Use the same source for both.

It needs the **Termux:GUI app** installed alongside Termux and the `termuxgui` Python package. Without either it
says what is missing and exits. It is tested against a stand-in for `termuxgui`, and was run on 2026-12-20 on a Pixel 10 Pro
(Termux 0.118.3, Termux:GUI 0.1.6 from F-Droid, Python 3.14): all seven cards drew in the Aether palette on the first
start. Security and Agents say "unavailable" there, because Mímir and Hexmind are not running on the phone.
Pull-to-refresh and the Refresh button were not tapped in that run.

## Tried on a phone

Tried on 2026-12-20 on a Pixel 10 Pro (Termux with Python 3.14): it installed and showed the fleet,
skills and skill sets, wrapped to the screen. Security, agents, repos and activity were not tried there.
It is also tested on Linux with PySide6 made unimportable.

Notes from that run:

- The repository is private, so a clone needs sign-in. Without it, copy a source archive to the phone
  (for example `git archive --prefix=aether/ -o aether.tar.gz HEAD`, then `adb push` it to Downloads) and
  run `tar xzf ~/storage/downloads/aether.tar.gz -C ~`, then `cd ~/aether` and the `pip install` line above.
- Termux's own `tar` has no `-4`-style options and its shell may be **fish**: `( ... )` groups and `&&`
  inside them do not work there. Run the commands one at a time.
- `termux-setup-storage` is needed once, to read Downloads from Termux.
