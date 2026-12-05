import json
import pytest
from twitch_bot.rest import RestLibrary, DEFAULT_PLAYLIST


def library(tmp_path, rows):
    manifest = tmp_path / 'sources.json'
    manifest.write_text(json.dumps({'episodes': rows}), encoding='utf-8')
    return RestLibrary(tmp_path / 'media', manifest)


def test_all_seasons_without_invented_sources(tmp_path):
    result = library(tmp_path, []).catalogue()
    assert len(result['seasons']) == 9
    assert sum(len(s['episodes']) for s in result['seasons']) == 221
    assert len(result['seasons'][2]['episodes']) == 13
    assert result['configured'] == 0
    assert result['playlist_url'] == DEFAULT_PLAYLIST


@pytest.mark.parametrize('url', ['http://example.org/a.mp4', 'javascript:alert(1)', 'https://user:secret@example.org/a', 'https://youtube.com/watch?v=bad'])
def test_invalid_sources(tmp_path, url):
    lib = library(tmp_path, [{'season': 1, 'episode': 1, 'url': url}])
    assert lib.catalogue()['unavailable'] == 1


def test_youtube_and_local_files(tmp_path):
    lib = library(tmp_path, [{'season': 1, 'episode': 1, 'url': DEFAULT_PLAYLIST}, {'season': 1, 'episode': 2, 'file': 'episode.mp4'}])
    lib.directory.mkdir()
    (lib.directory / 'episode.mp4').write_bytes(b'video')
    episodes = lib.catalogue()['seasons'][0]['episodes']
    assert episodes[0]['source']['url'] == 'https://www.youtube-nocookie.com/embed/xfDOoxNICVM'
    assert episodes[1]['source']['url'] == '/api/rest/media/1/2'
    assert lib.local_file(1, 2).read_bytes() == b'video'


@pytest.mark.parametrize('symlink', [False, True])
def test_private_files_cannot_escape_media_directory(tmp_path, symlink):
    secret = tmp_path / 'secret.mp4'
    secret.write_bytes(b'private')
    lib = library(tmp_path, [{'season': 1, 'episode': 1, 'file': 'escape.mp4' if symlink else '../secret.mp4'}])
    lib.directory.mkdir()
    if symlink:
        (lib.directory / 'escape.mp4').symlink_to(secret)
    assert lib.catalogue()['configured'] == 0
    with pytest.raises(ValueError):
        lib.local_file(1, 1)


@pytest.mark.parametrize('rows', [[{'season': 3, 'episode': 14}], [{'season': True, 'episode': 1}], [{'season': 1, 'episode': 1}] * 2])
def test_invalid_numbering(tmp_path, rows):
    with pytest.raises(ValueError):
        library(tmp_path, rows).catalogue()


def test_dub_variants_and_separate_audio_are_not_fake_options(tmp_path):
    row = {'season': 1, 'episode': 1, 'sources': [
        {'id': 'ru-karusel', 'label': 'Карусель', 'language': 'ru', 'file': 'ru.mp4'},
        {'id': 'en-original', 'label': 'English', 'language': 'en', 'file': 'en.mp4'}],
        'audio_tracks': [{'id': 'ru-dub', 'label': 'Русская дорожка', 'language': 'ru', 'file': 'dub.m4a'}]}
    lib = library(tmp_path, [row])
    lib.directory.mkdir()
    for name in ('ru.mp4', 'en.mp4', 'dub.m4a'):
        (lib.directory / name).write_bytes(b'media')
    ep = lib.catalogue()['seasons'][0]['episodes'][0]
    assert [x['id'] for x in ep['sources']] == ['ru-karusel', 'en-original']
    assert ep['sources'][0]['url'] == '/api/rest/media/1/1/ru-karusel'
    assert ep['audio_tracks'][0]['url'] == '/api/rest/audio/1/1/ru-dub'
    assert lib.local_file(1, 1, 'en-original') == lib.directory / 'en.mp4'
    assert lib.local_file(1, 1, 'ru-dub', audio=True) == lib.directory / 'dub.m4a'
    assert lib.local_file(1, 1, 'missing') is None


def test_missing_dub_does_not_hide_available_version(tmp_path):
    lib = library(tmp_path, [{'season': 1, 'episode': 1, 'sources': [
        {'id': 'ru', 'file': 'missing.mp4'}, {'id': 'en', 'url': DEFAULT_PLAYLIST}]}])
    result = lib.catalogue()
    assert result['unavailable'] == 1
    assert result['configured'] == 1
    assert [s['id'] for s in result['seasons'][0]['episodes'][0]['sources']] == ['en']


@pytest.mark.parametrize('variants', [None, {}, [{'id': '../secret'}], [{'id': 'same'}, {'id': 'same'}], [{'id': 1}]])
def test_invalid_variant_definitions_rejected(tmp_path, variants):
    lib = library(tmp_path, [{'season': 1, 'episode': 1, 'sources': variants}])
    with pytest.raises(ValueError):
        lib.catalogue()


def test_audio_traversal_rejected(tmp_path):
    (tmp_path/'secret.mp3').write_bytes(b'secret')
    lib = library(tmp_path, [{'season': 1, 'episode': 1, 'audio_tracks': [{'id': 'ru', 'file': '../secret.mp3'}]}])
    assert lib.catalogue()['unavailable'] == 1
    with pytest.raises(ValueError):
        lib.local_file(1, 1, 'ru', audio=True)


def test_import_existing_files_by_real_names(tmp_path):
    from twitch_bot.media_import import scan
    for name in ('S01E01.ru-karusel.mp4', 'S01E01.en.mp4', 'S01E01.ru-dub.m4a', 'S03E14.en.mp4', 'S02E01.unknown.mp4'):
        (tmp_path/name).write_bytes(b'media')
    data, skipped = scan(tmp_path)
    assert len(data['episodes']) == 1
    assert {x['id'] for x in data['episodes'][0]['sources']} == {'ru-karusel', 'en-original'}
    assert data['episodes'][0]['audio_tracks'][0]['id'] == 'ru-dub'
    assert len(skipped) == 2
