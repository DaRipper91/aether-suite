# Aether for Android: launcher icon

Drawn 2026-12-20 for the native app described in [`docs/ANDROID-APP-DESIGN.md`](../../../docs/ANDROID-APP-DESIGN.md).
It keeps the desktop icon's parts (the neon A, the crescent, the orbit with its moon, the violet night) but is redrawn as
simple vector shapes that stay readable at 24 px, in the three layers Android's adaptive icons use.

| File | What it is |
|---|---|
| `ic_launcher_background.svg`, `ic_launcher_foreground.svg`, `ic_launcher_monochrome.svg` | The hand-written sources, on a 108-unit square. The glyph stays inside the 66-unit safe circle. |
| `ic_launcher_preview.svg` | Both layers under a rounded mask, for looking at. Not shipped. |
| `play-store-512.png` | Full-bleed 512 px square for the Play listing and any store page. |
| `res/drawable/*.xml` | The same shapes as Android VectorDrawables. |
| `res/mipmap-anydpi-v26/ic_launcher*.xml` | The adaptive-icon manifests (background, foreground, monochrome). |

Copy `res/` into the app module's `src/main/res/` and set `android:icon="@mipmap/ic_launcher"` and
`android:roundIcon="@mipmap/ic_launcher_round"`. The colours are the Aether Core violet and the desktop icon's
teal-to-violet neon; they are art, not UI tokens, so the "no hex in UI code" rule does not apply here.

**Checked:** the SVGs lint and render with `icontool.py` (the icon-design skill) and read clearly down to 24 px; the XML
files parse. **Not checked:** the VectorDrawables have not been compiled by `aapt2` or shown on a phone yet. Look at the
first debug build before shipping, in particular the gradient strokes and the themed (monochrome) icon.
