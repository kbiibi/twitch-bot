"""Pinned Desktop Ponies models retain source bytes, configuration and native pixels."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct

import pytest

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT/'twitch_bot/static/companion/desktop-ponies'
CATALOGUE = json.loads((ASSETS/'catalogue.json').read_text())
EXPECTED = {
    'twilight':(71,39,26,37,39,0),
    'twilight_filly':(8,6,1,4,4,0),
    'twilight_princess':(43,36,0,27,5,1),
    'starlight':(7,6,0,6,4,0),
    'starlight_season5':(5,4,0,3,4,0),
}


@pytest.mark.parametrize('identifier',EXPECTED)
def test_complete_model_files_match_pinned_git_blobs_and_native_gifs(identifier):
    files,gifs,audio,behaviors,speeches,group = EXPECTED[identifier]
    variant=CATALOGUE['variants'][identifier]
    assert variant['character']==identifier.split('_')[0] and variant['defaultGroup']==group
    assert len(variant['behaviors'])==behaviors and len(variant['speeches'])==speeches
    assert len(variant['assets'])==files
    assert sum(name.endswith('.gif') for name in variant['assets'])==gifs
    assert sum(name.endswith('.mp3') for name in variant['assets'])==audio
    assert {p.name for p in (ASSETS/identifier).iterdir()}==set(variant['assets'])
    for name,asset in variant['assets'].items():
        data=(ASSETS/identifier/name).read_bytes()
        assert asset['bytes']==len(data)
        assert hashlib.sha256(data).hexdigest()==asset['sha256'],name
        assert hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()==asset['gitBlobSha1'],name
        if name.endswith('.gif'):
            assert data[:6] in (b'GIF89a',b'GIF87a')
            assert struct.unpack('<HH',data[6:10])==(asset['width'],asset['height'])
            assert asset['frames']==len(asset['frameDurations'])
            assert asset['duration']==sum(asset['frameDurations'])
    for behavior in variant['behaviors']:
        for facing in ('left','right'):
            assert behavior[facing] in variant['assets']
            assert len(behavior[facing+'Center'])==2
        assert behavior['raw'][1]==behavior['name']
        assert behavior['sourceLine']>0
    for speech in variant['speeches']:
        assert all(file in variant['assets'] for file in speech['files'])
        assert set(speech['files'])<=set(speech['declaredFiles'])


def test_all_original_character_forms_and_costumes_are_present():
    variants=CATALOGUE['variants']
    assert CATALOGUE['source']['revision']=='3dbfd54cdcabdebabc61df995c9f84b60d1735c4'
    for name in ('adult','filly','flutterbat'):assert variants[name]['character']=='fluttershy'
    assert variants['twilight_princess']['groups']==[{'id':1,'name':'Normal'},{'id':2,'name':'Coronation Dress'}]
    adult={b['name']:b for b in variants['twilight']['behaviors']}
    princess={b['name']:b for b in variants['twilight_princess']['behaviors']}
    assert {'Galla_Dress','starswirl','crystallized','Flowing_Mane','Discorded','Conga','party_hard'}<=set(adult)
    assert {'dress stand','dress walk','dress fly','starswirl','breezie','crystallized','zoom'}<=set(princess)
    assert adult['warp1']['linkedBehavior']=='warp2' and adult['warp2']['linkedBehavior']=='warp3'
    assert princess['transformation start r']['linkedBehavior']=='dress transformation finish r'
    assert adult['Read']['movement']=='Sleep'
    assert adult['Drag']['movement']=='Dragged'


def test_ini_parser_keeps_commas_in_sound_paths_and_preserves_all_rows():
    spec=importlib.util.spec_from_file_location('pony_importer',ROOT/'scripts/import_twilight_ponies.py')
    importer=importlib.util.module_from_spec(spec);spec.loader.exec_module(importer)
    assert importer.fields('Speak,"hello","Hi, there!",{"hello, there.mp3","hello, there.ogg"},False,0')==[
        'Speak','hello','Hi, there!','{"hello, there.mp3","hello, there.ogg"}','False','0']
    for identifier in EXPECTED:
        variant=CATALOGUE['variants'][identifier]
        expected=[{'line':number,'fields':importer.fields(line)} for number,line in enumerate(
            (ASSETS/identifier/'pony.ini').read_text(encoding='utf-8-sig').splitlines(),1)
            if line.strip() and not line.lstrip().startswith("'")]
        assert variant['sourceRows']==expected
    sound=next(s for s in CATALOGUE['variants']['twilight']['speeches'] if s['name']=='Soundboard #7')
    assert sound['files']==['good afternoon, my name....mp3']
    assert sound['declaredFiles']==['good afternoon, my name....mp3','good afternoon, my name....ogg']


async def test_all_model_asset_urls_serve_exact_original_bytes(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer
    from twitch_bot.custom_commands import CommandStore
    from twitch_bot.service import CommandService
    from twitch_bot.web import create_app
    with CommandStore(tmp_path/'commands.sqlite') as store:
        async with TestClient(TestServer(create_app(CommandService(store=store),'preview','preview-password'))) as client:
            for identifier in EXPECTED:
                for name, asset in CATALOGUE['variants'][identifier]['assets'].items():
                    response=await client.get(asset['url'])
                    assert response.status==200,asset['url']
                    assert await response.read()==(ASSETS/identifier/name).read_bytes(),name
