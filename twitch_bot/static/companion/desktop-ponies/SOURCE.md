# Original Desktop Ponies companion collections

This folder contains every file from these eight original character directories,
copied without modifying the GIF frames, configuration files, audio or drawing sources:

- `Content/Ponies/Fluttershy` → `adult/` (72 files, 40 GIFs).
- `Content/Ponies/Fluttershy (Filly)` → `filly/` (13 files, 12 GIFs).
- `Content/Ponies/Flutterbat` → `flutterbat/` (8 files, 7 GIFs).
- `Content/Ponies/Twilight Sparkle` → `twilight/` (71 files, 39 GIFs, 26 MP3s).
- `Content/Ponies/Twilight Sparkle (Filly)` → `twilight_filly/` (8 files, 6 GIFs, 1 MP3).
- `Content/Ponies/Princess Twilight Sparkle` → `twilight_princess/` (43 files, 36 GIFs).
- `Content/Ponies/Starlight Glimmer` → `starlight/` (7 files, 6 GIFs).
- `Content/Ponies/Starlight Glimmer (Season 5)` → `starlight_season5/` (5 files, 4 GIFs).

Bot-chan created both Starlight Glimmer models. Both source configurations
contain only text for speech, so neither form offers dialogue in the panel.
Reproduce their import with
`python scripts/import_twilight_ponies.py /path/to/Desktop-Ponies --character starlight`.

Repository: https://github.com/RoosterDragon/Desktop-Ponies

Pinned source revision: `3dbfd54cdcabdebabc61df995c9f84b60d1735c4`.

Source tree:
https://github.com/RoosterDragon/Desktop-Ponies/tree/3dbfd54cdcabdebabc61df995c9f84b60d1735c4/Content/Ponies

The adult configuration includes its Normal and Gala Dress groups, crystal and
breezie forms, conga, cuddles, special interactions, both facing directions and
the original voice clips. The Filly's left standing image is intentionally named
`fillyshy_stand_light.gif` upstream; that spelling is preserved. The Flutterbat
configuration uses behavior group 3, not group 0.

`pony.ini` in each character directory is the unmodified original file. Its
probabilities, durations, speeds, movement modes, linked behaviors, follow
targets, image centers, speeches, effects and interactions are retained.

## Credits and license

Upstream licenses its artwork and source under **Creative Commons
Attribution-NonCommercial-ShareAlike 3.0 Unported (CC BY-NC-SA 3.0)**:
https://creativecommons.org/licenses/by-nc-sa/3.0/ . The full legal text is in
`LICENSE-CC-BY-NC-SA-3.0.txt`. The exact upstream attribution list and license
statement are preserved in `UPSTREAM-CREDITS.txt` and `UPSTREAM-README.md`.

Artists credited upstream for Fluttershy:

- Jay Wright — Stand, Trot, Fly.
- humle — GalaStand, GalaTrot, GalaFly.
- StarStep — Conga, GalaStand, Critter, Stare.
- DeathPony — Mouseover, Drag.
- Ponyluver and Asparagus — Sleep.
- Half-n-Half — Gallop.
- Bot-chan — Crystal, Breezie; Flutterbat.
- PsychoShutin — Fluttershy (Filly).

My Little Pony / Fluttershy characters belong to their respective rights holders.
The imported artwork, configurations and derived catalogue remain under the
upstream license. This notice does not relicense independently implemented bot
or browser-control code elsewhere in the project.

## Runtime catalogue

`catalogue.json` is generated metadata derived from the preserved originals. Its
`variants` object is keyed by `adult`, `filly`, `flutterbat`, `twilight`,
`twilight_filly`, `twilight_princess`, `starlight` and `starlight_season5`. Each variant has a `character` key
(`fluttershy`, `twilight` or `starlight`) so the browser can offer the appropriate collection.

- Behavior durations are seconds; GIF duration/frame durations are milliseconds.
- `rightCenter` / `leftCenter` resolve source `0,0` to the native image center.
  `rawRightCenter` / `rawLeftCenter` preserve the INI value.
- Raw source columns and line numbers are preserved alongside the named fields.
- `assets` contains SHA-256, byte count and local URL for every source file, with
  dimensions and decoded frame timing for every GIF.
- Speech `files` lists audio files actually present in the pinned source;
  `declaredFiles` preserves the original fallbacks, including `.ogg` names not
  present in that upstream revision. All present original `.mp3` clips are copied.
- Follow interactions mentioning other characters retain their original names;
  this collection does not import unrelated characters.

No image is generated, redrawn, resampled, filtered or mirrored into a new file.
The browser can choose the original left and right animations directly.


## Complete Twilight collection

Every Twilight character directory in the pinned source is included. Mrs Sparkle
and Sparkler are separate characters, not Twilight variants. The unicorn Twilight
configuration includes the gala costume, Starswirl, crystal, windblown mane, conga,
balloon, reading, teleportation, breakdown, Discorded, party and other original
scenes. Princess Twilight contains both Normal and Coronation Dress behavior groups,
all original dress transformation links, flight, zoom, crystal and breezie forms.
The Filly includes standing, walking, dancing and its original speech clip.

All 122 Twilight files are copied byte for byte, including drawing sources, GIFs,
MP3s and INI files. Audio is not fabricated: the Princess source has five text-only
speeches and no audio files. Text-only source speeches remain in the preserved configuration and metadata,
but are omitted from runtime dialogue and the speech picker. Only existing
original recordings are played; no system voice or generated effect substitutes them.

Additional artists credited upstream for Twilight:

- Jay Wright — Stand, Trot; Princess Twilight base images.
- humle — Teleport.
- Bot-chan — Rage, Owl, Starswirl, Balloon; Princess Twilight images.
- StarStep — Conga, Discorded, Drag, Gala.
- InfinityDash — Gallop.
- supersaiyanmikito — Crystallized, Breakdown.
- asluc96 — Windblown.
- Pony Noia — Read, PartyHard.
- Deathpony — Magic.
- RJP! — Twilight Sparkle (Filly).

My Little Pony / Twilight Sparkle characters belong to their respective rights
holders. The same upstream CC BY-NC-SA 3.0 license and full preserved credits above
apply to these imported files and catalogue metadata.

To reproduce the Twilight import from a checkout containing the pinned source:

```sh
python scripts/import_twilight_ponies.py /path/to/Desktop-Ponies
```

The importer requires Pillow for reading native GIF frame metadata. It validates
all source byte streams against the pinned Git tree before copying and records
`gitBlobSha1`, SHA-256, native dimensions, original centers and frame durations.
It never redraws, resizes, edits or recompresses an image or audio clip.

The four Sunburst idle GIFs in `sunburst/` come from `Content/Ponies/Sunburst`
at the same pinned revision. Bot-chan is credited for Sunburst. Starlight's
friendship1 scene uses his caped pose and friendship2 shows him without the cape.
