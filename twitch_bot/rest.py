"""Season catalogue with explicit video versions and private local media serving."""
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PLAYLIST = "https://www.youtube.com/watch?v=xfDOoxNICVM&list=PLAmxX_uBrtr26vAeQ1XwNZMHw6cir2Yby"
COUNTS = {season: 13 if season == 3 else 26 for season in range(1, 10)}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".ogv", ".m4v"}
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".ogg", ".wav", ".opus"}
SOURCE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


class RestLibrary:
    def __init__(self, directory=None, manifest=None):
        self.directory = Path(directory or os.getenv("MLP_MEDIA_DIRECTORY") or ROOT / "data/mlp-media").resolve()
        self.manifest = Path(manifest or os.getenv("MLP_MEDIA_MANIFEST") or ROOT / "data/mlp_media.json")

    def entries(self):
        if not self.manifest.exists():
            return {}
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("episodes", []), list):
            raise ValueError("Неверный формат списка видео")
        result = {}
        for row in data.get("episodes", []):
            if not isinstance(row, dict):
                raise ValueError("Неверная запись видео")
            season, episode = row.get("season"), row.get("episode")
            if type(season) is not int or type(episode) is not int or season not in COUNTS or not 1 <= episode <= COUNTS[season]:
                raise ValueError("Неверный номер сезона или серии")
            if (season, episode) in result:
                raise ValueError("Повторная серия в списке видео")
            for field in ("sources", "audio_tracks"):
                variants = row.get(field, [])
                if not isinstance(variants, list) or len(variants) > 20:
                    raise ValueError("Неверный список озвучек")
                seen = set()
                for variant in variants:
                    if not isinstance(variant, dict) or not isinstance(variant.get("id"), str) or not SOURCE_ID.fullmatch(variant["id"]) or variant["id"] in seen:
                        raise ValueError("Неверный или повторный идентификатор озвучки")
                    seen.add(variant["id"])
            result[season, episode] = row
        return result

    def safe_file(self, value, *, audio=False):
        if not isinstance(value, str) or not value:
            raise ValueError("Неверное имя медиафайла")
        file = (self.directory / value).resolve()
        extensions = AUDIO_EXTENSIONS if audio else VIDEO_EXTENSIONS
        if not file.is_relative_to(self.directory) or not file.is_file() or file.suffix.lower() not in extensions:
            raise ValueError("Медиафайл недоступен")
        return file

    def source(self, row, *, source_id=None, audio=False):
        if "file" in row:
            self.safe_file(row["file"], audio=audio)
            base = "audio" if audio else "media"
            suffix = "/" + source_id if source_id else ""
            return {"kind": "audio" if audio else "video", "url": f"/api/rest/{base}/{row['season']}/{row['episode']}{suffix}"}
        url = row.get("url", "")
        if not isinstance(url, str) or any(ord(c) < 33 for c in url) or "\\" in url:
            raise ValueError("Неверная ссылка на видео")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Для видео нужна HTTPS-ссылка")
        host = parsed.hostname.lower()
        if host in {"youtube.com", "www.youtube.com", "youtu.be", "www.youtube-nocookie.com"}:
            if audio:
                raise ValueError("YouTube не является отдельным аудиофайлом")
            video_id = parsed.path.strip("/") if host == "youtu.be" else (
                parse_qs(parsed.query).get("v", [""])[0] if parsed.path == "/watch" else
                parsed.path.split("/")[2] if parsed.path.startswith(("/embed/", "/shorts/")) else "")
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                raise ValueError("Нужна ссылка на конкретное видео YouTube")
            return {"kind": "youtube", "url": "https://www.youtube-nocookie.com/embed/" + video_id}
        return {"kind": "audio" if audio else "video", "url": url}

    def catalogue(self):
        entries = self.entries()
        seasons, errors = [], 0
        for season, count in COUNTS.items():
            episodes = []
            for episode in range(1, count + 1):
                row = entries.get((season, episode), {})
                sources, tracks = [], []
                variants = row.get("sources") or ([{**row, "id": "default", "label": row.get("label", "Исходная озвучка")}] if ("file" in row or "url" in row) else [])
                for audio, variants_list, output in [(False, variants, sources), (True, row.get("audio_tracks", []), tracks)]:
                    for variant in variants_list:
                        try:
                            media = self.source({**variant, "season": season, "episode": episode},
                                                source_id=variant["id"] if audio or row.get("sources") else None, audio=audio)
                            output.append({**media, "id": variant["id"], "label": str(variant.get("label", variant["id"]))[:100],
                                           "language": str(variant.get("language", "und"))[:20]})
                        except (ValueError, TypeError, OSError):
                            errors += 1
                episodes.append({"number": episode, "title": str(row.get("title", f"Серия {episode}"))[:150],
                                 "source": {k: sources[0][k] for k in ("kind", "url")} if sources else None,
                                 "sources": sources, "audio_tracks": tracks})
            seasons.append({"number": season, "episodes": episodes})
        return {"seasons": seasons, "configured": sum(bool(ep["sources"]) for season in seasons for ep in season["episodes"]),
                "unavailable": errors, "playlist_url": DEFAULT_PLAYLIST}

    def local_file(self, season, episode, source_id=None, *, audio=False):
        row = self.entries().get((season, episode))
        if not row:
            return None
        if source_id is not None:
            variants = row.get("audio_tracks" if audio else "sources", [])
            row = next((variant for variant in variants if variant["id"] == source_id), {})
        if "file" not in row:
            return None
        return self.safe_file(row["file"], audio=audio)
