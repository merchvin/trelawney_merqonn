"""Fetch the latest IONOS price report using the Fotostudio interpreter."""
import base64
import hashlib
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'apps' / 'fotostudio'))
import uploader


class IonosKeys(uploader.paramiko.MissingHostKeyPolicy):
    def missing_host_key(self, client, hostname, key):
        digest = base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')
        if digest not in {
            'J4oM+B2g7zZWAI3DolXR1e4vdIMrGO301kEN14/slsQ',
            'psLDE8kfhoS9GWrc/GTrdlPvyKPcWcGZv2JxOCvwF3w',
            '1gx2w8Rtv3wCgi7Jh8myf/KVd72cRQbow03UP8P095Q',
        }:
            raise RuntimeError('IONOS-Hostschlüssel prüfen')


def sync():
    cfg, err = uploader.load_upload_config(ROOT/'shared/config/upload_config.json')
    if err:
        raise RuntimeError(err)
    uploader.paramiko.AutoAddPolicy = IonosKeys
    client, sftp = uploader._connect_sftp(cfg)
    folder = ROOT/'shared/catalogs/Preiswatch'
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with sftp.open('.mq-preiswatch/shared/catalogs/Preiswatch/index.html','rb') as f:
            data = f.read(500000)
        if not data.startswith(b'<!doctype html>') or not data.endswith(b'</html>'):
            raise ValueError('Bericht unvollständig')
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
            tmp.write(data)
        Path(tmp.name).replace(folder/'index.html')
    finally:
        sftp.close()
        client.close()


if __name__ == '__main__':
    sync()
