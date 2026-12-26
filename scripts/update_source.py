#!/usr/bin/env python3
"""Generate/update the AltStore / SideStore source.json.

Two kinds of apps live in this source:

1. Yingxia (映匣) -- always apps[0]. Data from the official
   https://yingxia.getmegaportal.com/releases.json (newest first);
   the IPA URL is built from the version:
   https://download.getmegaportal.com/yingxia/{version}/Yingxia-{version}-ios.ipa

2. Curated open-source IPA apps discovered on GitHub. Every run:
   - checks each already-added GitHub app for a newer release and
     inserts it at versions[0] when found;
   - discovers up to MAX_NEW_PER_DAY new high-star open-source iOS
     projects that ship a ready .ipa in GitHub Releases, verifies each
     candidate (release asset reachable, IPA Info.plist parses, real
     bundleIdentifier / version / minimum iOS version read from the IPA
     itself, no duplicate bundleIdentifier), categorises it, and only
     then adds it. Candidates that fail verification are recorded in
     data/registry.json and skipped -- the daily quota is never filled
     with unverified apps.

AltStore rules honoured here:
  - versions[0] is always the newest version (array order decides
    updates, never the date field)
  - flat compat fields on each app object (version / versionDate /
    downloadURL / size) are kept in sync for AltStore Classic clients

Standard library only. Set GITHUB_TOKEN in the environment (the
workflow does) to raise GitHub API rate limits; without it discovery
may be rate-limited and is skipped gracefully. Exit code 0 whether or
not source.json changed; the workflow commits only real changes.
"""

import json
import os
import plistlib
import re
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SOURCE_PATH = os.path.join(ROOT, "source.json")
REGISTRY_PATH = os.path.join(ROOT, "data", "registry.json")
ICONS_DIR = os.path.join(ROOT, "icons")
ICON_BASE_URL = (
    "https://raw.githubusercontent.com/LUAN-ops/curated-ipa-source/main/icons"
)

SOURCE_NAME = "精选 IPA 源"
SOURCE_SUBTITLE = "每天精选各分类一个高星开源应用 IPA"
SOURCE_DESCRIPTION = (
    "每天精选各分类一个高星开源应用 IPA，自动校验后分类收录。"
    "覆盖侧载工具、音乐、视频娱乐、阅读、社交、摄影、开发工具、游戏等分类；"
    "只收录 GitHub 上星星较多、近期仍在维护、且提供现成 IPA 的开源项目。"
    "每个应用加入前都会核实下载地址与 IPA 内的真实包名、版本号和最低 iOS 版本，"
    "校验不通过的不收录、不凑数。已收录应用每天自动检查新版，刷新源即可看到更新。"
    "本源不托管、不转存安装包，下载直连各项目官方发布地址；"
    "签名由你自己的侧载工具处理，侧载前请自行确认来源可信。"
)
SOURCE_IDENTIFIER = "com.luan-ops.yingxia.source"

# --- Yingxia ---------------------------------------------------------------
RELEASES_URL = "https://yingxia.getmegaportal.com/releases.json"
IPA_URL_TEMPLATE = (
    "https://download.getmegaportal.com/yingxia/{version}/Yingxia-{version}-ios.ipa"
)
YINGXIA_BUNDLE_ID = "com.jo32.yingxia.ios"
YINGXIA_MIN_OS = "17.0"
SEED_VERSIONS = 10

# --- GitHub discovery --------------------------------------------------------
MAX_NEW_PER_CATEGORY = 1  # one new app per category per day
MAX_CANDIDATES_PER_CATEGORY = 15
MIN_STARS = 200
MAX_IPA_BYTES = 600 * 1024 * 1024
MAX_PUSH_AGE_DAYS = 730
VERSIONS_KEPT = 5

# Well-known sideloading projects checked first (still fully verified;
# they count toward the daily quota like any other candidate).
# Known miscategorisations from search queries: repo -> (category, label)
CATEGORY_OVERRIDES = {
    "ish-app/ish": ("developer", "开发工具"),
}

SEED_REPOS = [
    "LiveContainer/LiveContainer",
    "SideStore/SideStore",
    "claration/feather",
]

