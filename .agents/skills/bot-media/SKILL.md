---
name: bot-media
description: Work on this bot's media library, themes, companion sprites, Desktop Ponies import, animations, and original audio.
---

Read the relevant sections in `README.md` and asset provenance files under `twitch_bot/static/companion/`.

- For library changes, trace `twitch_bot/library.py`, `media_import.py`, and `static/library.js`. Use `tests/test_library.py` with local fixtures.
- For pet and theme changes, pair the browser tests with `node --test tests/*.cjs`. Verify reduced motion, phone layout, animation bounds, audio interruption, and stored preferences when relevant.
- To regenerate Desktop Ponies metadata, inspect `scripts/import_twilight_ponies.py --help` and the pinned upstream revision in the asset documentation. Install Pillow in the virtual environment before running the importer with the upstream Git checkout. Preserve source attribution and run `python -m pytest -q tests/test_twilight_pony_assets.py`.
