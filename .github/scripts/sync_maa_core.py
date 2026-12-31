"""Republish the official stable Linux x86_64 archive as verifiable Gitee attachments."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

REPO = 'MaaAssistantArknights/MaaAssistantArknights'
GITEE = 'https://gitee.com/api/v5/repos/opusfolio/MaaAssistantArknights'
PART_SIZE = 24 * 1024**2


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class AssetRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if parts.scheme != 'https' or parts.netloc not in {
            'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'
        }:
            raise ValueError('Unexpected release redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def retry_read(label, read):
    # No automatic replay of POSTs. A later run checks for existing parts first.
    for attempt in range(1, 4):
        print(label, 'attempt', attempt, flush=True)
        try:
            return read()
        except urllib.error.HTTPError as error:
            if error.code not in (408, 500, 502, 503, 504) or attempt == 3:
                raise
            print('HTTP', error.code, flush=True)
        except (OSError, http.client.HTTPException) as error:
            reason = getattr(error, 'reason', error)
            print('Read error:', type(reason).__name__, getattr(reason, 'errno', None), flush=True)
            if attempt == 3:
                raise
        time.sleep(attempt * 3)


def api(url, data=None, content_type='application/json'):
    headers = {'User-Agent': 'MAA-Web-Control-Mirror', 'Accept': 'application/json'}
    if data is not None:
        if not url.startswith(GITEE + '/releases') or not os.getenv('GITEE_TOKEN'):
            raise ValueError('Missing Gitee write authorization')
        headers.update(Authorization='token ' + os.environ['GITEE_TOKEN'], **{'Content-Type': content_type})
    elif url.startswith('https://api.github.com/') and os.getenv('GH_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GH_TOKEN']
    request = urllib.request.Request(url, data=data, headers=headers)
    def read():
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=240 if data else 25) as r:
            return json.loads(r.read(4 * 1024**2))
    label = urlsplit(url).hostname + ' ' + urlsplit(url).path
    if data is None:
        return retry_read('Reading ' + label, read)
    print('Posting to', label, flush=True)
    return read()


def candidate():
    release = api(f'https://api.github.com/repos/{REPO}/releases/latest')
    tag = release['tag_name']
    if release['draft'] or release['prerelease'] or not re.fullmatch(r'v[0-9]{1,6}(?:\.[0-9]{1,6}){2,3}', tag):
        raise ValueError('Expected a stable upstream release')
    name = f'MAA-{tag}-linux-x86_64.tar.gz'
    origin = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
    asset, = [a for a in release['assets'] if a['name'] == name]
    if (asset['browser_download_url'] != origin or asset['state'] != 'uploaded'
            or not re.fullmatch('sha256:[a-f0-9]{64}', asset.get('digest') or '')
            or type(asset['size']) is not int or not 0 < asset['size'] <= 512 * 1024**2):
        raise ValueError('Invalid upstream metadata')
    return tag, name, origin, asset['size'], asset['digest'][7:]


def fetch(origin, dest, size, sha):
    checksum = hashlib.sha256()
    seen = 0
    with urllib.request.build_opener(AssetRedirect()).open(origin, timeout=60) as r, dest.open('wb') as out:
        while block := r.read(256 * 1024):
            seen += len(block)
            if seen > size:
                raise ValueError('Oversized upstream package')
            checksum.update(block)
            out.write(block)
    if seen != size or checksum.hexdigest() != sha:
        raise ValueError('Upstream digest mismatch')


def upload(release_id, filename, payload):
    boundary = secrets.token_hex(24)
    data = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n').encode() + payload + f'\r\n--{boundary}--\r\n'.encode()
    api(f'{GITEE}/releases/{release_id}/attach_files', data, 'multipart/form-data; boundary=' + boundary)


def existing(release, label, parts):
    if not release:
        return set()
    if release.get('tag_name') != label or type(release.get('id')) is not int:
        raise ValueError('Unexpected Gitee release')
    rows = api(f"{GITEE}/releases/{release['id']}/attach_files?per_page=100")
    found = set()
    for row in rows:
        name = row['name']
        if name in parts:
            if name in found or int(row['size']) != parts[name]:
                raise ValueError('Conflicting attachment, refusing to overwrite')
            found.add(name)
    return found


def publish_part(release, label, parts, filename, block):
    for attempt in range(1, 4):
        print('Uploading', filename, len(block), 'attempt', attempt, flush=True)
        try:
            upload(release['id'], filename, block)
            return
        except (OSError, http.client.HTTPException) as error:
            if isinstance(error, urllib.error.HTTPError) and error.code not in (408, 500, 502, 503, 504):
                raise
            # A lost response can mean the upload succeeded. Never blindly replay a POST.
            time.sleep(attempt * 4)
            if filename in existing(release, label, parts):
                return
            if attempt == 3:
                raise


def sync():
    tag, name, origin, size, sha = candidate()
    label = tag
    parts = {f'{name}.part{i:03d}': min(PART_SIZE, size-offset)
             for i, offset in enumerate(range(0, size, PART_SIZE), 1)}
    print('Official Linux package:', tag, size, sha, flush=True)
    try:
        release = api(f'{GITEE}/releases/tags/{label}')
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        release = None
    if release and sha not in (release.get('body') or ''):
        raise ValueError('Release does not match the official digest, refusing to mix archives')
    present = existing(release, label, parts)
    if present == parts.keys():
        print('All parts present:', label)
        return
    with tempfile.TemporaryDirectory() as folder:
        package = Path(folder) / name
        retry_read('Downloading official GitHub archive', lambda: fetch(origin, package, size, sha))
        print('Verified upstream archive', flush=True)
        if release is None:
            body = (f'非官方镜像，仅供 MAA Web 自动更新。附件是 Linux x86_64 原包的连续分卷，按序合并后校验。'
                    f'\n\n原包 [{name}]({origin}) · {size} 字节\n\nSHA-256 \x60{sha}\x60'
                    f'\n\n[对应版本源码](https://github.com/{REPO}/tree/{tag}) · '
                    f'[GNU AGPL v3](https://github.com/{REPO}/blob/{tag}/LICENSE) · 保留上游版权及第三方许可。'
                    '\n\n此处的标签仅标识镜像。Gitee 自动生成的源码压缩包只包含镜像说明，不含核心源码。')
            data = dict(tag_name=label, target_commitish='master', name=f'MaaCore {tag} · Linux x86_64 分卷',
                        body=body, prerelease=False)
            release = api(GITEE + '/releases', json.dumps(data, ensure_ascii=False).encode())
            if release['tag_name'] != label or type(release['id']) is not int:
                raise ValueError('Wrong release created')
        with package.open('rb') as f:
            for filename, length in parts.items():
                block = f.read(length)
                if len(block) != length:
                    raise ValueError('Short local read')
                if filename not in present:
                    publish_part(release, label, parts, filename, block)
        if existing(release, label, parts) != parts.keys():
            raise ValueError('Incomplete Gitee release')
    print('Verified attachment list:', label)


if __name__ == '__main__':
    try:
        sync()
    except urllib.error.HTTPError as error:
        sys.exit(f'HTTP {error.code} at {urlsplit(error.url).hostname} during mirror sync')
    except (OSError, http.client.HTTPException) as error:
        reason = getattr(error, 'reason', error)
        sys.exit(f'Transfer failed: {type(reason).__name__}, errno={getattr(reason, "errno", None)}')
