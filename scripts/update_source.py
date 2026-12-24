#!/usr/bin/env python3
"""Generate/update the AltStore / SideStore source.json for Yingxia (映匣).

Data source: https://yingxia.getmegaportal.com/releases.json
  - top-level "releases" array, newest first
  - each entry: version, build, date, links (links.ios is an anchor, not a
    direct link, so the IPA URL is built from the version)

IPA URL pattern:
  https://download.getmegaportal.com/yingxia/{version}/Yingxia-{version}-ios.ipa

AltStore rules honoured here:
  - apps[0].versions[0] is always the newest version (order decides updates,
    never the date field)
  - flat compat fields on the app object (version / versionDate /
    downloadURL / size) are kept in sync for AltStore Classic clients

Standard library only. Exit code 0 whether or not source.json changed;
the workflow commits only when the file actually differs.
"""

import json
import os
import sys
import urllib.request

RELEASES_URL = "https://yingxia.getmegaportal.com/releases.json"
IPA_URL_TEMPLATE = (
    "https://download.getmegaportal.com/yingxia/{version}/Yingxia-{version}-ios.ipa"
)
SOURCE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "source.json")

SOURCE_NAME = "映匣 · 自动源"
SOURCE_IDENTIFIER = "com.luan-ops.yingxia.source"
APP_NAME = "映匣"
# Verified from the IPA's Info.plist (Payload/TVBox-iOS.app/Info.plist) on
# 2026-12-25: CFBundleIdentifier / MinimumOSVersion of Yingxia 1.8.65 (104).
BUNDLE_IDENTIFIER = "com.jo32.yingxia.ios"
DEVELOPER_NAME = "Yingxia"
MIN_OS_VERSION = "17.0"

# How many historical versions to seed when source.json does not exist yet.
SEED_VERSIONS = 10

USER_AGENT = "yingxia-altstore-source/1.0 (+https://github.com/LUAN-ops/yingxia-altstore-source)"


def http_get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_head_size(url):
    """Return Content-Length of url via HEAD, or None if unavailable."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if resp.status != 200:
                return None
            length = resp.headers.get("Content-Length")
            return int(length) if length else None
    except Exception as exc:  # noqa: BLE001 - size is optional, never fatal
        print(f"warning: HEAD {url} failed: {exc}", file=sys.stderr)
        return None


def iso_date(date_str):
    """releases.json dates are YYYY-MM-DD; AltStore expects ISO 8601."""
    if "T" in date_str:
        return date_str
    return f"{date_str}T00:00:00Z"


def version_description(release):
    titles = []
    for feature in release.get("features") or []:
        title = (feature.get("title") or {}).get("zh-Hans")
        if title:
            titles.append(title)
    return "；".join(titles) if titles else None


def build_version_entry(release, with_size=True):
    version = str(release["version"])
    download_url = IPA_URL_TEMPLATE.format(version=version)
    entry = {
        "version": version,
        "buildVersion": str(release["build"]),
        "date": iso_date(str(release["date"])),
        "downloadURL": download_url,
        "minOSVersion": MIN_OS_VERSION,
    }
    description = version_description(release)
    if description:
        entry["localizedDescription"] = description
    if with_size:
        size = http_head_size(download_url)
        if size:
            entry["size"] = size
    return entry


def new_source():
    return {
        "name": SOURCE_NAME,
        "identifier": SOURCE_IDENTIFIER,
        "apps": [
            {
                "name": APP_NAME,
                "bundleIdentifier": BUNDLE_IDENTIFIER,
                "developerName": DEVELOPER_NAME,
                "subtitle": "映匣 iOS 版 · 官方直链自动更新",
                "localizedDescription": (
                    "映匣（Yingxia）iOS 版 AltStore / SideStore 软件源。"
                    "版本信息来自官方 releases.json，IPA 由官方服务器直连下载，"
                    "本源不托管、不转存任何安装包。"
                ),
                "versions": [],
            }
        ],
    }


def sync_flat_fields(app):
    """Keep AltStore Classic flat fields in sync with versions[0]."""
    if not app.get("versions"):
        return
    latest = app["versions"][0]
    app["version"] = latest["version"]
    app["buildVersion"] = latest["buildVersion"]
    app["versionDate"] = latest["date"]
    app["downloadURL"] = latest["downloadURL"]
    app["minOSVersion"] = latest.get("minOSVersion", MIN_OS_VERSION)
    if latest.get("size"):
        app["size"] = latest["size"]
    elif "size" in app:
        del app["size"]


def main():
    releases = http_get_json(RELEASES_URL)["releases"]
    if not releases:
        print("error: releases.json has no releases", file=sys.stderr)
        return 1
    latest_release = releases[0]
    latest_version = str(latest_release["version"])
    latest_build = str(latest_release["build"])
    print(f"latest upstream: {latest_version} (build {latest_build})")

    source_path = os.path.normpath(SOURCE_PATH)
    if os.path.exists(source_path):
        with open(source_path, encoding="utf-8") as fh:
            source = json.load(fh)
    else:
        source = new_source()

    app = source["apps"][0]
    versions = app.setdefault("versions", [])

    if not versions:
        # First run: seed recent history (newest first, as upstream orders it).
        for release in releases[:SEED_VERSIONS]:
            versions.append(build_version_entry(release))
        print(f"seeded {len(versions)} versions, newest {versions[0]['version']}")
    elif versions[0]["version"] == latest_version and str(
        versions[0].get("buildVersion")
    ) == latest_build:
        print(f"already up to date: {latest_version} (build {latest_build})")
        return 0
    else:
        entry = build_version_entry(latest_release)
        # Drop any existing entry for the same version+build (no duplicates),
        # then insert the new one at the front: index 0 must be newest.
        versions[:] = [
            v
            for v in versions
            if not (
                v.get("version") == entry["version"]
                and str(v.get("buildVersion")) == entry["buildVersion"]
            )
        ]
        versions.insert(0, entry)
        print(f"inserted new version {entry['version']} (build {entry['buildVersion']})")

    sync_flat_fields(app)
    with open(source_path, "w", encoding="utf-8") as fh:
        json.dump(source, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(f"wrote {source_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
