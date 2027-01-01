"""Persistent text commands; legacy tables are preserved and imported once."""
import json
from pathlib import Path
import re
import sqlite3
from .automod import FILTERS
from .errors import UserError, InputError

DEFAULT_PIN_TEXT = "Телеграм - t.me/nikitaskalk / Донат - donationalerts.com/r/nikitasa_"

RESERVED = {*FILTERS, "закреп", "преддел", "пулладд", "пуллдел", "ам", "командел", "казвкл", "казвыкл", "вкл", "выкл", "командадд", "командаизм", "команданастр", "помощь", "банс", "пулл", "эндпулл", "пред", "предвин", "предз", "эндпред", "предадд", "t", "g", "mc", "rb", "cs", "j", "gamen", "titlen"}


def stream_title(value):
    title = value.strip()
    if not 1 <= len(title) <= 140 or any(char in title for char in "\r\n\x00"):
        raise InputError("Название должно содержать 1–140 символов без переносов строк")
    return title


def command_name(value):
    name = value[1:].casefold() if value.startswith("!") else ""
    if not re.fullmatch(r"[\w-]{1,25}", name) or name in RESERVED:
        raise InputError("Имя: ! и 1–25 букв, цифр, подчёркиваний или дефисов. Встроенные имена заняты.")
    return name


