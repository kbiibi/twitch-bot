---
name: playwright
description: Use Python Playwright for this bot's web panel, responsive layouts, and local Twitch chat pinning tests.
---

Read `AGENTS.md` and the relevant panel or pinning section in `README.md`. Install the project's test and browser dependencies with `python -m pip install -r requirements-dev.txt -r requirements-pin.txt` inside a virtual environment.

- Run `python -m pytest -q tests/*_browser.py`. The async fixtures in `test_panel_extras_browser.py` and other browser suites serve local test panels and use system Chromium at `/usr/bin/chromium` when available. Else install the matching browser using `python -m playwright install chromium`.
- For panel changes, trace routes and session handling in `twitch_bot/web.py` and the relevant UI in `twitch_bot/static/`. Use the aiohttp application factory from the existing tests.
- Reuse the local fixtures for login, navigation, themes, chat, mobile and keyboard interactions, games, and pet behavior. Use `node --test tests/*.cjs` for JavaScript logic.
- For `!закреп`, read `twitch_bot/chat_pin.py`, `twitch_bot/chat_pin_dom.py`, and `tests/test_chat_pin_browser.py`. Verify identity by the Helix message ID, including confirmation in the pinned area. A live check needs the authorized moderator profile from `pin_login.py` and may publish a message. Use local tests during development.