# (category, chinese label, [search queries]). Every day at most ONE new
# app is added per category, so no single type can fill the source.
CATEGORY_QUERIES = [
    ("utilities", "侧载工具", ["ios sideload stars:>200", "topic:altstore stars:>100", "ios ipa signer stars:>200"]),
    ("music", "音乐", ["ios music player stars:>300", "ios podcast player stars:>200", "topic:ios music stars:>300"]),
    ("entertainment", "视频娱乐", ["ios video player stars:>300", "ios anime stars:>200", "topic:ios video stars:>300"]),
    ("lifestyle", "阅读", ["ios reader epub stars:>200", "ios manga reader stars:>200", "ios book reader stars:>200"]),
    ("social", "社交", ["ios chat client stars:>300", "topic:ios social stars:>300"]),
    ("photo-video", "摄影", ["ios camera photo stars:>300", "ios photo editor stars:>300"]),
    ("developer", "开发工具", ["ios developer tool stars:>300", "ios terminal ssh stars:>200"]),
    ("games", "游戏", ["ios emulator stars:>300", "topic:ios game stars:>300"]),
]

CATEGORY_KEYWORDS = [
    ("utilities", "侧载工具", ("sideload", "altstore", "sidestore", "livecontainer", "feather", "signing", "ipa signer")),
    ("music", "音乐", ("music", "audio", "podcast", "spotify", "player")),
    ("entertainment", "视频娱乐", ("video", "movie", "tv", "anime", "stream")),
    ("lifestyle", "阅读", ("reader", "epub", "book", "manga", "novel")),
    ("social", "社交", ("chat", "social", "messenger", "telegram", "discord")),
    ("photo-video", "摄影", ("camera", "photo", "image", "gallery")),
    ("developer", "开发工具", ("developer", "terminal", "ssh", "code", "git")),
    ("games", "游戏", ("game", "emulator", "retro")),
]

USER_AGENT = "yingxia-altstore-source/2.0 (+https://github.com/LUAN-ops/curated-ipa-source)"
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")


def http_request(url, method="GET", headers=None, timeout=30):
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, method=method, headers=hdrs)
    return urllib.request.urlopen(req, timeout=timeout)


def http_get_json(url):
    with http_request(url) as resp:
        return json.loads(resp.read().decode("utf-8"))


def github_api(path):
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    with http_request(f"https://api.github.com{path}", headers=headers) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_head_size(url):
    """Return Content-Length of url via HEAD, or None if unavailable."""
    try:
        with http_request(url, method="HEAD") as resp:
            if resp.status != 200:
                return None
            length = resp.headers.get("Content-Length")
            return int(length) if length else None
    except Exception as exc:  # noqa: BLE001 - size is optional, never fatal
        print(f"warning: HEAD {url} failed: {exc}", file=sys.stderr)
        return None


# --- IPA inspection via HTTP range requests ---------------------------------
def _range_get(url, start, end):
    """Fetch bytes [start, end] inclusive; return bytes or None."""
    try:
        with http_request(url, headers={"Range": f"bytes={start}-{end}"}) as resp:
            if resp.status not in (200, 206):
                return None
            data = resp.read()
            if resp.status == 200:  # server ignored Range
                return data[start : end + 1]
            return data
    except Exception:  # noqa: BLE001
        return None


def _zip_entries(url, total_size):
    """Parse the zip central directory of a remote IPA.

    Returns {name: (local_header_offset, compressed_size, method)} or None.
    """
    tail_len = min(total_size, 65536 + 22)
    tail = _range_get(url, total_size - tail_len, total_size - 1)
    if not tail:
        return None
    eocd = tail.rfind(b"PK\x05\x06")
    if eocd < 0:
        return None
    cd_size, cd_offset = struct.unpack_from("<II", tail, eocd + 12)
    if cd_size == 0xFFFFFFFF or cd_offset == 0xFFFFFFFF:
        return None  # zip64: not expected for IPAs we accept
    cd = _range_get(url, cd_offset, cd_offset + cd_size - 1)
    if not cd:
        return None
    entries = {}
    pos = 0
    while pos + 46 <= len(cd) and cd[pos : pos + 4] == b"PK\x01\x02":
        method = struct.unpack_from("<H", cd, pos + 10)[0]
        comp_size = struct.unpack_from("<I", cd, pos + 20)[0]
        name_len, extra_len, comment_len = struct.unpack_from("<HHH", cd, pos + 28)
        local_offset = struct.unpack_from("<I", cd, pos + 42)[0]
        name = cd[pos + 46 : pos + 46 + name_len].decode("utf-8", "replace")
        entries[name] = (local_offset, comp_size, method)
        pos += 46 + name_len + extra_len + comment_len
    return entries or None


