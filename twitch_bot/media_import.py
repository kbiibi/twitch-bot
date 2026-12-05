"""Index existing episode videos/dubs without inventing sources or downloading media."""
import argparse
import json
from pathlib import Path
import re
import tempfile

from .rest import AUDIO_EXTENSIONS, VIDEO_EXTENSIONS, COUNTS

VOICES = {
    'default': ('Исходная озвучка', 'und'),
    'ru-karusel': ('Русский · Карусель', 'ru'),
    'ru-dub': ('Русский · другая озвучка', 'ru'),
    'en-original': ('English · Original', 'en'),
}
ALIASES = {'ru': 'ru-dub', 'rus': 'ru-dub', 'karusel': 'ru-karusel', 'карусель': 'ru-karusel',
           'en': 'en-original', 'eng': 'en-original', 'english': 'en-original'}


def scan(directory):
    directory = Path(directory).resolve()
    if not directory.is_dir():
        raise ValueError('Папка с видео не найдена')
    episodes, skipped = {}, []
    for file in sorted(directory.rglob('*')):
        if not file.is_file() or file.suffix.lower() not in VIDEO_EXTENSIONS | AUDIO_EXTENSIONS:
            continue
        if not file.resolve().is_relative_to(directory):
            skipped.append(str(file.relative_to(directory)))
            continue
        match = re.search(r's(\d{1,2})e(\d{1,2})|(\d{1,2})x(\d{1,2})', file.stem, re.I)
        if not match:
            skipped.append(str(file.relative_to(directory)))
            continue
        season, episode = int(match[1] or match[3]), int(match[2] or match[4])
        suffix = file.stem[match.end():].strip('-_. ').lower()
        voice = ALIASES.get(suffix, suffix or 'default')
        if season not in COUNTS or not 1 <= episode <= COUNTS[season] or voice not in VOICES:
            skipped.append(str(file.relative_to(directory)))
            continue
        row = episodes.setdefault((season, episode), {'season': season, 'episode': episode, 'sources': [], 'audio_tracks': []})
        field = 'audio_tracks' if file.suffix.lower() in AUDIO_EXTENSIONS else 'sources'
        if any(item['id'] == voice for item in row[field]):
            raise ValueError(f'Повторная озвучка: S{season:02}E{episode:02} {voice}')
        label, language = VOICES[voice]
        row[field].append({'id': voice, 'label': label, 'language': language, 'file': file.relative_to(directory).as_posix()})
    return {'episodes': [episodes[key] for key in sorted(episodes)]}, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', default='data/mlp-media')
    parser.add_argument('--output', default='data/mlp_media.json')
    parser.add_argument('--dry-run', action='store_true', help='Проверить файлы, не записывая каталог')
    parser.add_argument('--overwrite', action='store_true', help='Явно заменить существующий каталог')
    args = parser.parse_args()
    try:
        data, skipped = scan(args.directory)
        count = sum(bool(row['sources']) for row in data['episodes'])
        versions = sum(len(row['sources']) for row in data['episodes'])
        audio = sum(len(row['audio_tracks']) for row in data['episodes'])
        print(f'Серий с видео: {count}/221; версий видео: {versions}; отдельных аудиодорожек: {audio}.')
        if skipped:
            print(f'Пропущено файлов с неизвестным названием/озвучкой: {len(skipped)}.')
        if args.dry_run:
            return
        output = Path(args.output)
        if output.exists() and not args.overwrite:
            raise ValueError('Каталог уже существует. Для замены используйте --overwrite; сначала сохраните ручные ссылки.')
        if not data['episodes']:
            raise ValueError('Подходящие файлы не найдены; каталог не записан')
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=output.parent, delete=False) as temp:
            json.dump(data, temp, ensure_ascii=False, indent=2)
            temporary = Path(temp.name)
        try:
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
        print(f'Каталог записан: {output}')
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc)+'\n')


if __name__ == '__main__':
    main()
