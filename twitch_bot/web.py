"""Authenticated local panel sharing the running bot's service and SQLite store."""
import hmac
import ipaddress
import logging
import os
import re
from pathlib import Path
import secrets
import socket
import sqlite3
import time
from urllib.parse import urlsplit

from aiohttp import web

from .errors import UserError, InputError
from .streaks import StreakConflict
from .audit import PANEL_ACTOR, snapshot, diff

STATIC = Path(__file__).with_name("static")


def public_origin(value):
    """Use an explicit HTTPS origin; never trust forwarded headers from clients."""
    if not value:
        return None
    try:
        parsed = urlsplit(value.strip())
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.path not in {"", "/"}
                or parsed.query or parsed.fragment or any(char.isspace() for char in value)
                or "\\" in value):
            raise ValueError
        port = parsed.port
        hostname = parsed.hostname.encode("idna").decode("ascii").lower()
        if len(hostname) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in hostname.split(".")):
            raise ValueError
        if port is not None and not 1 <= port <= 65535:
            raise ValueError
        return "https://" + hostname + (f":{port}" if port and port != 443 else "")
    except (ValueError, UnicodeError):
        raise ValueError("WEB_PUBLIC_URL: HTTPS-адрес сайта без пути, например https://bot.example.com") from None


def create_app(service, channel, password, *, connected=lambda: False, public_url=None, chat_console=None, local_hosts=None):
    service.store.bind_audit_channel(channel)
    origin_url = public_origin(public_url)
    public_host = urlsplit(origin_url).netloc if origin_url else None
    local_hosts = frozenset(local_hosts) if local_hosts is not None else None
    session = secrets.token_urlsafe(32)
    failed_logins = []

    @web.middleware
    async def guard(request, handler):
        # Caddy preserves Host; the upstream HTTP scheme is intentionally ignored
        # only when an explicit public HTTPS origin has been configured.
        host = request.host.lower()
        via_public = bool(public_host and host == public_host)
        if not via_public and ((public_host and local_hosts is None)
                               or (local_hosts is not None and host not in local_hosts)):
            raise web.HTTPForbidden()
        # Same-origin JSON mutations prevent cross-site requests, including login CSRF.
        if request.method not in {"GET", "HEAD"}:
            if request.content_type != "application/json":
                raise web.HTTPUnsupportedMediaType()
            origin = request.headers.get("Origin")
            expected_origin = origin_url if via_public else f"{request.scheme}://{request.host}"
            if origin and origin != expected_origin:
                raise web.HTTPForbidden()
        if request.path.startswith("/api/") and request.path != "/api/login":
            cookie = request.cookies.get("bot_session", "")
            if not hmac.compare_digest(cookie.encode(), session.encode()):
                raise web.HTTPUnauthorized()
        try:
            response = await handler(request)
        except UserError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; style-src 'self'; script-src 'self' https://www.youtube.com; frame-ancestors 'none'; media-src 'self' blob: https:; frame-src https://www.youtube-nocookie.com",
            "Referrer-Policy": "no-referrer",
        })
        return response

    service.channel_name = channel
    app = web.Application(middlewares=[guard], client_max_size=16 * 1024)

    async def payload(request):
        try:
            data = await request.json()
        except (ValueError, UnicodeError):
            raise web.HTTPBadRequest(text="Invalid JSON")
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        return data

    async def login(request):
        failed_logins[:] = [stamp for stamp in failed_logins if stamp > time.monotonic() - 60]
        if len(failed_logins) >= 10:
            raise web.HTTPTooManyRequests()
        data = await payload(request)
        candidate = data.get("password", "")
        if not isinstance(candidate, str) or not hmac.compare_digest(candidate.encode(), password.encode()):
            failed_logins.append(time.monotonic())
            raise web.HTTPUnauthorized()
        response = web.json_response({"ok": True})
        response.set_cookie("bot_session", session, httponly=True, samesite="Strict", secure=bool(public_host and request.host.lower() == public_host) or request.secure)
        return response

    async def logout(request):
        nonlocal session
        session = secrets.token_urlsafe(32)
        response = web.json_response({"ok": True})
        response.del_cookie("bot_session")
        return response

    async def streaks(request):
        tracker = service.streaks
        if tracker is None:
            return web.json_response({"error": "Сбор серий не подключён."}, status=503)
        try:
            if request.method == "POST":
                data = await payload(request)
                await tracker.add_manual(data.get("login"), data.get("count"))
            elif request.method in {"PUT", "DELETE"}:
                await tracker.edit_manual(request.match_info["viewer"], await payload(request),
                                          remove=request.method == "DELETE")
            book = await tracker.open_book()
            return web.json_response({"entries": book.entries()})
        except StreakConflict as exc:
            return web.json_response({"error": str(exc)}, status=409)
        except sqlite3.Error:
            logging.getLogger(__name__).exception("Ошибка базы данных серий просмотров")
            return web.json_response({"error": "База серий недоступна. Обнови рейтинг и попробуй снова."}, status=503)

    async def state(request):
        return web.json_response({
            "channel": channel, "enabled": service.enabled, "connected": bool(connected()),
            "commands": service.store.list_commands(),
            "deck_prediction": await service.deck_predictions.refresh(),
        })

    def record_panel(action, target, before):
        changes = diff(before, snapshot(service))
        if changes:
            service.store.record_audit(actor_id="web", actor_name=PANEL_ACTOR,
                source="panel", action=action, target=target, details={"Изменения": changes})

    async def audit_log(request):
        from datetime import datetime, timezone
        query = request.query
        if query.get("source", "") not in {"", "chat", "panel", "twitch"} or query.get("status", "") not in {"", "success", "failed"}:
            raise web.HTTPBadRequest()
        def timestamp(key):
            value = query.get(key, "")
            if not value:
                return ""
            try:
                stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    raise ValueError
                return stamp.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            except (ValueError, OverflowError):
                raise web.HTTPBadRequest(text="Invalid timestamp") from None
        try:
            before = int(query["before"]) if "before" in query else None
            if before is not None and not 1 <= before <= 9223372036854775807:
                raise ValueError
        except ValueError:
            raise web.HTTPBadRequest() from None
        since, until = timestamp("since"), timestamp("until")
        if since and until and since >= until:
            raise web.HTTPBadRequest()
        search = query.get("search", "")
        if len(search) > 200:
            raise web.HTTPBadRequest()
        result=service.store.audit_entries(
            search=search, source=query.get("source", ""), status=query.get("status", ""),
            since=since, until=until, before=before)
        observer=getattr(chat_console,'unban_events',None)
        result['unban_status']=observer.status_message if observer else 'Разбаны Twitch: наблюдатель не подключён.'
        return web.json_response(result)

    async def audit_note(request):
        data = await payload(request)
        try:
            entry_id = int(request.match_info["entry_id"])
            if not 1 <= entry_id <= 9223372036854775807:raise ValueError
        except ValueError:raise web.HTTPBadRequest() from None
        service.store.set_audit_note(entry_id,data.get("note"))
        return web.json_response({"ok":True})

    async def audit_actor(request):
        data = await payload(request)
        try:
            entry_id = int(request.match_info["entry_id"])
            if not 1 <= entry_id <= 9223372036854775807:
                raise ValueError
        except ValueError:
            raise web.HTTPBadRequest() from None
        service.store.set_audit_actor_label(entry_id, data.get("label"))
        return web.json_response({"ok": True})

    async def bot_state(request):
        data = await payload(request)
        if type(data.get("enabled")) is not bool:
            raise web.HTTPBadRequest()
        before = snapshot(service)
        service.enabled = data["enabled"]
        record_panel("Переключение бота", "Бот", before)
        return await state(request)

    async def command_state(request):
        data = await payload(request)
        name = request.match_info["name"]
        if not any(row["name"] == name for row in service.store.list_commands()):
            raise web.HTTPNotFound()
        if type(data.get("enabled")) is not bool:
            raise web.HTTPBadRequest()
        service.store.set_command_enabled(name, data["enabled"])
        return await state(request)

    async def edit(request):
        data = await payload(request)
        name = request.match_info["name"]
        if not any(row["name"] == name for row in service.store.list_commands()):
            raise web.HTTPNotFound()
        before = snapshot(service)
        options = service.store.validate_options(name, data["options"]) if "options" in data else None
        service.store.edit_command(name, data.get("value"))
        if options is not None: service.store.set_options(name, options)
        record_panel("Редактирование команды", "!" + name, before)
        return await state(request)

    async def bulk_state(request):
        data = await payload(request)
        if type(data.get("enabled")) is not bool:
            raise web.HTTPBadRequest()
        # Only builtins: saved commands retain their individual settings.
        with service.store.connection:
            service.store.connection.executemany(
                "INSERT INTO command_status VALUES(?,?) ON CONFLICT(name) DO UPDATE SET enabled=excluded.enabled",
                [(row["name"], int(data["enabled"])) for row in service.store.list_commands() if row["kind"] == "builtin"])
        return await state(request)

    async def add(request):
        data = await payload(request)
        kind, name, value = (data.get(key, "") for key in ("kind", "name", "value"))
        from .custom_commands import command_name
        verbs = {"text": "командадд", "prediction": "предадд", "poll": "пулладд", "category": "gamen"}
        if not isinstance(kind, str) or kind not in verbs or not isinstance(name, str) or not isinstance(value, str):
            raise web.HTTPBadRequest()
        checked_name = command_name(name)
        options = service.store.validate_options(checked_name, data.get("options", {}), kind=kind)
        if any(checked_name in row["options"]["aliases"] for row in service.store.list_commands()):
            raise InputError("Имя занято псевдонимом")
        # Execute through existing validation and role checks. Site is an owner control surface.
        if not service.enabled or not service.store.command_enabled(verbs[kind]):
            return web.json_response({"error": "Включите бота и команду создания перед сохранением."}, status=409)
        creation_value="-- "+value if kind=="text" else value
        replies = await service.execute(f"!{verbs[kind]} {name} {creation_value}", actor_id="web", can_manage=True, source="panel")
        if not replies:
            return web.json_response({"error": "Создание команды сейчас недоступно: проверьте задержки и условия команды создания."}, status=409)
        service.store.set_options(checked_name, options)
        return web.json_response({"replies": replies})

    async def preview_command(request):
        from .command_templates import Template
        data=await payload(request)
        name,value,arguments=(data.get(key,'') for key in ('name','value','arguments'))
        if not isinstance(name,str) or not re.fullmatch(r'[\w-]{1,25}',name) or not isinstance(value,str) or not 1<=len(value)<=450 or not isinstance(arguments,str) or len(arguments)>500:
            raise InputError('Проверьте имя, текст и аргументы предпросмотра')
        template=Template(service,name.casefold(),arguments,channel,'preview')
        rendered=await template.render(value)
        if len(rendered)>450:raise InputError('Ответ после подстановки длиннее 450 символов')
        return web.json_response({'text':rendered})

    async def delete(request):
        name = service.store.deletion_name("!" + request.match_info["name"])
        before = snapshot(service)
        if not service.store.delete_command(name):
            raise web.HTTPNotFound()
        record_panel("Удаление команды", "!" + name, before)
        return await state(request)

    async def execute(request):
        from .command_templates import ActionReply
        data = await payload(request)
        content = data.get("command", "")
        if not isinstance(content, str) or not 1 <= len(content) <= 2000:
            raise web.HTTPBadRequest()
        send_reply = data.get("send_reply", False)
        if type(send_reply) is not bool:
            raise web.HTTPBadRequest()
        from_deck = data.get('from_deck', False)
        if type(from_deck) is not bool:raise web.HTTPBadRequest()
        replies = (await service.execute_from_deck(content) if from_deck else
                   await service.execute(content, actor_id="web", can_manage=True, source="panel"))
        executed = bool(getattr(replies, "confirmed", bool(replies)))
        if not send_reply:
            return web.json_response({"replies": replies, "executed": executed})
        # Execution can change channel state. A delivery failure must never replay it.
        result = {"replies": replies, "executed": executed, "sent_count": 0, "sent": False}
        if not replies or getattr(replies, "private", False):
            return web.json_response(result)
        if chat_console is None:
            result["delivery_error"] = "Команда обработана, но отправка в чат недоступна: консоль не подключена."
        else:
            for reply in replies:
                if not isinstance(reply, str) or reply.lstrip().startswith(("/", ".")):
                    result["delivery_error"] = "Команда обработана. Ответ, начинающийся со слэш-команды, не отправлен."
                    break
                try:
                    if isinstance(reply, ActionReply):
                        await chat_console.send(reply, "bot", action=True)
                    else:
                        await chat_console.send(reply, "bot")
                except UserError as exc:
                    result["delivery_error"] = "Команда обработана. " + str(exc)
                    break
                except Exception:
                    result["delivery_error"] = "Команда обработана, но отправка ответа не подтверждена. Проверьте чат перед повтором."
                    break
                result["sent_count"] += 1
            result["sent"] = bool(replies) and result["sent_count"] == len(replies)
        return web.json_response(result)

    async def deck_prediction_action(request):
        data = await payload(request)
        result = await service.deck_predictions.act(data.get('id'), data.get('action'), data.get('outcome_id'))
        return web.json_response({'prediction':result})

    async def library_index(request):
        from .library import catalogue
        return web.json_response({"books": catalogue()})

    async def library_book(request):
        from .library import find_book
        book = find_book(request.match_info["book_id"])
        if book is None:
            raise web.HTTPNotFound()
        return web.json_response(book)

    async def live_chat(request):
        if chat_console is None:
            return web.json_response({"error": "Консоль доступна при запуске вместе с ботом через main.py"}, status=503)
        try:
            after = int(request.query.get("after", "0"))
            if not 0 <= after <= 9223372036854775807:
                raise ValueError
        except ValueError:
            raise web.HTTPBadRequest() from None
        stream = request.query.get("stream", "")
        if len(stream) > 64:
            raise web.HTTPBadRequest()
        return web.json_response(chat_console.snapshot(after=after, stream=stream))

    async def send_chat(request):
        if chat_console is None:
            return web.json_response({"error": "Консоль чата не подключена"}, status=503)
        data = await payload(request)
        return web.json_response(await chat_console.send(data.get("text"), data.get("sender")))

    async def rest_catalogue(request):
        from .rest import RestLibrary
        try:
            return web.json_response(RestLibrary().catalogue())
        except (ValueError, OSError):
            return web.json_response({"error": "Не удалось прочитать список видео. Проверьте файл MLP_MEDIA_MANIFEST."}, status=400)

    async def rest_media(request):
        from .rest import RestLibrary, COUNTS
        try:
            season, episode = int(request.match_info["season"]), int(request.match_info["episode"])
            if season not in COUNTS or not 1 <= episode <= COUNTS[season]:
                raise ValueError
            file = RestLibrary().local_file(season, episode, request.match_info.get("source_id"), audio="/audio/" in request.path)
        except (ValueError, TypeError, OSError):
            raise web.HTTPNotFound() from None
        if file is None:
            raise web.HTTPNotFound()
        return web.FileResponse(file)

    async def training_cases(request):
        import json
        return web.json_response({"cases": json.loads(Path(__file__).with_name("training_cases.json").read_text(encoding="utf-8"))})

    async def health(request):
        return web.json_response({"status": "ok"})

    async def index(request):
        return web.FileResponse(STATIC / "index.html")

    app.router.add_get("/", index)
    app.router.add_get("/healthz", health)
    app.router.add_post("/api/login", login)
    app.router.add_post("/api/logout", logout)
    app.router.add_get("/api/state", state)
    app.router.add_get("/api/rest", rest_catalogue)
    app.router.add_get("/api/rest/media/{season}/{episode}", rest_media)
    app.router.add_get("/api/rest/media/{season}/{episode}/{source_id}", rest_media)
    app.router.add_get("/api/rest/audio/{season}/{episode}/{source_id}", rest_media)
    app.router.add_get("/api/training/scenarios", training_cases)
    app.router.add_get("/api/streaks", streaks)
    app.router.add_post("/api/streaks", streaks)
    app.router.add_put("/api/streaks/{viewer}", streaks)
    app.router.add_delete("/api/streaks/{viewer}", streaks)
    app.router.add_get("/api/chat", live_chat)
    app.router.add_post("/api/chat/send", send_chat)
    app.router.add_get("/api/library", library_index)
    app.router.add_get("/api/library/{book_id}", library_book)
    app.router.add_get("/api/audit", audit_log)
    app.router.add_patch("/api/audit/{entry_id}/actor", audit_actor)
    app.router.add_patch("/api/audit/{entry_id}/note", audit_note)
    app.router.add_patch("/api/bot", bot_state)
    app.router.add_post("/api/commands/bulk", bulk_state)
    app.router.add_post("/api/commands/preview", preview_command)
    app.router.add_patch("/api/commands/{name}", command_state)
    app.router.add_put("/api/commands/{name}", edit)
    app.router.add_post("/api/commands", add)
    app.router.add_delete("/api/commands/{name}", delete)
    app.router.add_post("/api/execute", execute)
    app.router.add_post("/api/deck/prediction", deck_prediction_action)
    app.router.add_static("/assets/", STATIC)
    return app


