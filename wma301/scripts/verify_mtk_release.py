#!/usr/bin/env python3
"""Validate release payloads from a vendor Builder run."""
import argparse
import json
from pathlib import Path
import re

from mtk_builder import METADATA, REVISION, read_builder
from pack_unified_ota import load_shared, require, sha256
from verify_mtk import DEVICE


def check_inventory(directory: Path, checksums: dict[str, str]) -> None:
    require({p.name for p in directory.iterdir()} == checksums.keys() | {"sha256sums"},
            f"unexpected release assets in {directory}")
    actual = {}
    for line in (directory / "sha256sums").read_text().splitlines():
        digest, name = line.split("  ", 1)
        require(name not in actual, f"duplicate checksum for {name}")
        actual[name] = digest
    require(actual == checksums, f"wrong release checksums in {directory}")


def verify(artifact: Path, commit: str) -> dict[str, str]:
    builder = artifact / "builder"
    builder_meta = builder / METADATA
    builder_tag = json.loads(builder_meta.read_text())["tag"]
    lock = read_builder(builder, builder_tag)
    require(lock["source_commit"] == commit, "Builder source differs from the Actions run")
    check_inventory(builder, {**lock["sha256"], METADATA: sha256(builder_meta)})

    firmware = artifact / "repack-smoke"
    meta = json.loads((firmware / "ota.json").read_text())
    spec = load_shared().device_spec(DEVICE)
    expected = {key: spec[key] for key in ("board", "profile", "group", "channel", "layout",
                                           "image", "manifest")}
    expected.update(schema=1, repository="pzcn/openwrt-ppe-nss-ota",
                    source_commit=commit, builder_tag=builder_tag, target=lock["target"],
                    immortalwrt_commit=lock["immortalwrt_sha"])
    require(all(meta.get(key) == value for key, value in expected.items()),
            "firmware identity does not match the vendor Builder")
    release_tag = meta["tag"]
    require(re.fullmatch(rf"{spec['tag_prefix']}SNAPSHOT-{REVISION.split('-')[0]}-[0-9]{{12}}",
                         release_tag) is not None, "unexpected vendor firmware tag")
    image, manifest = spec["image"], spec["manifest"]
    hashes = {name: sha256(firmware / name)
              for name in (image, manifest, "ota.json", "manifest.json")}
    require(hashes[image] == meta["image_sha256"] and
            (firmware / image).stat().st_size == meta["image_size"] and
            hashes[manifest] == meta["manifest_sha256"] ==
            lock["sha256"]["wma301mtk-builder-packages.manifest"],
            "firmware payload differs from its OTA metadata or Builder packages")
    check_inventory(firmware, hashes)
    return {"builder": builder_tag, "firmware": release_tag}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    print(json.dumps(verify(args.artifact, args.commit)))
