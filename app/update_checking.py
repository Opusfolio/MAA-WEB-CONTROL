from __future__ import annotations

import re
import urllib.parse
from collections.abc import Callable
from typing import Any

from .maa_versions import MISSING_VERSION
from .models import UpdateConfig
from .update_transport import InvalidPackage
from .update_helpers import (
    MAA_API_BASE,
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
CORE_REPO = 'MaaAssistantArknights/MaaAssistantArknights'


def github_package(core: dict, fetch: Callable[[str], dict]) -> tuple[str, str]:
    """Pin the upstream release, not a mirror's claimed hash or filename alone."""
    tag = _release(core['latest'])
    asset = core['asset']
    name = asset['name']
    url = f'https://github.com/{CORE_REPO}/releases/download/{tag}/{name}'
    if asset.get('github_download_url', asset['browser_download_url']) != url:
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
    endpoint = asset['browser_download_url']
    if endpoint == url:
        endpoint = f'https://api.github.com/repos/{CORE_REPO}/releases/assets/{asset_id}'
    return endpoint, matches[0]['digest'][7:]


def _release(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'v?\d{1,6}(?:\.\d{1,6}){2,3}(?:[-+][0-9A-Za-z.+_-]{1,64})?', value):
        raise ValueError('无有效核心版本号')
    return value


class UpdateChecker:
    def __init__(self, config: UpdateConfig, fetch_json: Callable[[str], dict[str, Any]]) -> None:
        self._config = config
        self._fetch_json = fetch_json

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
            data = self._fetch_json(mirror_resource_url(timestamp, self._config))
            if str(data.get('code')) != '0' or not isinstance(data.get('data'), dict):
                raise ValueError('镜像未返回有效资源信息')
            body = data['data']
            latest = str(body.get('version_name') or '')
        else:
            body = {}
            latest = str(self._fetch_json(GITHUB_RESOURCE_VERSION).get('last_updated') or '')
        latest_ts = parse_mirror_time(latest)
        if not latest_ts:
            raise ValueError('资源版本时间无效')
        has_update = bool(latest_ts and timestamp and timestamp < latest_ts)
        return {
            "source": "MirrorChyan" if mirror else "Github",
            "ok": bool(timestamp),
            "reason": "" if timestamp else "unavailable",
            "has_update": has_update,
            "current": versions.get("resource_time", ""),
            "current_version": versions.get("resource_version", MISSING_VERSION),
            "latest": latest,
            "url": str(body.get("url") or ""),
            "requires_cdk": mirror and has_update and not bool(self._config.mirror_chyan_cdk.strip()),
            "message": ("本机资源时间不可用，未判断更新。" if not timestamp else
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
        detail = self._fetch_json(f"{MAA_API_BASE}/version/{self._config.update_channel}.json")
        latest = _release(detail.get('version'))
        has_update = bool(latest) and semver_less(current_version, latest)
        details = detail.get("details", {}) if isinstance(detail.get("details"), dict) else {}
        assets = details.get('assets', [])
        if package_os() != 'win' and isinstance(assets, list):
            # Unix installs a complete tree, never a Windows OTA or AppImage.
            assets = [x for x in assets if isinstance(x, dict) and
                      str(x.get('name', '')).lower().endswith(('.tar.gz', '.tgz', '.zip')) and
                      'ota' not in str(x.get('name', '')).lower()]
        asset = select_platform_asset(assets, current_version, latest)
        if asset and not self._config.force_github_global_source:
            asset = _prefer_mirror_asset(asset)
        return {
            "source": "MaaApi",
            "has_update": has_update,
            "current": current_version,
            "latest": latest,
            "url": details.get("html_url", ""),
            "body": details.get("body", ""),
            "asset": asset,
            "message": f"发现新核心版本: {latest}" if has_update else "核心已是最新",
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


def _prefer_mirror_asset(asset: dict[str, Any]) -> dict[str, Any]:
    mirrors = asset.get("mirrors")
    if isinstance(mirrors, list):
        first = next((str(url) for url in mirrors if url), "")
        if first:
            return {**asset, "browser_download_url": first, "github_download_url": asset.get("browser_download_url", "")}
    return asset