class CommandStore:
    def __init__(self, path):
        self.audit_channel = None
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=5)
        try:
            self.connection.execute("PRAGMA journal_mode=WAL")
            self.connection.execute("BEGIN IMMEDIATE")
            existed = self.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='custom_commands'").fetchone()
            self.connection.execute("""CREATE TABLE IF NOT EXISTS custom_commands(
                name TEXT PRIMARY KEY, text TEXT NOT NULL, created_by TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            had_predictions = self.connection.execute("SELECT 1 FROM sqlite_master WHERE name='prediction_commands' AND type='table'").fetchone()
            self.connection.execute("""CREATE TABLE IF NOT EXISTS prediction_commands(
                name TEXT PRIMARY KEY, payload TEXT NOT NULL, created_by TEXT NOT NULL)""")
            self.connection.execute("""CREATE TABLE IF NOT EXISTS poll_commands(
                name TEXT PRIMARY KEY, payload TEXT NOT NULL, created_by TEXT NOT NULL)""")
            self.connection.execute("""CREATE TABLE IF NOT EXISTS category_commands(
                name TEXT PRIMARY KEY, category TEXT NOT NULL, created_by TEXT NOT NULL)""")
            self.connection.execute("""CREATE TABLE IF NOT EXISTS title_commands(
                name TEXT PRIMARY KEY, title TEXT NOT NULL, created_by TEXT NOT NULL)""")
            if not existed:
                self._import_legacy()
            if not had_predictions:
                self._import_legacy_predictions()
            had_rules = self.connection.execute("SELECT 1 FROM sqlite_master WHERE name='blocked_words' AND type='table'").fetchone()
            self.connection.execute("""CREATE TABLE IF NOT EXISTS blocked_words(
                phrase TEXT PRIMARY KEY, duration INTEGER CHECK(duration IS NULL OR duration BETWEEN 1 AND 1209600),
                created_by TEXT NOT NULL)""")
            self.connection.execute("""CREATE TABLE IF NOT EXISTS delete_message_rules(
                phrase TEXT PRIMARY KEY, created_by TEXT NOT NULL)""")
            if not had_rules:
                from .moderation import normalize
                columns = {row[1] for row in self.connection.execute("PRAGMA table_info(blocked_rules)")}
                if {"phrase", "duration", "created_by"} <= columns:
                    for phrase, duration, actor in self.connection.execute("SELECT phrase,duration,created_by FROM blocked_rules"):
                        if not isinstance(phrase, str) or type(duration) is not int or not 1 <= duration <= 1209600:
                            continue
                        phrase = normalize(phrase)
                        if 1 <= len(phrase) <= 200:
                            self.connection.execute("INSERT OR IGNORE INTO blocked_words VALUES(?,?,?)",(phrase,duration,str(actor)))
            self.connection.execute("CREATE TABLE IF NOT EXISTS command_options(name TEXT PRIMARY KEY,payload TEXT NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS command_games(name TEXT PRIMARY KEY,payload TEXT NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS command_counters(name TEXT PRIMARY KEY,value INTEGER NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS panel_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS command_status(name TEXT PRIMARY KEY,enabled INTEGER NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS command_responses(name TEXT PRIMARY KEY,text TEXT NOT NULL)")
            had_activity = self.connection.execute("SELECT 1 FROM sqlite_master WHERE name='command_activity' AND type='table'").fetchone()
            self.connection.execute("CREATE TABLE IF NOT EXISTS command_activity(name TEXT PRIMARY KEY,updated_at TEXT NOT NULL,revision INTEGER NOT NULL)")
            if not had_activity:
                # Text commands already have a real creation date; don't invent dates
                # for untouched built-ins or legacy tables without timestamps.
                for revision, (name, created_at) in enumerate(self.connection.execute(
                    "SELECT name,created_at FROM custom_commands ORDER BY created_at,name").fetchall(), 1):
                    self.connection.execute("INSERT INTO command_activity VALUES(?,?,?)", (name, created_at.replace(' ', 'T') + ('Z' if not created_at.endswith('Z') else ''), revision))
            self.connection.execute("""CREATE TABLE IF NOT EXISTS moderation_log(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                actor_id TEXT NOT NULL, actor_name TEXT NOT NULL,
                source TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
                status TEXT NOT NULL, details TEXT NOT NULL, search_text TEXT NOT NULL)""")
            if "channel" not in {row[1] for row in self.connection.execute("PRAGMA table_info(moderation_log)")}:
                self.connection.execute("ALTER TABLE moderation_log ADD COLUMN channel TEXT NOT NULL DEFAULT ''")
                for entry_id, raw in self.connection.execute("SELECT id,details FROM moderation_log").fetchall():
                    try: channel = json.loads(raw).get("Канал", "").lstrip("#").casefold()
                    except (ValueError, AttributeError): channel = ""
                    if re.fullmatch(r"[a-z0-9_]{1,25}", channel):
                        self.connection.execute("UPDATE moderation_log SET channel=? WHERE id=?", (channel,entry_id))
            self.connection.execute("CREATE INDEX IF NOT EXISTS moderation_log_channel ON moderation_log(channel,id)")
            self.connection.execute("CREATE INDEX IF NOT EXISTS moderation_log_time ON moderation_log(created_at)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS audit_notes(entry_id INTEGER PRIMARY KEY,note TEXT NOT NULL)")
            self.connection.execute("CREATE TABLE IF NOT EXISTS audit_actor_labels(entry_id INTEGER PRIMARY KEY,label TEXT NOT NULL)")
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            self.connection.close()
            raise

    def _import_legacy(self):
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(templates)")}
        if not {"name", "payload", "created_by"} <= columns:
            return
        query = "SELECT name,payload,created_by FROM templates"
        if "kind" in columns:
            query += " WHERE kind='text'"
        for old_name, payload, actor in self.connection.execute(query):
            try:
                name = command_name("!" + old_name)
                text = json.loads(payload)["text"]
                if not isinstance(text, str) or not 1 <= len(text.strip()) <= 450:
                    continue
            except (UserError, ValueError, KeyError, TypeError):
                continue
            self.connection.execute("INSERT OR IGNORE INTO custom_commands(name,text,created_by) VALUES(?,?,?)",
                                    (name, text.strip(), str(actor)))

    def _import_legacy_predictions(self):
        from .events import choices
        for table in ("templates", "templates_archive_v2"):
            columns = {row[1] for row in self.connection.execute(f"PRAGMA table_info({table})")}
            if not {"name", "payload", "created_by", "kind"} <= columns:
                continue
            for old_name, payload, actor in self.connection.execute(
                f"SELECT name,payload,created_by FROM {table} WHERE kind='prediction'"):
                try:
                    name = command_name("!" + old_name)
                    data = json.loads(payload)
                    title, outcomes = data["title"], data["outcomes"]
                    checked = choices(" | ".join([title,*outcomes]),prediction=True)
                    if checked != (title,outcomes) or self.get(name) is not None:
                        continue
                except (UserError,ValueError,KeyError,TypeError):
                    continue
                self.connection.execute("INSERT OR IGNORE INTO prediction_commands VALUES(?,?,?)",
                    (name,json.dumps({"title":title,"outcomes":outcomes},ensure_ascii=False),str(actor)))

    def ensure_name_free(self, name):
        rows = self.list_commands()
        if any(name == row["name"] for row in rows):
            raise InputError("Такая команда уже существует. Выберите другое имя.")
        if any(name in row['options']['aliases'] for row in rows):
            raise InputError('Имя занято псевдонимом другой команды')

    def add(self, name, text, actor, *, options=None):
        self.ensure_name_free(name)
        from .command_templates import validate_template, initial_number_game, log_number_game
        validate_template(text)
        game=initial_number_game(text)
        checked=self.validate_options(name,options,kind="text") if options is not None else None
        try:
            with self.connection:
                self.connection.execute("INSERT INTO custom_commands(name,text,created_by) VALUES(?,?,?)", (name, text, actor))
                if checked is not None:self._write_options(name,checked)
                if game is not None:self._write_game_state(name,game)
                self._touch_command(name)
        except sqlite3.IntegrityError:
            raise InputError("Такая команда уже существует. Выберите другое имя.") from None
        if game is not None:log_number_game(name,game)

    def get(self, name):
        row = self.connection.execute("SELECT text FROM custom_commands WHERE name=?", (name,)).fetchone()
        return row[0] if row else None

    def add_prediction(self, name, title, outcomes, actor, *, duration=120):
        self.ensure_name_free(name)
        from .events import duration_seconds
        duration_seconds(duration, prediction=True)
        try:
            with self.connection:
                self.connection.execute("INSERT INTO prediction_commands VALUES(?,?,?)",
                    (name,json.dumps({"title":title,"outcomes":outcomes,"duration":duration},ensure_ascii=False),actor))
                self._touch_command(name)
        except sqlite3.IntegrityError:
            raise InputError("Такая команда уже существует. Выберите другое имя.") from None

    def get_prediction(self, name):
        row = self.connection.execute("SELECT payload FROM prediction_commands WHERE name=?",(name,)).fetchone()
        return json.loads(row[0]) if row else None

    def delete_prediction(self, name):
        with self.connection:
            found = self.connection.execute("DELETE FROM prediction_commands WHERE name=?", (name,)).rowcount == 1
            if found:self.clear_command_settings(name)
            return found

    def add_poll(self, name, title, outcomes, actor, *, duration=60):
        self.ensure_name_free(name)
        from .events import duration_seconds, validate_choices
        validate_choices([title, *outcomes])
        duration_seconds(duration)
        try:
            with self.connection:
                self.connection.execute("INSERT INTO poll_commands VALUES(?,?,?)",
                    (name,json.dumps({"title":title,"outcomes":outcomes,"duration":duration},ensure_ascii=False),actor))
                self._touch_command(name)
        except sqlite3.IntegrityError:
            raise InputError("Такая команда уже существует. Выберите другое имя.") from None

    def get_poll(self, name):
        row = self.connection.execute("SELECT payload FROM poll_commands WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    def delete_poll(self, name):
        with self.connection:
            found = self.connection.execute("DELETE FROM poll_commands WHERE name=?", (name,)).rowcount == 1
            if found:self.clear_command_settings(name)
            return found

    def add_category(self, name, category, actor):
        self.ensure_name_free(name)
        try:
            with self.connection:
                self.connection.execute("INSERT INTO category_commands VALUES(?,?,?)",(name,category,actor))
                self._touch_command(name)
        except sqlite3.IntegrityError:
            raise InputError("Такая команда уже существует. Выберите другое имя.") from None

    def delete_category(self, name):
        with self.connection:
            deleted = self.connection.execute("DELETE FROM category_commands WHERE name=?", (name,)).rowcount
            if deleted:
                self.clear_command_settings(name)
            return bool(deleted)

    def get_category(self, name):
        row = self.connection.execute("SELECT category FROM category_commands WHERE name=?",(name,)).fetchone()
        return row[0] if row else None

    def add_title(self, name, title, actor):
        title = stream_title(title)
        self.ensure_name_free(name)
        try:
            with self.connection:
                self.connection.execute("INSERT INTO title_commands VALUES(?,?,?)", (name, title, actor))
                self._touch_command(name)
        except sqlite3.IntegrityError:
            raise InputError("Такая команда уже существует. Выберите другое имя.") from None

    def delete_title(self, name):
        with self.connection:
            deleted = self.connection.execute("DELETE FROM title_commands WHERE name=?", (name,)).rowcount
            if deleted:
                self.clear_command_settings(name)
            return bool(deleted)

    def get_title(self, name):
        row = self.connection.execute("SELECT title FROM title_commands WHERE name=?", (name,)).fetchone()
        return row[0] if row else None

    def set_rule(self, phrase, duration, actor):
        with self.connection:
            if duration == "del":
                self.connection.execute("DELETE FROM blocked_words WHERE phrase=?", (phrase,))
                self.connection.execute("INSERT OR REPLACE INTO delete_message_rules VALUES(?,?)", (phrase, actor))
                return
            self.connection.execute("DELETE FROM delete_message_rules WHERE phrase=?", (phrase,))
            self.connection.execute("""INSERT INTO blocked_words VALUES(?,?,?) ON CONFLICT(phrase)
                DO UPDATE SET duration=excluded.duration,created_by=excluded.created_by""", (phrase,duration,actor))

    def deletion_phrases(self):
        return [row[0] for row in self.connection.execute("SELECT phrase FROM delete_message_rules ORDER BY phrase")]

    def rules(self):
        # Permanent bans take priority, then the longest matching timeout.
        return self.connection.execute("SELECT phrase,duration FROM blocked_words ORDER BY duration IS NULL DESC,duration DESC,phrase").fetchall()

    def delete_rule(self, phrase):
        with self.connection:
            deleted = self.connection.execute("DELETE FROM delete_message_rules WHERE phrase=?", (phrase,)).rowcount
            deleted += self.connection.execute("DELETE FROM blocked_words WHERE phrase=?", (phrase,)).rowcount
            return bool(deleted)

    def setting(self, key, default=""):
        row = self.connection.execute("SELECT value FROM panel_settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        with self.connection:
            self.connection.execute("INSERT INTO panel_settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def command_enabled(self, name):
        row = self.connection.execute("SELECT enabled FROM command_status WHERE name=?", (name,)).fetchone()
        return row is None or bool(row[0])

    def set_command_enabled(self, name, enabled):
        with self.connection:
            changed = self.command_enabled(name) != bool(enabled)
            self.connection.execute("INSERT INTO command_status VALUES(?,?) ON CONFLICT(name) DO UPDATE SET enabled=excluded.enabled", (name, int(enabled)))
            if changed:self._touch_command(name)

    def _touch_command(self, name):
        revision = self.connection.execute("SELECT COALESCE(MAX(revision),0)+1 FROM command_activity").fetchone()[0]
        self.connection.execute("""INSERT INTO command_activity VALUES(?,strftime('%Y-%m-%dT%H:%M:%fZ','now'),?)
            ON CONFLICT(name) DO UPDATE SET updated_at=excluded.updated_at,revision=excluded.revision""", (name,revision))

    def list_commands(self):
        rows = [{"name": name, "kind": "builtin", "value": ""} for name in sorted(RESERVED)]
        for name, text in self.connection.execute("SELECT name,text FROM custom_commands ORDER BY name"):
            rows.append({"name": name, "kind": "text", "value": text})
        for name, payload in self.connection.execute("SELECT name,payload FROM prediction_commands ORDER BY name"):
            data = json.loads(payload)
            value = " | ".join([data["title"], *data["outcomes"], str(data.get("duration", 120))])
            rows.append({"name": name, "kind": "prediction", "value": value})
        for name, payload in self.connection.execute("SELECT name,payload FROM poll_commands ORDER BY name"):
            data = json.loads(payload)
            value = " | ".join([data["title"], *data["outcomes"], f'{data["duration"]}с'])
            rows.append({"name": name, "kind": "poll", "value": value})
        for name, category in self.connection.execute("SELECT name,category FROM category_commands ORDER BY name"):
            rows.append({"name": name, "kind": "category", "value": category})
        for name, title in self.connection.execute("SELECT name,title FROM title_commands ORDER BY name"):
            rows.append({"name": name, "kind": "title", "value": title})
        activity = {name:(updated,revision) for name,updated,revision in self.connection.execute("SELECT name,updated_at,revision FROM command_activity")}
        for row in rows:
            row['updated_at'],row['update_order'] = activity.get(row['name'], ('',0))
            state = self.game_state(row['name']) if row['kind'] == 'text' else None
            row['game_status'] = ({'active':not state.get('finished',False), 'winner':state.get('winner',''),
                'attempts':state['attempts'], 'lower':state['lower'], 'upper':state['upper']} if state else None)
        return [dict(row, options=self.options(row["name"]), enabled=self.command_enabled(row["name"]),
                     response=self.response(row["name"]) if row["kind"] == "builtin" else None,
                     editable=row["name"] != "помощь" or row["kind"] != "builtin") for row in rows]

    def response(self, name):
        row = self.connection.execute("SELECT text FROM command_responses WHERE name=?", (name,)).fetchone()
        return row[0] if row else (DEFAULT_PIN_TEXT if name == "закреп" else None)

    def edit_command(self, name, value, *, options=None):
        """Validate before updating; never delete/recreate an existing command."""
        row = next((row for row in self.list_commands() if row["name"] == name), None)
        if row is None:
            raise InputError("Команда не найдена")
        if not isinstance(value, str):
            raise InputError("Укажите текст")
        value = value.strip()
        checked=self.validate_options(name,options) if options is not None else None
        if row["kind"] == "builtin":
            if name == "помощь":
                raise InputError("Список !помощь формируется автоматически")
            if len(value) > 450 or any(char in value for char in "\r\n\x00"):
                raise InputError("Ответ: до 450 символов в одной строке")
            if name == "закреп" and value:
                from .chat_pin import validate_text
                validate_text(value)
            with self.connection:
                if not value:
                    self.connection.execute("DELETE FROM command_responses WHERE name=?", (name,))
                else:
                    self.connection.execute("INSERT INTO command_responses VALUES(?,?) ON CONFLICT(name) DO UPDATE SET text=excluded.text", (name, value))
                if checked is not None:self._write_options(name,checked)
                if self.response(name) != row['response'] or checked is not None and checked != row['options']:
                    self._touch_command(name)
            return
        game=None
        if row["kind"] == "text":
            from .command_templates import validate_template, initial_number_game, log_number_game, has_number_game
            validate_template(value)
            game=initial_number_game(value,self.game_state(name))
            if not 1 <= len(value) <= 450 or "\x00" in value:
                raise InputError("Текст: от 1 до 450 символов")
            table, column, stored = "custom_commands", "text", value
        elif row["kind"] == "title":
            table, column, stored = "title_commands", "title", stream_title(value)
        elif row["kind"] == "category":
            if not 1 <= len(value) <= 100 or any(char in value for char in "\r\n\x00"):
                raise InputError("Категория: от 1 до 100 символов в одной строке")
            table, column, stored = "category_commands", "category", value
        else:
            from .events import event_definition
            prediction = row["kind"] == "prediction"
            title, outcomes, duration = event_definition(value, prediction=prediction)
            table, column = ("prediction_commands" if prediction else "poll_commands"), "payload"
            stored = json.dumps({"title": title, "outcomes": outcomes, "duration": duration}, ensure_ascii=False)
        with self.connection:
            self.connection.execute(f"UPDATE {table} SET {column}=? WHERE name=?", (stored, name))
            if checked is not None:self._write_options(name,checked)
            if game is not None:self._write_game_state(name,game)
            if row['kind'] == 'text' and not has_number_game(value):
                self.connection.execute('DELETE FROM command_games WHERE name=?', (name,))
            if value != row['value'] or checked is not None and checked != row['options']:
                self._touch_command(name)
        if game is not None:log_number_game(name,game)

    def clear_command_settings(self, name):
        for table in ('command_status','command_options','command_counters','command_games','command_activity'):
            self.connection.execute(f'DELETE FROM {table} WHERE name=?',(name,))

    def delete_command(self, name):
        with self.connection:
            found = False
            for table in ("custom_commands", "prediction_commands", "poll_commands", "category_commands", "title_commands"):
                found = bool(self.connection.execute(f"DELETE FROM {table} WHERE name=?", (name,)).rowcount) or found
            if found:self.clear_command_settings(name)
        return found

    def options(self, name):
        from .command_templates import DEFAULT_OPTIONS
        row = self.connection.execute("SELECT payload FROM command_options WHERE name=?", (name,)).fetchone()
        defaults={key:list(value) if isinstance(value,list) else value for key,value in DEFAULT_OPTIONS.items()}
        return {**defaults, **(json.loads(row[0]) if row else {})}

    def validate_options(self, name, options, *, kind=None):
        from .command_templates import validate_options
        kind = kind or next((r["kind"] for r in self.list_commands() if r["name"] == name), "text")
        checked = validate_options(options, kind)
        occupied = {r["name"] for r in self.list_commands() if r["name"] != name}
        for row in self.list_commands():
            if row["name"] != name: occupied.update(row["options"]["aliases"])
        if any(alias in occupied or alias == name for alias in checked["aliases"]):
            raise InputError("Псевдоним занят другой командой")
        return checked

    def set_options(self, name, options):
        if not any(row['name']==name for row in self.list_commands()):raise InputError('Команда не найдена')
        checked = self.validate_options(name, options)
        with self.connection:
            changed = checked != self.options(name)
            self._write_options(name,checked)
            if changed:self._touch_command(name)

    def _write_options(self, name, checked):
        self.connection.execute("INSERT INTO command_options VALUES(?,?) ON CONFLICT(name) DO UPDATE SET payload=excluded.payload",
                                (name,json.dumps(checked,ensure_ascii=False)))

    def has_command(self, name):
        return (name in RESERVED or self.get(name) is not None or self.get_category(name) is not None
                or self.get_title(name) is not None or self.get_prediction(name) is not None
                or self.get_poll(name) is not None)

    def resolve_alias(self, name):
        if self.has_command(name):
            return name
        return next((r["name"] for r in self.list_commands() if name in r["options"]["aliases"]), name)

    def counter(self, name, *, increment=False):
        with self.connection:
            if increment:
                self.connection.execute("INSERT INTO command_counters VALUES(?,1) ON CONFLICT(name) DO UPDATE SET value=value+1", (name,))
            row = self.connection.execute("SELECT value FROM command_counters WHERE name=?", (name,)).fetchone()
        return row[0] if row else 0

    def game_state(self, name):
        row=self.connection.execute('SELECT payload FROM command_games WHERE name=?',(name,)).fetchone()
        return json.loads(row[0]) if row else None

    def set_game_state(self, name, state):
        with self.connection:
            self._write_game_state(name,state)

    def _write_game_state(self, name, state):
        self.connection.execute('INSERT INTO command_games VALUES(?,?) ON CONFLICT(name) DO UPDATE SET payload=excluded.payload',
                                (name,json.dumps(state)))

    def bind_audit_channel(self, channel):
        channel = channel.lstrip("#").casefold()
        if not re.fullmatch(r"[a-z0-9_]{1,25}", channel):raise ValueError("Неверный канал журнала")
        with self.connection:
            self.connection.execute("UPDATE moderation_log SET channel=? WHERE channel=''", (channel,))
        self.audit_channel = channel

    def record_audit(self, *, actor_id, actor_name, source, action, target="", status="success", details=None):
        from .audit import encode_details
        encoded = encode_details(details or {})
        channel = (details or {}).get("Канал", "").lstrip("#").casefold()
        if not re.fullmatch(r"[a-z0-9_]{1,25}", channel):channel = self.audit_channel or ""
        searchable = " ".join((actor_id, actor_name, source, action, target, encoded)).casefold()
        with self.connection:
            self.connection.execute("""INSERT INTO moderation_log(
                actor_id,actor_name,source,action,target,status,details,search_text,channel)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (actor_id, actor_name, source, action, target, status, encoded, searchable, channel))

    def audit_entries(self, *, search="", source="", status="", since="", until="", before=None, limit=50):
        from .audit import HIDDEN_AUDIT_ACTIONS
        placeholders = ",".join("?" for _ in HIDDEN_AUDIT_ACTIONS)
        clauses = [f"action NOT IN ({placeholders})"]
        params = list(HIDDEN_AUDIT_ACTIONS)
        if self.audit_channel is not None:
            clauses.append("channel=?")
            params.append(self.audit_channel)
        for column, value in (("source", source), ("status", status)):
            if value:
                clauses.append(f"{column}=?")
                params.append(value)
        if search:
            clauses.append("""instr(search_text || ' ' || COALESCE(
                (SELECT label FROM audit_actor_labels WHERE entry_id=moderation_log.id),
                CASE WHEN source='twitch' AND actor_id='' THEN 'kbiibiiisi' ELSE '' END),?) > 0""")
            params.append(search.casefold())
        if since:
            clauses.append("created_at>=?")
            params.append(since)
        if until:
            clauses.append("created_at<?")
            params.append(until)
        where = " WHERE " + " AND ".join(clauses)
        total = self.connection.execute("SELECT count(*) FROM moderation_log" + where, params).fetchone()[0]
        if before is not None:
            clauses.append("id<?")
            params.append(before)
        where = " WHERE " + " AND ".join(clauses)
        cursor = self.connection.execute(
            "SELECT id,created_at,actor_id,actor_name,source,action,target,status,details FROM moderation_log"
            + where + " ORDER BY id DESC LIMIT ?", [*params, limit + 1])
        keys = ("id", "created_at", "actor_id", "actor_name", "source", "action", "target", "status", "details")
        rows = [dict(zip(keys, row)) for row in cursor.fetchall()]
        more = len(rows) > limit
        rows = rows[:limit]
        for row in rows:
            row["details"] = json.loads(row["details"])
            note = self.connection.execute("SELECT note FROM audit_notes WHERE entry_id=?", (row["id"],)).fetchone()
            row["note"] = note[0] if note else ""
            row["actor_editable"] = row["source"] == "twitch" and not row["actor_id"]
            label = self.connection.execute("SELECT label FROM audit_actor_labels WHERE entry_id=?", (row["id"],)).fetchone()
            row["actor_display"] = label[0] if label else ("kbiibiiisi" if row["actor_editable"] else row["actor_name"])
        return {"entries": rows, "total": total, "next_before": rows[-1]["id"] if more else None}

    def set_audit_note(self, entry_id, note):
        if not isinstance(note, str) or len(note)>2000 or "\x00" in note:
            raise InputError("Пометка: до 2000 символов")
        if not self.connection.execute("SELECT 1 FROM moderation_log WHERE id=? AND (? IS NULL OR channel=?)", (entry_id,self.audit_channel,self.audit_channel)).fetchone():
            raise InputError("Запись не найдена")
        with self.connection:
            self.connection.execute("INSERT INTO audit_notes VALUES(?,?) ON CONFLICT(entry_id) DO UPDATE SET note=excluded.note", (entry_id,note.strip()))

    def set_audit_actor_label(self, entry_id, label):
        from .audit import PANEL_ACTOR
        row = self.connection.execute(
            "SELECT source,actor_id FROM moderation_log WHERE id=? AND (? IS NULL OR channel=?)", (entry_id,self.audit_channel,self.audit_channel)).fetchone()
        if row is None:
            raise InputError("Запись не найдена")
        if row[0] != "twitch" or row[1]:
            raise InputError("Можно менять только ручную подпись события Twitch без известного автора")
        if not isinstance(label, str) or not re.fullmatch(r"[a-zA-Z0-9_]{1,25}", label.strip()):
            raise InputError("Укажите Twitch-ник: 1–25 латинских букв, цифр или подчёркиваний")
        label = label.strip().lower()
        existing = self.connection.execute("SELECT label FROM audit_actor_labels WHERE entry_id=?", (entry_id,)).fetchone()
        previous = existing[0] if existing else "kbiibiiisi"
        if previous == label:
            return
        with self.connection:
            self.connection.execute(
                "INSERT INTO audit_actor_labels VALUES(?,?) ON CONFLICT(entry_id) DO UPDATE SET label=excluded.label",
                (entry_id, label))
            self.record_audit(actor_id="web", actor_name=PANEL_ACTOR, source="panel",
                action="Изменение ручной подписи автора", target="Запись #" + str(entry_id),
                details={"Изменения": {"Подпись автора": {"Было": previous, "Стало": label}},
                         "Примечание": "Исходный автор события Twitch остаётся неизвестным."})

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.connection.close()