def _zip_read(url, entry):
    local_offset, comp_size, method = entry
    header = _range_get(url, local_offset, local_offset + 29)
    if not header or header[:4] != b"PK\x03\x04":
        return None
    name_len, extra_len = struct.unpack_from("<HH", header, 26)
    data_start = local_offset + 30 + name_len + extra_len
    raw = _range_get(url, data_start, data_start + comp_size - 1)
    if raw is None or len(raw) < comp_size:
        return None
    if method == 0:
        return raw
    if method == 8:
        try:
            return zlib.decompress(raw, -15)
        except zlib.error:
            return None
    return None


def inspect_ipa(url, size):
    """Read Info.plist (and icon when present) from a remote IPA.

    Returns dict with bundle_id, version, build, min_os, display_name,
    icon_png (bytes or None); or None when the IPA cannot be verified.
    """
    if not size or size > MAX_IPA_BYTES:
        return None
    entries = _zip_entries(url, size)
    if not entries:
        return None
    plist_name = None
    for name in entries:
        if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", name):
            plist_name = name
            break
    if not plist_name:
        return None
    raw = _zip_read(url, entries[plist_name])
    if not raw:
        return None
    try:
        info = plistlib.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    bundle_id = info.get("CFBundleIdentifier")
    version = info.get("CFBundleShortVersionString")
    if not bundle_id or not version:
        return None
    icon_png = None
    app_dir = plist_name.rsplit("/", 1)[0]
    icon_candidates = [
        n
        for n in entries
        if n.startswith(app_dir + "/")
        and "/" not in n[len(app_dir) + 1 :]
        and n.lower().endswith(".png")
        and "icon" in n.lower()
    ]
    if icon_candidates:
        best = max(icon_candidates, key=lambda n: entries[n][1])
        if entries[best][1] < 2 * 1024 * 1024:
            icon_png = _zip_read(url, entries[best])
    return {
        "bundle_id": str(bundle_id),
        "version": str(version),
        "build": str(info.get("CFBundleVersion") or version),
        "min_os": str(info.get("MinimumOSVersion") or "15.0"),
        "display_name": info.get("CFBundleDisplayName") or info.get("CFBundleName"),
        "icon_png": icon_png,
    }


# --- shared helpers -----------------------------------------------------------
def iso_date(date_str):
    if "T" in date_str:
        return date_str
    return f"{date_str}T00:00:00Z"


def sync_flat_fields(app):
    """Keep AltStore Classic flat fields in sync with versions[0]."""
    if not app.get("versions"):
        return
    latest = app["versions"][0]
    app["version"] = latest["version"]
    app["buildVersion"] = latest["buildVersion"]
    app["versionDate"] = latest["date"]
    app["downloadURL"] = latest["downloadURL"]
    app["minOSVersion"] = latest.get("minOSVersion", "15.0")
    if latest.get("size"):
        app["size"] = latest["size"]
    elif "size" in app:
        del app["size"]


def insert_version(app, entry):
    versions = app.setdefault("versions", [])
    versions[:] = [
        v
        for v in versions
        if not (
            v.get("version") == entry["version"]
            and str(v.get("buildVersion")) == entry["buildVersion"]
        )
    ]
    versions.insert(0, entry)
    keep = SEED_VERSIONS if app.get("bundleIdentifier") == YINGXIA_BUNDLE_ID else VERSIONS_KEPT
    del versions[keep:]
    sync_flat_fields(app)


