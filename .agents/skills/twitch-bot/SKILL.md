---
name: twitch-bot
description: Work on TwitchIO chat handling, custom commands, Twitch Helix integration, OAuth scopes, moderation, polls, predictions, and audit events for this bot.
---

Read `AGENTS.md` before changing command behavior. Start with `main.py` for wiring, then trace the request through `bot.py`, `chat_commands.py`, `service.py`, and the corresponding modules under `twitch_bot/`.

- For command templates and access, inspect `command_templates.py`, `custom_commands.py`, and their tests. Preserve role checks across nested commands, literal template arguments, and silent handling of invalid input. Update `RESERVED` whenever built-in commands change.
- For channel actions, trace token validation in `auth.py` and the relevant methods in `helix.py`, `moderation.py`, `events.py`, or `unban_events.py`. Check the required account role, token identity, and scopes. Use mocked API calls in tests.
- For chat console or audit changes, follow `chat_console.py`, `slash_commands.py`, `chat_audit.py`, and `audit.py`. Verify channel isolation and event attribution in the existing tests.
