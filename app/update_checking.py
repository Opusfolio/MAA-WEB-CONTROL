from __future__ import annotations

import base64
import http.client
import json
import re
import urllib.error
import urllib.parse
from collections.abc import Callable
from typing import Any

from .maa_versions import MISSING_VERSION
from .models import UpdateConfig
from .update_transport import InvalidPackage
from .update_helpers import (
    GITHUB_CORE_MANIFESTS,
    MAA_API_BASE,
    MAA_API_FALLBACK_BASE,
    MIRROR_CHYAN_CORE,
    MIRROR_CHYAN_RESOURCE,
    MIRROR_SP_ID,
    MIRROR_USER_AGENT,
    mirror_time,
    package_arch,
    package_os,
    parse_mirror_time,
    select_platform_asset,
    semver_less,
)

GITHUB_RESOURCE_VERSION = 'https://raw.githubusercontent.com/MaaAssistantArknights/MaaResource/main/resource/version.json'
CNB_RESOURCE_VERSION = 'https://cnb.cool/opusfolio-maa/MaaResource/-/git/raw/main/resource/version.json'
GITHUB_RESOURCE_CONTENT = 'https://api.github.com/repos/MaaAssistantArknights/MaaResource/contents/resource/version.json?ref=main'
CORE_REPO = 'MaaAssistantArknights/MaaAssistantArknights'
CORE_FEEDS = (('MaaApi', MAA_API_BASE), ('MaaApi2', MAA_API_FALLBACK_BASE))
VERSION_FEEDS = frozenset({
    GITHUB_RESOURCE_VERSION, CNB_RESOURCE_VERSION, GITHUB_RESOURCE_CONTENT,
    *(f'{base}/version/{channel}.json' for _, base in CORE_FEEDS for channel in GITHUB_CORE_MANIFESTS),
    *GITHUB_CORE_MANIFESTS.values(),
})


def github_package(core: dict, fetch: Callable[[str], dict]) -> tuple[str, str]:
    """Pin the upstream release, not a mirror's claimed hash or filename alone."""
    tag = _release(core['latest'])
    asset = core['asset']
    name = asset['name']
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,239}', name):
        raise InvalidPackage
    url = f'https://github.com/{CORE_REPO}/releases/download/{tag}/{name}'
    if asset.get('browser_download_url') != url:
        raise InvalidPackage
    doc = fetch(f'https://api.github.com/repos/{CORE_REPO}/releases/tags/{tag}')
    matches = [a for a in doc.get('assets', []) if isinstance(a, dict) and a.get('name') == name]
    if (doc.get('tag_name') != tag or doc.get('draft') is not False or len(matches) != 1
            or matches[0].get('browser_download_url') != url or matches[0].get('state') != 'uploaded'
            or type(asset.get('size')) is not int or asset['size'] != matches[0].get('size')
            or not re.fullmatch(r'sha256:[0-9a-f]{64}', str(matches[0].get('digest')))):
        raise InvalidPackage
    asset_id = matches[0].get('id')
    if type(asset_id) is not int or not 0 < asset_id < 10**19:
        raise InvalidPackage
    # A dedicated API download avoids the GitHub HTML site's separate network
    # policy. The API redirects to a fresh signed asset URL on each attempt.
    endpoint = f'https://api.github.com/repos/{CORE_REPO}/releases/assets/{asset_id}'
    return endpoint, matches[0]['digest'][7:]


def _release(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'v?\d{1,6}(?:\.\d{1,6}){2,3}(?:[-+][0-9A-Za-z.+_-]{1,64})?', value):
        raise ValueError('无有效核心版本号')
    return value


def _resource_stamp(data: dict) -> str:
    value = data.get('last_updated')
    if (not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{1,6}', value)
            or parse_mirror_time(value) <= 0):
        raise ValueError('资源版本时间无效')
    return value