def load_json(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


# --- Yingxia ------------------------------------------------------------------
def yingxia_version_entry(release, with_size=True):
    version = str(release["version"])
    download_url = IPA_URL_TEMPLATE.format(version=version)
    entry = {
        "version": version,
        "buildVersion": str(release["build"]),
        "date": iso_date(str(release["date"])),
        "downloadURL": download_url,
        "minOSVersion": YINGXIA_MIN_OS,
    }
    titles = []
    for feature in release.get("features") or []:
        title = (feature.get("title") or {}).get("zh-Hans")
        if title:
            titles.append(title)
    if titles:
        entry["localizedDescription"] = "；".join(titles)
    if with_size:
        size = http_head_size(download_url)
        if size:
            entry["size"] = size
    return entry


def new_yingxia_app():
    return {
        "name": "映匣",
        "bundleIdentifier": YINGXIA_BUNDLE_ID,
        "developerName": "Yingxia",
        "subtitle": "视频娱乐 · 官方直链自动更新",
        "localizedDescription": (
            "视频娱乐应用 iOS 版，排在视频分类第一位。"
            "版本信息来自官方发布元数据，IPA 由官方服务器直连下载，"
            "本源不托管、不转存任何安装包。"
        ),
        "category": "entertainment",
        "versions": [],
    }


def update_yingxia(source):
    releases = http_get_json(RELEASES_URL)["releases"]
    if not releases:
        print("warning: releases.json has no releases", file=sys.stderr)
        return
    latest = releases[0]
    latest_version, latest_build = str(latest["version"]), str(latest["build"])
    print(f"yingxia latest upstream: {latest_version} (build {latest_build})")
    app = next(
        (a for a in source["apps"] if a.get("bundleIdentifier") == YINGXIA_BUNDLE_ID),
        None,
    )
    if app is None:
        app = new_yingxia_app()
        source["apps"].insert(0, app)
    app.setdefault("category", "entertainment")
    app["subtitle"] = "视频娱乐 · 官方直链自动更新"
    versions = app.setdefault("versions", [])
    if not versions:
        for release in releases[:SEED_VERSIONS]:
            versions.append(yingxia_version_entry(release))
        print(f"yingxia seeded {len(versions)} versions")
    elif versions[0]["version"] == latest_version and str(
        versions[0].get("buildVersion")
    ) == latest_build:
        print(f"yingxia already up to date: {latest_version} (build {latest_build})")
    else:
        insert_version(app, yingxia_version_entry(latest))
        print(f"yingxia inserted {latest_version} (build {latest_build})")
        return
    sync_flat_fields(app)


# --- GitHub apps ----------------------------------------------------------------
def latest_ipa_asset(repo_full_name):
    """Return (release, asset) for the newest release shipping an .ipa."""
    try:
        release = github_api(f"/repos/{repo_full_name}/releases/latest")
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            raise
        return None, None
    assets = [
        a
        for a in release.get("assets", [])
        if a.get("name", "").lower().endswith(".ipa")
        and a.get("browser_download_url")
    ]
    if not assets:
        return release, None
    # Prefer the plain app IPA over bundled variants (e.g. App+Store.ipa).
    assets.sort(key=lambda a: ("+" in a["name"], len(a["name"])))
    return release, assets[0]


def categorise(repo):
    text = " ".join(
        [
            repo.get("name", ""),
            repo.get("description") or "",
            " ".join(repo.get("topics") or []),
        ]
    ).lower()
    for category, label, keywords in CATEGORY_KEYWORDS:
        if any(k in text for k in keywords):
            return category, label
    return "utilities", "实用工具"


def build_github_app(repo, release, asset, info, category=None, label=None):
    if category is None:
        category, label = categorise(repo)
    owner = repo["owner"]["login"]
    name = info.get("display_name") or repo["name"]
    description = (repo.get("description") or "").strip()
    stars = repo.get("stargazers_count", 0)
    app = {
        "name": name,
        "bundleIdentifier": info["bundle_id"],
        "developerName": owner,
        "subtitle": f"{label} · GitHub 开源 ★{stars}",
        "localizedDescription": (
            f"{description}\n\n开源项目：https://github.com/{repo['full_name']}"
            f"（★{stars}）。IPA 来自该项目 GitHub Releases 官方资产，"
            "本源只收录链接、不转存安装包。侧载前请自行确认来源可信。"
        ).strip(),
        "iconURL": f"https://github.com/{owner}.png?size=256",
        "category": category,
        "versions": [],
    }
    entry = {
        "version": info["version"],
        "buildVersion": info["build"],
        "date": iso_date(release.get("published_at") or release.get("created_at")),
        "downloadURL": asset["browser_download_url"],
        "size": asset.get("size"),
        "minOSVersion": info["min_os"],
    }
    if not entry["size"]:
        del entry["size"]
    insert_version(app, entry)
    return app


def save_icon(bundle_id, icon_png):
    if not icon_png:
        return None
    os.makedirs(ICONS_DIR, exist_ok=True)
    path = os.path.join(ICONS_DIR, f"{bundle_id}.png")
    with open(path, "wb") as fh:
        fh.write(icon_png)
    return f"{ICON_BASE_URL}/{bundle_id}.png"


def update_github_apps(source, registry):
    """Check already-added GitHub apps for newer releases."""
    by_bundle = {a.get("bundleIdentifier"): a for a in source["apps"]}
    for bundle_id, record in list(registry.get("apps", {}).items()):
        app = by_bundle.get(bundle_id)
        if app is None:
            continue
        repo_name = record["repo"]
        if repo_name.lower() in CATEGORY_OVERRIDES:
            cat, label = CATEGORY_OVERRIDES[repo_name.lower()]
            app["category"] = cat
            app["subtitle"] = app.get("subtitle", "").split(" · ")[-1]
            app["subtitle"] = f"{label} · {app['subtitle']}" if "GitHub" in app["subtitle"] else f"{label} · GitHub 开源"
        try:
            release, asset = latest_ipa_asset(repo_name)
        except urllib.error.HTTPError as exc:
            print(f"warning: update check {repo_name} HTTP {exc.code}", file=sys.stderr)
            continue
        if not asset:
            continue
        current_url = app["versions"][0]["downloadURL"] if app.get("versions") else None
        if asset["browser_download_url"] == current_url:
            continue
        info = inspect_ipa(asset["browser_download_url"], asset.get("size"))
        if not info or info["bundle_id"] != bundle_id:
            print(f"warning: {repo_name} new IPA failed verification, skipped")
            continue
        entry = {
            "version": info["version"],
            "buildVersion": info["build"],
            "date": iso_date(release.get("published_at") or release.get("created_at")),
            "downloadURL": asset["browser_download_url"],
            "minOSVersion": info["min_os"],
        }
        if asset.get("size"):
            entry["size"] = asset["size"]
        insert_version(app, entry)
        icon_url = save_icon(bundle_id, info.get("icon_png"))
        if icon_url:
            app["iconURL"] = icon_url
        print(f"updated {app['name']} ({repo_name}) to {info['version']}")


def seen_repos(registry):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")
    seen = set(registry.get("seen_repos", [])) | {
        name
        for name, rec in registry.get("rejected", {}).items()
        if rec.get("date", "") >= cutoff
    }
    seen |= {r["repo"] for r in registry.get("apps", {}).values()}
    return seen


def category_candidates(registry, category, queries):
    """Yield candidate repos for one category: seeds (utilities) + searches."""
    seen = seen_repos(registry)
    if category == "utilities":
        for full_name in SEED_REPOS:
            if full_name in seen:
                continue
            try:
                yield github_api(f"/repos/{full_name}")
            except urllib.error.HTTPError as exc:
                print(f"warning: seed {full_name} HTTP {exc.code}", file=sys.stderr)
    yielded = set()
    for query in queries:
        q = urllib.parse.quote(query)
        try:
            result = github_api(
                f"/search/repositories?q={q}&sort=stars&order=desc&per_page=30"
            )
        except urllib.error.HTTPError as exc:
            print(f"warning: search '{query}' HTTP {exc.code}", file=sys.stderr)
            continue
        for repo in result.get("items", []):
            full_name = repo.get("full_name")
            if not full_name or full_name in seen or full_name in yielded:
                continue
            yielded.add(full_name)
            yield repo


def repo_passes_basic_checks(repo):
    if repo.get("archived") or repo.get("fork"):
        return "archived or fork"
    if repo.get("stargazers_count", 0) < MIN_STARS:
        return "below star threshold"
    pushed = repo.get("pushed_at") or ""
    try:
        pushed_dt = datetime.strptime(pushed, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return "unknown push date"
    if datetime.now(timezone.utc) - pushed_dt > timedelta(days=MAX_PUSH_AGE_DAYS):
        return "not pushed recently"
    return None


def discover_new_apps(source, registry):
    """Add at most one verified new app per category."""
    known_bundles = {a.get("bundleIdentifier") for a in source["apps"]}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    total_added = 0
    for category, label, queries in CATEGORY_QUERIES:
        added = 0
        checked = 0
        for repo in category_candidates(registry, category, queries):
            if added >= MAX_NEW_PER_CATEGORY or checked >= MAX_CANDIDATES_PER_CATEGORY:
                break
            full_name = repo["full_name"]
            if full_name in {r["repo"] for r in registry.get("apps", {}).values()}:
                continue
            if full_name in registry.get("rejected", {}):
                continue
            checked += 1
            reason = repo_passes_basic_checks(repo)
            release = asset = info = None
            if reason is None:
                try:
                    release, asset = latest_ipa_asset(full_name)
                except urllib.error.HTTPError as exc:
                    print(
                        f"warning: discovery rate-limited at {full_name} "
                        f"(HTTP {exc.code}), stopping discovery",
                        file=sys.stderr,
                    )
                    return total_added
                if not asset:
                    reason = "no .ipa asset in latest release"
                elif not asset.get("size") or asset["size"] > MAX_IPA_BYTES:
                    reason = "ipa size missing or too large"
                else:
                    info = inspect_ipa(asset["browser_download_url"], asset["size"])
                    if not info:
                        reason = "ipa Info.plist verification failed"
                    elif info["bundle_id"] in known_bundles:
                        reason = "duplicate bundleIdentifier"
            if reason is not None:
                registry.setdefault("rejected", {})[full_name] = {
                    "reason": reason,
                    "date": today,
                }
                print(f"skip [{label}] {full_name}: {reason}")
                continue
            app = build_github_app(repo, release, asset, info, category, label)
            icon_url = save_icon(info["bundle_id"], info.get("icon_png"))
            if icon_url:
                app["iconURL"] = icon_url
            source["apps"].append(app)
            known_bundles.add(info["bundle_id"])
            registry.setdefault("apps", {})[info["bundle_id"]] = {
                "repo": full_name,
                "category": category,
                "added": today,
            }
            added += 1
            total_added += 1
            print(
                f"added [{label}] {app['name']} ({full_name}, "
                f"★{repo.get('stargazers_count', 0)}) {info['version']}"
            )
        print(f"category {label}: checked {checked}, added {added}")
    print(f"discovery total added: {total_added}")
    return total_added


def main():
    source = load_json(
        SOURCE_PATH,
        {"name": SOURCE_NAME, "identifier": SOURCE_IDENTIFIER, "apps": []},
    )
    source["name"] = SOURCE_NAME
    source["identifier"] = SOURCE_IDENTIFIER
    source["subtitle"] = SOURCE_SUBTITLE
    source["description"] = SOURCE_DESCRIPTION
    source.setdefault("apps", [])
    registry = load_json(REGISTRY_PATH, {"apps": {}, "rejected": {}, "seen_repos": []})

    update_yingxia(source)
    # Yingxia stays first; the rest sorted by category then name.
    head = [a for a in source["apps"] if a.get("bundleIdentifier") == YINGXIA_BUNDLE_ID]
    tail = [a for a in source["apps"] if a.get("bundleIdentifier") != YINGXIA_BUNDLE_ID]
    source["apps"] = head + tail

    try:
        update_github_apps(source, registry)
        discover_new_apps(source, registry)
    except urllib.error.HTTPError as exc:
        print(f"warning: GitHub API HTTP {exc.code}, discovery skipped", file=sys.stderr)

    tail = [a for a in source["apps"] if a.get("bundleIdentifier") != YINGXIA_BUNDLE_ID]
    tail.sort(key=lambda a: (a.get("category", ""), a.get("name", "").lower()))
    source["apps"] = head + tail
    for app in source["apps"]:
        if app.get("iconURL"):
            app["iconURL"] = app["iconURL"].replace(
                "LUAN-ops/yingxia-altstore-source", "LUAN-ops/curated-ipa-source"
            )
        sync_flat_fields(app)

    save_json(SOURCE_PATH, source)
    save_json(REGISTRY_PATH, registry)
    print(f"wrote {SOURCE_PATH} ({len(source['apps'])} apps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
