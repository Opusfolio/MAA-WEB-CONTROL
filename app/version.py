"""One Web version for the API, diagnostics, backups and Python builds."""
from __future__ import annotations

import re
import subprocess
from importlib import metadata
from pathlib import Path


_ROOT = Path(__file__).resolve().parents[1]
_UNKNOWN = "0.0.0-dev0+unknown"
_NUM = r"(?:0|[1-9][0-9]{0,5})"
_TAG = rf"v({_NUM}\.{_NUM})\.({_NUM})(?:-(beta|rc)\.({_NUM}))?"
_HASH = r"[0-9a-f]{7,64}"


def release_key(tag: str) -> tuple[int, ...] | None:
    """Order only public Web tags, not MaaCore labels or free-form SemVer."""
    match = re.fullmatch(_TAG, tag) if isinstance(tag, str) else None
    if not match:
        return None
    series, patch, channel, number = match.groups()
    major, minor = map(int, series.split("."))
    return major, minor, int(patch), {"beta": 1, "rc": 2, None: 3}[channel], int(number or 0), 1


def web_build(label: str) -> tuple[str, tuple[int, ...] | None]:
    """Order a local label against release keys only, never against another checkout."""
    if not isinstance(label, str):
        return "unknown", None
    exact = release_key("v" + label)
    if exact:
        return "release", exact
    match = re.fullmatch(rf"(.+)([.-])dev[0-9]{{1,9}}\+g{_HASH}(\.dirty)?", label)
    if not match:
        return "unknown", None
    base, separator, dirty = match.groups()
    target = release_key("v" + base)
    if not target or separator != ("." if "-" in base else "-"):
        return "unknown", None
    if dirty:
        return "dirty", None
    if base == "0.0.0":
        return "unknown", None
    # A stable patch .dev precedes all its pre-releases. A beta/rc .dev
    # precedes that numbered beta/rc, but follows the preceding release.
    key = (*target[:3], 0, 0, 0) if separator == "-" else (*target[:-1], 0)
    return "development", key


def _describe_version(description: str) -> str:
    """Turn a release tag or git-describe output into a PEP 440 compatible Web label."""
    text = description.removesuffix("-dirty")
    dirty = text != description
    if re.fullmatch(_HASH, text):  # Shallow checkout with no visible release tag.
        return f"0.0.0-dev0+g{text[:12]}" + (".dirty" if dirty else "")
    match = re.fullmatch(rf"{_TAG}(?:-([0-9]{{1,9}})-g({_HASH}))?", text)
    if not match:
        return _UNKNOWN
    series, patch, channel, number, distance, revision = match.groups()
    if not revision:
        return _UNKNOWN if dirty else text[1:]
    if distance == "0" and not dirty:
        return text.rsplit("-", 2)[0][1:]
    # Between betas count towards the next beta, not the next stable patch.
    if channel:
        target = f"{series}.{patch}-{channel}.{int(number) + 1}."
    else:
        target = f"{series}.{int(patch) + 1}-"
    return f"{target}dev{distance}+g{revision[:12]}" + (".dirty" if dirty else "")


def _package_label(version: str) -> str:
    """Restore the Web spelling after setuptools normalizes the distribution version."""
    match = re.fullmatch(
        rf"({_NUM}\.{_NUM}\.{_NUM})(?:(b|rc)({_NUM}))?(?:\.(dev[0-9]{{1,9}}))?(\+(?:g{_HASH}(?:\.dirty)?|unknown))?",
        version,
    )
    if not match:
        return _UNKNOWN
    label, channel, number, dev, suffix = match.groups()
    if channel:
        label += f"-{'beta' if channel == 'b' else 'rc'}.{number}"
    if dev:
        label += ("." if channel else "-") + dev
    return label + (suffix or "")


def _web_version(root: Path) -> str:
    try:
        if (root / ".git").exists():  # Includes worktrees. Never inspect an enclosing repository.
            result = subprocess.run(
                ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "describe", "--tags",
                 "--match=v[0-9]*.[0-9]*.[0-9]*", "--always", "--long", "--dirty", "--abbrev=12"],
                cwd=root, timeout=2, check=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="ascii",
            )
            return _describe_version(result.stdout.strip())
        archive = root / ".git_archival.txt"
        if archive.is_file():
            label, commit = archive.read_text(encoding="ascii").splitlines()
            if re.fullmatch(r"[0-9a-f]{40,64}", commit):
                version = _describe_version(label)
                if version != _UNKNOWN:
                    return version
                # Some hosting services expand %H but not %(describe) in tag ZIPs.
                prefix = "MAA-WEB-CONTROL-"
                if root.name.startswith(prefix) and re.fullmatch(_TAG, "v" + root.name[len(prefix):]):
                    return root.name[len(prefix):]
                return _describe_version(commit)
        if (root / "PKG-INFO").is_file():  # Building a wheel from an sdist, without Git.
            from email.parser import BytesHeaderParser
            info = BytesHeaderParser().parsebytes((root / "PKG-INFO").read_bytes())
            if info["Name"] == "maa-web-control":
                return _package_label(info["Version"] or "")
        if not (root / "pyproject.toml").exists():
            dist = metadata.distribution("maa-web-control")
            if Path(dist.locate_file("app/version.py")).resolve() == root / "app/version.py":
                return _package_label(dist.version)
    except (OSError, ValueError, subprocess.SubprocessError, metadata.PackageNotFoundError):
        pass
    return _UNKNOWN


WEB_VERSION = _web_version(_ROOT)

if __name__ == "__main__":
    print(WEB_VERSION)
