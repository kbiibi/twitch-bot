"""Import a pinned Desktop Ponies character collection without altering artwork.

Usage: python scripts/import_twilight_ponies.py /path/to/Desktop-Ponies [--character starlight]
Requires Pillow for GIF metadata. The checkout must contain the selected source
folders at REVISION; each byte stream is checked against the pinned Git tree.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from urllib.parse import quote

REVISION = '3dbfd54cdcabdebabc61df995c9f84b60d1735c4'
ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / 'twitch_bot/static/companion/desktop-ponies'
COLLECTIONS = {
    'twilight': [
        ('twilight', 'Twilight Sparkle', 'Твайлайт', 0),
        ('twilight_filly', 'Twilight Sparkle (Filly)', 'Твайлайт (жеребёнок)', 0),
        ('twilight_princess', 'Princess Twilight Sparkle', 'Принцесса Твайлайт', 1),
    ],
    'starlight': [
        ('starlight', 'Starlight Glimmer', 'Старлайт Глиммер', 0),
        ('starlight_season5', 'Starlight Glimmer (Season 5)', 'Старлайт (5 сезон)', 0),
    ],
}


def fields(line):
    """INI CSV also allows comma-separated sets inside braces as one column."""
    result, value, quoted, braces = [], [], False, 0
    index = 0
    while index < len(line):
        char = line[index]
        if char == '"':
            if quoted and index + 1 < len(line) and line[index + 1] == '"':
                value.append('"'); index += 2; continue
            quoted = not quoted
            if braces:value.append(char)
        elif char == ',' and not quoted and not braces:
            result.append(''.join(value).strip()); value = []
        else:
            if not quoted:
                if char == '{':braces += 1
                elif char == '}':braces -= 1
            value.append(char)
        index += 1
    result.append(''.join(value).strip())
    return result


def members(value):
    return fields(value[1:-1]) if value.startswith('{') and value.endswith('}') else ([value] if value else [])


def vector(value):
    return [float(part) for part in value.split(',')] if value else [0, 0]


def metadata(path, url, git_blob):
    data = path.read_bytes()
    actual_blob = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
    if actual_blob != git_blob:
        raise ValueError(f'{path}: differs from pinned upstream {REVISION}')
    result = {'url':url, 'bytes':len(data), 'sha256':hashlib.sha256(data).hexdigest(), 'gitBlobSha1':git_blob}
    if path.suffix.casefold() == '.gif':
        from PIL import Image, ImageSequence
        with Image.open(path) as image:
            original_info = dict(image.info)
            durations = [frame.info.get('duration', 0) for frame in ImageSequence.Iterator(image)]
            result.update(width=image.width, height=image.height, frames=image.n_frames,
                          duration=sum(durations), frameDurations=durations,
                          transparent='transparency' in original_info, loop=original_info.get('loop'))
    return result


def parse_variant(character, identifier, directory, label, default_group, assets, ini):
    base = '/assets/companion/desktop-ponies/' + identifier + '/'
    result = {'id':identifier, 'character':character, 'name':directory, 'label':label, 'directory':directory,
              'urlBase':base, 'defaultGroup':default_group, 'ponyIni':base+'pony.ini',
              'groups':[], 'behaviors':[], 'speeches':[], 'effects':[], 'interactions':[], 'assets':assets,
              'ponyName':directory, 'categories':[], 'sourceRows':[]}
    for number, line in enumerate(ini.read_text(encoding='utf-8-sig').splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("'"):continue
        row = fields(line)
        result['sourceRows'].append({'line':number, 'fields':row})
        kind = row[0].casefold()
        value = lambda i, default='': row[i] if len(row)>i else default
        flag = lambda i, default=False: value(i, str(default)).casefold()=='true'
        num = lambda i, default=0: float(value(i) or default)
        source = {'sourceLine':number, 'raw':row}
        if kind=='name':result['ponyName']=value(1)
        elif kind=='categories':result['categories']=row[1:]
        elif kind=='behaviorgroup':result['groups'].append({'id':int(value(1)), 'name':value(2)})
        elif kind=='behavior':
            centers = [vector(value(i)) for i in (19,20)]
            resolved = []
            for center, image_name in zip(centers, [value(6),value(7)]):
                asset = assets[image_name]
                resolved.append([asset['width']/2, asset['height']/2] if center==[0,0] else center)
            result['behaviors'].append(dict(name=value(1), chance=num(2), maxDuration=num(3), minDuration=num(4),
                speed=num(5), right=value(6), left=value(7), movement=value(8), linkedBehavior=value(9),
                startSpeech=value(10), endSpeech=value(11), skip=flag(12), followX=num(13), followY=num(14),
                followTarget=value(15), autoImages=flag(16,True), stoppedBehavior=value(17), movingBehavior=value(18),
                rightCenter=resolved[0], leftCenter=resolved[1], rawRightCenter=centers[0], rawLeftCenter=centers[1],
                dontRepeatAnimation=flag(21), group=int(num(22)), followMode=value(23,'Fixed'), **source))
        elif kind=='speak':
            declared = members(value(3))
            result['speeches'].append(dict(name=value(1), text=value(2), files=[f for f in declared if f in assets],
                declaredFiles=declared, skip=flag(4), group=int(num(5)), **source))
        elif kind=='effect':
            result['effects'].append(dict(name=value(1), behavior=value(2), right=value(3), left=value(4),
                duration=num(5), repeatDelay=num(6), rightLocation=value(7), rightCenter=value(8),
                leftLocation=value(9), leftCenter=value(10), follow=flag(11), preventRepeat=flag(12), **source))
        elif kind=='interaction':
            result['interactions'].append(dict(name=value(1), chance=num(2), distance=num(3), targets=members(value(4)),
                activation=value(5), behaviors=members(value(6)), cooldown=num(7), **source))
    return result


def import_collection(checkout, character="twilight"):
    catalogue_path = DESTINATION/'catalogue.json'
    catalogue = json.loads(catalogue_path.read_text())
    if catalogue['source']['revision'] != REVISION:raise ValueError('Unexpected catalogue source revision')
    for identifier in ('adult','filly','flutterbat'):
        catalogue['variants'][identifier]['character']='fluttershy'
    for identifier, directory, label, default_group in COLLECTIONS[character]:
        source = 'Content/Ponies/' + directory
        manifest = subprocess.check_output(['git','ls-tree','-rz',REVISION,'--',source],cwd=checkout)
        destination = DESTINATION/identifier
        assets = {}
        files = []
        for entry in manifest.split(b'\0'):
            if not entry:continue
            info, filename = entry.decode().split('\t',1)
            _, kind, sha = info.split()
            relative = Path(filename).relative_to(source)
            if kind!='blob' or len(relative.parts)!=1:raise ValueError('Unexpected source structure')
            name = relative.name
            assets[name]=metadata(checkout/filename,'/assets/companion/desktop-ponies/'+identifier+'/'+quote(name),sha)
            files.append((checkout/filename, name))
        if not files:raise ValueError('Missing pinned Git tree')
        destination.mkdir(parents=True,exist_ok=True)
        for path, name in files:shutil.copyfile(path,destination/name)
        catalogue['variants'][identifier] = parse_variant(character,identifier,directory,label,default_group,assets,destination/'pony.ini')
        print(identifier, len(assets),'files,',len(catalogue['variants'][identifier]['behaviors']),'behaviors')
    catalogue_path.write_text(json.dumps(catalogue, ensure_ascii=False, indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout',type=Path)
    parser.add_argument('--character', choices=COLLECTIONS, default='twilight')
    args = parser.parse_args()
    import_collection(args.checkout.resolve(), args.character)
