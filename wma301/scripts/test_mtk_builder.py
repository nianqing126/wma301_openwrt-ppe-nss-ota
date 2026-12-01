#!/usr/bin/env python3
"""Offline checks for vendor Builder and OTA namespace separation."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory

from mtk_builder import ARCHIVE, ASSETS, BUILDER_MANIFEST, CHANNEL, METADATA, PROFILE, REVISION, read_builder
from pack_unified_ota import load_shared, sha256
from prepare_mtk import BASE, CHASEY
from stage_unified_ota import stage
from verify_mtk import ota_identity


def rejected(operation) -> None:
    try:
        operation()
    except ValueError:
        return
    raise AssertionError("accepted an incompatible vendor Builder or OTA identity")


with TemporaryDirectory() as work:
    root = Path(work)
    for name in ASSETS:
        (root / name).write_text(name)
    hashes = {name: sha256(root / name) for name in ASSETS}
    tag = "wma301mtk-builder-" + hashes[ARCHIVE][:24]
    metadata = {
        "schema": 1, "tag": tag, "channel": CHANNEL, "target": "mediatek/filogic",
        "profile": PROFILE, "immortalwrt_sha": BASE, "immortalwrt_revision": REVISION,
        "chasey_sha": CHASEY, "source_commit": "a" * 40, "sha256": hashes,
        "fit_components": {"kernel": "b" * 64, "fdt": "c" * 64},
    }
    lock = root / METADATA
    lock.write_text(json.dumps(metadata))
    assert read_builder(root, tag) == metadata
    rejected(lambda: read_builder(root, "imm-builder-" + "0" * 24))
    rejected(lambda: read_builder(root, "wma301mtk-builder-" + "0" * 24))
    lock.write_text(json.dumps({**metadata, "channel": "wma301-immortal-imagebuilder"}))
    rejected(lambda: read_builder(root, tag))
    lock.write_text(json.dumps(metadata))
    (root / BUILDER_MANIFEST).write_text("wrong package set")
    rejected(lambda: read_builder(root, tag))

    epoch = 1796059130
    overlay = root / "overlay"
    upgrade = overlay / "lib/upgrade/platform.sh"
    upgrade.parent.mkdir(parents=True)
    upgrade.write_text("# stock single-UBI integration\n")
    closed = "imm-wma301mtk-SNAPSHOT-r43519-202612010118"
    opened = "imm-wma301-SNAPSHOT-r43519-202612010118"
    rejected(lambda: stage(overlay, opened, epoch, "wma301mtk"))
    rejected(lambda: stage(overlay, closed, epoch, "wma301"))
    stage(overlay, closed, epoch, "wma301mtk")
    assert ota_identity(overlay) == (closed, epoch)
    assert upgrade.read_text() == "# stock single-UBI integration\n"
    assert load_shared().device_spec("wma301mtk")["image"].endswith("-mtk-squashfs-sysupgrade.itb")

print("PASS: vendor Builder integrity, isolated OTA identity and retained single-UBI upgrade")