def mobile_address():
    """Return only an explicitly opted-in RFC1918 interface, never a public bind."""
    enabled = os.getenv("WEB_MOBILE_ENABLED", "0").strip().lower()
    if enabled not in {"0", "1", "false", "true", "no", "yes", "off", "on"}:
        raise ValueError("WEB_MOBILE_ENABLED: 0 или 1")
    if enabled in {"0", "false", "no", "off"}:
        return None
    private_networks = tuple(ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

    def lan_ip(value):
        try:
            address = ipaddress.ip_address(value)
            return address.version == 4 and any(address in network for network in private_networks)
        except ValueError:
            return False

    host = os.getenv("WEB_MOBILE_HOST", "").strip()
    if host and not lan_ip(host):
        raise ValueError("WEB_MOBILE_HOST: локальный IPv4 компьютера, например 192.168.1.10")
    if not host:
        candidates = []
        # A UDP connect chooses an interface without sending any packets.
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
                route.connect(("192.0.2.1", 80))
                candidates.append(route.getsockname()[0])
        except OSError:
            pass
        try:
            candidates.extend(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass
        host = next((value for value in candidates if lan_ip(value)), "")
        if not host:
            raise ValueError("Не найден адрес домашней сети. Укажите WEB_MOBILE_HOST — IPv4 компьютера в Wi-Fi.")
    try:
        port = int(os.getenv("WEB_MOBILE_PORT", "8081"))
        if not 1024 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError("WEB_MOBILE_PORT: число от 1024 до 65535") from None
    return host, port


def host_header(host, port):
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


async def start_panel(service, channel, *, connected=lambda: False, chat_console=None):
    # No new mandatory .env variables. A random local password is printed once per run.
    password = os.getenv("WEB_PASSWORD", "")
    if not password:
        password = secrets.token_urlsafe(18)
        print(f"Пароль локальной панели: {password}", flush=True)
    host = os.getenv("WEB_HOST", "127.0.0.1")
    try:
        port = int(os.getenv("WEB_PORT", "8080"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError("WEB_PORT: число от 1 до 65535") from None
    mobile = mobile_address()
    public_url = public_origin(os.getenv("WEB_PUBLIC_URL", ""))
    local_hosts = {host_header(host, port), f"localhost:{port}", f"127.0.0.1:{port}", f"[::1]:{port}"}
    if mobile:
        local_hosts.add(host_header(*mobile))
    # Preserve explicit public-host validation for proxy deployments.
    if public_url:
        local_hosts = {host_header(*mobile)} if mobile else None
    runner = web.AppRunner(create_app(service, channel, password, connected=connected, public_url=public_url,
                                     chat_console=chat_console, local_hosts=local_hosts), access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, host, port).start()
        if mobile and mobile != (host, port):
            await web.TCPSite(runner, *mobile).start()
    except BaseException:
        await runner.cleanup()
        raise
    logging.getLogger("twitch_bot").info("Панель управления: %s", public_url or f"http://{host_header(host, port)}")
    if mobile:
        logging.getLogger("twitch_bot").info("Панель с телефона (тот же Wi-Fi): http://%s", host_header(*mobile))
    return runner
