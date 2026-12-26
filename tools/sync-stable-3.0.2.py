#!/usr/bin/env python3
"""One-shot stable 3.0.2 synchronization, after all game pins are verified."""
import argparse
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen

REPO = "benno11/Dorfplatformer-Timetravel"
BASE = f"https://github.com/{REPO}/releases"
SOURCE = "draft-main-615"
BUILD = 1798287404
VERSION = "3.0.2"
COMMIT = "d4deb3f614c4fe414fc476806852f1cc903dde0d"
TARGETS = {
    "full": ("windows-x64", "windows-x86", "linux-x64", "android-universal", "ios-arm64"),
    "lite": ("windows-x64", "windows-x86", "linux-x64", "android-universal"),
}


def read_url(url):
    request = Request(url, headers={"User-Agent": "Dorfplatformer-stable-sync", "Cache-Control": "no-cache"})
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def expected_urls(target, edition):
    platform, arch = target.split("-")
    suffix = "-lite" if edition == "lite" else ""
    if platform == "windows":
        files = {arch: f"platformer-{arch}-windows{suffix}-installer.exe"}
    elif platform == "linux":
        files = {arch: f"platformer-x64-linux{suffix}.zip"}
    elif platform == "android":
        prefix = "platformer-android-lite-" if edition == "lite" else ""
        files = {a: f"{prefix}app-{abi}-release.apk" for a, abi in
                 (("arm64", "arm64-v8a"), ("arm", "armeabi-v7a"), ("x64", "x86_64"), ("x86", "x86"))}
    elif platform == "ios" and edition == "full":
        files = {"arm64": "platformer-ios-device.ipa"}
    else:
        raise ValueError(f"Unknown target: {target}/{edition}")
    return {platform: {arch: f"{BASE}/download/{SOURCE}/{file}" for arch, file in files.items()}}


def pin_url(target, edition):
    return f"{BASE}/download/stable-{target}-{edition}/update-manifest.json"


def validate_pin(document, target, edition):
    build = int(document["version_id"])
    if build > BUILD:
        raise RuntimeError(f"A newer stable build is already pinned for {target}/{edition}")
    return (
        build == BUILD and document.get("version") == VERSION
        and document.get("commit") == COMMIT
        and document.get("source_release") == SOURCE
        and document.get("channel") == "stable"
        and document.get("target") == target
        and document.get("edition") == edition
        and document.get("installer_urls") == expected_urls(target, edition)
        and bool(document.get("sandbox_version"))
    )


def collect(read=read_url):
    result = {}
    for edition, targets in TARGETS.items():
        for target in targets:
            doc = read(pin_url(target, edition))
            if not validate_pin(doc, target, edition):
                return None
            result[f"{target}-{edition}"] = doc
    return result


def build_document(current, pins):
    if int(current.get("version_id", 0)) > BUILD:
        raise RuntimeError("The API already names a newer stable build")
    mapped = {}
    installers = {}
    sandboxes = set()
    for edition, targets in TARGETS.items():
        for target in targets:
            doc = pins[f"{target}-{edition}"]
            if not validate_pin(doc, target, edition):
                raise ValueError(f"Unverified pin: {target}/{edition}")
            platform, arch = target.split("-")
            mapped.setdefault(edition, {}).setdefault(platform, {})[arch] = pin_url(target, edition)
            if edition == "full":
                for p, urls in doc["installer_urls"].items():
                    installers.setdefault(p, {}).update(urls)
            sandboxes.add(doc["sandbox_version"])
    if len(sandboxes) != 1:
        raise ValueError("Sandbox versions differ")
    current.update(version=VERSION, version_id=BUILD, channel="stable",
                   sandbox_version=sandboxes.pop(), installer_urls=installers,
                   installer_url=installers["windows"]["x64"],
                   notes=f"Manually selected stable release: {SOURCE}.")
    current.setdefault("channels", {})["stable"] = {
        "manifest_urls": mapped, "version": VERSION, "version_id": BUILD,
        "source_release_url": f"{BASE}/tag/{SOURCE}",
    }
    return current


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("wait", "apply"))
    parser.add_argument("pin_file", type=Path)
    args = parser.parse_args()
    if args.action == "wait":
        deadline = time.monotonic() + 65 * 60
        while time.monotonic() < deadline:
            try:
                pins = collect()
            except (OSError, ValueError, KeyError) as error:
                print(f"Waiting for stable pins: {error}", flush=True)
                pins = None
            if pins is not None:
                args.pin_file.write_text(json.dumps(pins))
                print("Verified all nine platform and edition manifests.", flush=True)
                return
            time.sleep(30)
        raise TimeoutError("Stable publication did not complete; API remains unchanged")
    path = Path("update-manifest.json")
    pins = json.loads(args.pin_file.read_text())
    # Recheck the live pins before changing the public document.
    actual = collect()
    if actual is None or actual != pins:
        raise ValueError("Stable pins changed after verification")
    current = json.loads(path.read_text())
    path.write_text(json.dumps(build_document(current, pins), indent=2) + "\n")


if __name__ == "__main__":
    main()
