# Palettes

Aether ships 21 palettes in four families (`aether/config/palettes.py`). Each is seven colours, light to dark, mapped onto the same slots: `fg-primary`, `fg-secondary`, `fg-muted`, `border`, `bg-tertiary`, `bg-secondary`, `bg-primary`. The eight marked ◆ are themes on this page. The default is **Aether Core**.

Contrast is `fg-primary` on `bg-primary` (WCAG 2). Check any new palette with `python -m aether.theme.contrast` before adding it.

## Cyber & Synth

| palette | fg-primary | fg-secondary | fg-muted | border | bg-tertiary | bg-secondary | bg-primary | contrast |
|---|---|---|---|---|---|---|---|---|
| Aether Core ◆ | `#c9a84c` | `#e0d0ff` | `#7a6890` | `#3d1f7a` | `#321860` | `#261245` | `#1a0b2e` | 8.12 AAA |
| Aether V2 ◆ | `#d4af37` | `#e0d0ff` | `#7a6890` | `#3d1f7a` | `#321860` | `#261245` | `#2d1b4e` | 7.25 AAA |
| Cyber Pulse | `#bfcbbb` | `#4bb0cf` | `#7a81a7` | `#277cbd` | `#6d4f8b` | `#2052a7` | `#123586` | 6.64 AA |
| Astral Flare ◆ | `#ffecb3` | `#00e5ff` | `#e066ff` | `#7b1fa2` | `#303f9f` | `#1a237e` | `#0a0a1a` | 16.71 AAA |
| Chromatic Grid | `#00ffff` | `#76ff03` | `#ff00ff` | `#ff6d00` | `#2962ff` | `#6200ea` | `#0d0d0d` | 15.50 AAA |
| Neon Drifter | `#00e5ff` | `#ff1744` | `#f5f5f5` | `#006064` | `#455a64` | `#102027` | `#060b0d` | 12.86 AAA |

## Tactical & Stealth

| palette | fg-primary | fg-secondary | fg-muted | border | bg-tertiary | bg-secondary | bg-primary | contrast |
|---|---|---|---|---|---|---|---|---|
| Midnight Steel ◆ | `#a6b2c6` | `#6d7aa0` | `#5e536d` | `#164d81` | `#1d2b49` | `#032448` | `#02040d` | 9.56 AAA |
| Gunmetal Void | `#524d49` | `#32393c` | `#2e3032` | `#1e2d32` | `#262426` | `#1a2429` | `#172226` | 1.95 fail |
| Boreal Night ◆ | `#e0f7fa` | `#69f0ae` | `#b388ff` | `#00bfa5` | `#004d40` | `#311b92` | `#090a10` | 17.74 AAA |
| Stellar Nursery | `#e3f2fd` | `#d84315` | `#78909c` | `#00838f` | `#311b92` | `#0d47a1` | `#050510` | 17.75 AAA |

## Industrial & Earth

| palette | fg-primary | fg-secondary | fg-muted | border | bg-tertiary | bg-secondary | bg-primary | contrast |
|---|---|---|---|---|---|---|---|---|
| Industrial Taupe | `#9d8e7c` | `#635345` | `#513f33` | `#3f3830` | `#372d26` | `#30251f` | `#221f1c` | 5.15 AA |
| Moss & Rust ◆ | `#d4b594` | `#a38665` | `#a76544` | `#5a5e49` | `#84362b` | `#4d2f24` | `#1e2a23` | 7.68 AAA |
| Deep Teal | `#5cb2b2` | `#478c9c` | `#3f6f81` | `#256a82` | `#294d61` | `#1b4662` | `#152d49` | 5.63 AA |
| Bioluminescent Grove | `#a7ffeb` | `#2ecc71` | `#1976d2` | `#795548` | `#1b5e20` | `#0d47a1` | `#040f25` | 16.49 AAA |
| Autumn Canopy | `#cfd8dc` | `#fbc02d` | `#d32f2f` | `#689f38` | `#78909c` | `#37474f` | `#263238` | 9.09 AAA |

## Aggressive & Wildcard

| palette | fg-primary | fg-secondary | fg-muted | border | bg-tertiary | bg-secondary | bg-primary | contrast |
|---|---|---|---|---|---|---|---|---|
| Crimson Night | `#a7acb4` | `#4a363f` | `#53161c` | `#1f151b` | `#720408` | `#390305` | `#0a0203` | 9.00 AAA |
| Solar Ember ◆ | `#e9ab54` | `#9f6c4d` | `#96312b` | `#222f49` | `#211625` | `#0f1428` | `#0b1226` | 9.23 AAA |
| Lavender Mist ◆ | `#dfe4ee` | `#b2a8de` | `#af7696` | `#666ab9` | `#60466c` | `#452836` | `#191626` | 13.91 AAA |
| Cosmic Ember | `#ffff00` | `#ff9100` | `#ff3d00` | `#00b4d8` | `#1565c0` | `#002244` | `#050505` | 18.98 AAA |
| Mythic Shade | `#ffebee` | `#f48fb1` | `#4fc3f7` | `#0288d1` | `#512da8` | `#311b92` | `#0b001a` | 17.85 AAA |
| Urban Commute | `#eceff1` | `#fbc02d` | `#d32f2f` | `#388e3c` | `#0288d1` | `#37474f` | `#1a1a1a` | 15.07 AAA |

**Gunmetal Void fails** (1.95:1): its slot 0 is nearly as dark as its surfaces. It stays in the app as the source defines it, but is not a theme here; do not ship UI on it without a fix.