def _resource_content(data: dict) -> str:
    # The Contents endpoint returns a file envelope, never follow its download_url.
    raw = data.get('content')
    if (data.get('path') != 'resource/version.json' or data.get('type') != 'file'
            or data.get('encoding') != 'base64' or not isinstance(raw, str) or len(raw) > 131072):
        raise ValueError('资源文件信息无效')
    body = base64.b64decode(raw.replace('\n', ''), validate=True)
    doc = json.loads(body.decode('utf-8'))
    if not isinstance(doc, dict) or len(body) != data.get('size'):
        raise ValueError('资源文件不完整')
    return _resource_stamp(doc)


class UpdateChecker:
    def __init__(self, config: UpdateConfig, fetch_json: Callable[[str], dict[str, Any]]) -> None:
        self._config = config
        self._fetch_json = fetch_json

    def _version(self, sources: list[tuple[str, str, Callable[[dict], Any]]]) -> tuple[str, Any]:
        # Preserve the primary diagnostic if every independent check failed.
        # Never retry on a different host with a signed URL or MirrorChyan CDK.
        first = None
        for source, url, parse in sources:
            try:
                data = self._fetch_json(url)
                if not isinstance(data, dict):
                    raise ValueError('版本信息无效')
                return source, parse(data)
            except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError, ValueError) as exc:
                if first is None:
                    first = exc
        if first is not None:
            raise first
        raise ValueError('没有可用的版本源')

    def check_core(self, current_version: str) -> dict[str, Any]:
        if current_version == MISSING_VERSION:
            return {"ok": False, "has_update": False, "current": current_version, "stage": "check",
                    "reason": "unavailable", "message": "未读到本机核心版本，无法比较。"}
        if self._config.update_source == "MirrorChyan":
            mirror = self._check_core_mirror(current_version)
            if mirror.get("source") == "MirrorChyan" and not mirror.get("fallback"):
                return mirror
        return self._check_core_maa_api(current_version)

    def check_resource(self, versions: dict[str, Any]) -> dict[str, Any]:
        timestamp = int(versions.get("resource_timestamp") or 0)
        mirror = self._config.update_source == 'MirrorChyan'
        # Check the same repository as the archive. A stored MirrorChyan CDK
        # must never be sent, or even consulted, in GitHub mode.
        if mirror:
            source = 'MirrorChyan'
            data = self._fetch_json(mirror_resource_url(timestamp, self._config))
            if str(data.get('code')) != '0' or not isinstance(data.get('data'), dict):
                raise ValueError('镜像未返回有效资源信息')
            body = data['data']
            latest = str(body.get('version_name') or '')
        else:
            body = {}
            sources = [('Github', GITHUB_RESOURCE_VERSION, _resource_stamp)]
            if not self._config.force_github_global_source:
                sources.append(('CNB', CNB_RESOURCE_VERSION, _resource_stamp))
            sources.append(('GithubContents', GITHUB_RESOURCE_CONTENT, _resource_content))
            source, latest = self._version(sources)
        latest_ts = parse_mirror_time(latest)
        if not latest_ts:
            raise ValueError('资源版本时间无效')
        has_update = bool(latest_ts and timestamp and timestamp < latest_ts)
        return {
            "source": source,
            "ok": bool(timestamp),
            "reason": "" if timestamp else "unavailable",
            "has_update": has_update,
            "current": versions.get("resource_time", ""),
            "current_version": versions.get("resource_version", MISSING_VERSION),
            "latest": latest,
            "url": str(body.get("url") or ""),
            "requires_cdk": mirror and has_update and not bool(self._config.mirror_chyan_cdk.strip()),
            "message": ("本机资源时间不可用，未判断更新。" if not timestamp else
                        f"CNB 备用资源时间 {latest} UTC，镜像可能延迟。" if source == 'CNB' else
                        f"发现新资源版本: {latest} UTC" if has_update else "资源没有更新版本"),
        }

    def _check_core_mirror(self, current_version: str) -> dict[str, Any]:
        data = self._fetch_json(mirror_core_url(current_version, self._config))
        body = data.get("data", {}) if isinstance(data.get("data"), dict) else {}
        latest = str(body.get("version_name") or "")
        if str(data.get("code")) != "0" or not latest:
            return {"source": "MirrorChyan", "fallback": True}
        _release(latest)
        has_update = semver_less(current_version, latest)
        url = str(body.get("url") or "")
        return {
            "source": "MirrorChyan",
            "has_update": has_update,
            "current": current_version,
            "latest": latest,
            "url": "https://mirrorchyan.com/",
            "body": str(body.get("release_note") or ""),
            "asset": {"name": f"MirrorChyanApp{latest}.zip", "browser_download_url": url} if url else {},
            "message": f"发现新核心版本: {latest}" if has_update else "核心已是最新",
            "requires_cdk": has_update and not bool(self._config.mirror_chyan_cdk.strip()),
        }

    def _check_core_maa_api(self, current_version: str) -> dict[str, Any]:
        channel = self._config.update_channel
        path = f"/version/{channel}.json"

        def parse(doc):
            return _release(doc.get('version')), doc

        def parse_manifest(doc):
            version, _ = parse(doc)
            details = doc.get('details')
            if (not isinstance(details, dict) or details.get('tag_name') != version
                    or details.get('draft') is not False or not isinstance(details.get('assets'), list)
                    or (channel == 'stable' and (details.get('prerelease') is not False or '-' in version))):
                raise ValueError('核心发布清单无效')
            return version, doc

        sources = [(name, base + path, parse) for name, base in CORE_FEEDS]
        sources.append(('GithubManifest', GITHUB_CORE_MANIFESTS[channel], parse_manifest))
        source, (latest, detail) = self._version(sources)
        has_update = bool(latest) and semver_less(current_version, latest)
        details = detail.get("details", {}) if isinstance(detail.get("details"), dict) else {}
        assets = details.get('assets', [])
        if package_os() != 'win' and isinstance(assets, list):
            # Unix installs a complete tree, never a Windows OTA or AppImage.
            assets = [x for x in assets if isinstance(x, dict) and
                      str(x.get('name', '')).lower().endswith(('.tar.gz', '.tgz', '.zip')) and
                      'ota' not in str(x.get('name', '')).lower()]
        asset = select_platform_asset(assets, current_version, latest)
        # Legacy version-only feeds allow maa-cli. A published file list explicitly
        # lacking a Linux build must not install an unrelated channel via the CLI.
        known = package_os() == 'linux' and isinstance(details.get('assets'), list)
        missing = known and not asset.get('browser_download_url')
        return {
            "source": source,
            "has_update": has_update,
            "current": current_version,
            "latest": latest,
            "url": details.get("html_url", ""),
            "body": details.get("body", ""),
            "asset": asset,
            **({"package_available": not missing} if known else {}),
            "message": (f"核心 {latest} 暂无适合本机的 Linux 安装包" if has_update and missing else
                        f"发现新核心版本: {latest}" if has_update else "核心已是最新"),
        }


def mirror_core_url(current_version: str, config: UpdateConfig) -> str:
    params = {
        "current_version": current_version,
        "cdk": config.mirror_chyan_cdk.strip(),
        "user_agent": MIRROR_USER_AGENT,
        "os": package_os(),
        "arch": package_arch(),
        "channel": config.update_channel,
        "sp_id": MIRROR_SP_ID,
    }
    return f"{MIRROR_CHYAN_CORE}?{urllib.parse.urlencode(params)}"


def mirror_resource_url(timestamp: int, config: UpdateConfig) -> str:
    params = {
        "current_version": mirror_time(timestamp),
        "cdk": config.mirror_chyan_cdk.strip(),
        "user_agent": MIRROR_USER_AGENT,
        "sp_id": MIRROR_SP_ID,
    }
    return f"{MIRROR_CHYAN_RESOURCE}?{urllib.parse.urlencode(params)}"
