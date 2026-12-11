#!/usr/bin/env python3
"""Fetch pinned upstream model packages once; runtime inference stays local.

No camera images or biometric data are transmitted by this installer.
"""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parent
FILES = {}


def fetch(url):
    print('Downloading', url, flush=True)
    with urllib.request.urlopen(url, timeout=90) as response:
        return response.read()


def save(relative, data, source):
    path = ROOT / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    FILES[relative] = {'sha256': hashlib.sha256(data).hexdigest(), 'source': source, 'bytes': len(data)}


def package(name, version, folder, select):
    url = 'https://registry.npmjs.org/' + name + '/-/' + name.split('/')[-1] + '-' + version + '.tgz'
    with tarfile.open(fileobj=io.BytesIO(fetch(url))) as archive:
        for member in archive.getmembers():
            relative = member.name.removeprefix('package/')
            if member.isfile() and select(relative):
                # Explicit basename selection; no archive paths are extracted.
                save('assets/' + folder + '/' + Path(relative).name, archive.extractfile(member).read(), url)


def model_json(url, folder, manifest_key):
    raw = fetch(url)
    save('assets/' + folder + '/model.json', raw, url)
    model = json.loads(raw)
    for group in model[manifest_key]:
        for filename in group['paths']:
            if Path(filename).name != filename:
                raise ValueError('Unexpected model weight filename')
            source = url.rsplit('/', 1)[0] + '/' + filename
            save('assets/' + folder + '/' + filename, fetch(source), source)


def prepare_ui():
    package('chart.js','4.4.8','charts',lambda p:p in {'dist/chart.umd.js','LICENSE.md'})
    package('@fortawesome/fontawesome-free','6.4.0','icons',lambda p:p in {'css/all.min.css','LICENSE.txt'} or (p.startswith('webfonts/') and Path(p).suffix in {'.woff2','.ttf'}))
    css=ROOT/'assets/icons/all.min.css'
    save('assets/icons/all.min.css',css.read_bytes().replace(b'../webfonts/',b'./'),FILES['assets/icons/all.min.css']['source'])


def main():
    package('@tensorflow/tfjs', '4.22.0', 'tfjs', lambda p: p in {'dist/tf.min.js', 'LICENSE'})
    package('@tensorflow-models/coco-ssd', '2.2.3', 'coco', lambda p: p in {'dist/coco-ssd.min.js', 'LICENSE'})
    model_json('https://storage.googleapis.com/tfjs-models/savedmodel/ssdlite_mobilenet_v2/model.json', 'devices', 'weightsManifest')
    package('@mediapipe/face_mesh', '0.4.1633559619', 'face_mesh',
            lambda p: '/' not in p and (Path(p).suffix in {'.js','.wasm','.data','.binarypb','.tflite'} or p == 'LICENSE'))
    package('@mediapipe/camera_utils', '0.3.1675466862', 'camera', lambda p: p in {'camera_utils.js','LICENSE'})
    package('face-api.js', '0.22.2', 'face_api', lambda p: p in {'dist/face-api.min.js','LICENSE'})
    base = 'https://raw.githubusercontent.com/justadudewhohacks/face-api.js/0.22.2/weights/'
    for model in ('ssd_mobilenetv1', 'face_landmark_68', 'face_recognition'):
        filename = model + '_model-weights_manifest.json'
        raw = fetch(base + filename)
        save('assets/face_weights/' + filename, raw, base + filename)
        for group in json.loads(raw):
            for filename in group['paths']:
                if Path(filename).name != filename:
                    raise ValueError('Unexpected face weight filename')
                save('assets/face_weights/' + filename, fetch(base + filename), base + filename)
    prepare_ui()
    # Publish the allowlist only after all downloads succeed.
    path = ROOT / 'assets/manifest.json'
    path.write_text(json.dumps({'files': FILES}, indent=2) + '\n')
    print('Prepared', len(FILES), 'local assets;', sum(f['bytes'] for f in FILES.values()), 'bytes', flush=True)


if __name__ == '__main__':
    main()
