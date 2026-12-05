---
name: bot-operations
description: Configure, back up, diagnose, or deploy this Twitch bot using SQLite, Docker Compose, and Caddy.
---

Use `README.md`, `deploy/README.md`, `.env.example`, `compose.yaml`, and `deploy/Caddyfile` as the operational references.

- Run `python main.py --check` to validate configuration locally. Actual bot startup needs Twitch credentials and contacts Twitch.
- For database changes, inspect `twitch_bot/custom_commands.py` and cover existing data. For backups, use `python scripts/backup_db.py --help` and test against a disposable SQLite database with `tests/test_backup.py`.
- For deployment changes, validate Compose with `docker compose config --quiet` and a configured env file. Verify `/healthz`, the persistent data mount, and Caddy forwarding on the intended deployment. Keep tokens, SQLite data, and browser profiles out of Git.
