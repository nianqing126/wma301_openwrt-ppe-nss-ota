#!/usr/bin/env python3
"""Export the standalone WMA301 vendor ImageBuilder and repackage its firmware."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from fit_inspect import parse_fit, text_prop
from pack_unified_ota import IMAGE, MANIFEST, require, sha256
from prepare import HERE
from prepare_mtk import BASE, CHASEY, head
from verify import extract
from verify_mtk import STOCK_WIFI, package_ota, read_manifest, verify_persistent, write_checksums

ARCHIVE = "wma301mtk-imagebuilder.tar.zst"
METADATA = "builder.json"
BUILDER_MANIFEST = "wma301mtk-builder-packages.manifest"
ASSETS = (ARCHIVE, BUILDER_MANIFEST, "tempinfo-base")
TAG = re.compile(r"wma301mtk-builder-[0-9a-f]{24}")
REVISION = "r43519-" + BASE[:10]
PROFILE = "tplink_wma301-v2"
PLATFORM = "target/linux/mediatek/filogic/base-files/lib/upgrade/platform.sh"
CHANNEL = "wma301mtk-immortal-imagebuilder"


def fit_components(image: Path) -> dict[str, str]:
    buf = image.read_bytes()
    size, nodes = parse_fit(buf)
    default = text_prop(nodes["/configurations"]["default"])
    cfg = nodes[f"/configurations/{default}"]
    return {key: hashlib.sha256(extract(buf, size, nodes, text_prop(cfg[key]))).hexdigest()
            for key in ("kernel", "fdt")}


def export(tree: Path, output: Path) -> str:
    require(head(tree) == BASE, "wrong ImmortalWrt source for MT7981 Builder")
    config = set((tree / ".config").read_text().splitlines())
    require({"CONFIG_IB=y", "CONFIG_IB_STANDALONE=y"} <= config,
            "the vendor ImageBuilder must include its kernel-matched APK repository")
    images = tree / "bin/targets/mediatek/filogic"
    tools = tree / "staging_dir/host/bin"
    verify_persistent(images, tools, tree / "files", REVISION)
    build_archive, = images.glob("*-imagebuilder-*.tar.zst")
    entries = subprocess.check_output(["tar", "--zstd", "-tvf", str(build_archive)], text=True).splitlines()
    apk_entries = [line for line in entries if "/packages/" in line and line.endswith(".apk")]
    require(bool(apk_entries) and not any(line.startswith("l") for line in apk_entries),
            "vendor ImageBuilder must package regular APK files, not symlinks")
    output.mkdir(parents=True, exist_ok=False)
    shutil.copy2(build_archive, output / ARCHIVE)
    shutil.copy2(images / MANIFEST, output / BUILDER_MANIFEST)
    shutil.copy2(tree / "package/emortal/autocore/files/tempinfo", output / "tempinfo-base")
    checksums = {name: sha256(output / name) for name in ASSETS}
    tag = "wma301mtk-builder-" + checksums[ARCHIVE][:24]
    (output / METADATA).write_text(json.dumps({
        "schema": 1, "tag": tag, "channel": CHANNEL, "profile": PROFILE,
        "target": "mediatek/filogic", "immortalwrt_sha": BASE,
        "immortalwrt_revision": REVISION, "chasey_sha": CHASEY,
        "source_commit": head(HERE.parent),
        "fit_components": fit_components(images / IMAGE), "sha256": checksums,
    }, indent=2) + "\n")
    write_checksums(output, [*ASSETS, METADATA])
    return tag


def read_builder(bundle: Path, tag: str) -> dict:
    require(TAG.fullmatch(tag) is not None, "expected a WMA301 vendor Builder release tag")
    meta = json.loads((bundle / METADATA).read_text())
    require(meta["schema"] == 1 and meta["tag"] == tag and meta["channel"] == CHANNEL and
            meta["profile"] == PROFILE and meta["target"] == "mediatek/filogic" and
            meta["immortalwrt_sha"] == BASE and meta["immortalwrt_revision"] == REVISION and
            meta["chasey_sha"] == CHASEY and
            re.fullmatch(r"[0-9a-f]{40}", meta["source_commit"]) is not None,
            "wrong vendor Builder provenance")
    components = meta["fit_components"]
    require(set(components) == {"kernel", "fdt"} and
            all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest in components.values()),
            "incomplete vendor Builder FIT hashes")
    checksums = meta["sha256"]
    require(set(checksums) == set(ASSETS), "incomplete vendor Builder inventory")
    for name in ASSETS:
        require(sha256(bundle / name) == checksums[name], f"wrong SHA256 for {name}")
    require(tag == "wma301mtk-builder-" + checksums[ARCHIVE][:24], "Builder tag/hash mismatch")
    return meta


def repack(bundle: Path, tag: str, output: Path, epoch: int) -> None:
    meta = read_builder(bundle, tag)
    packages = read_manifest(bundle / BUILDER_MANIFEST)
    require(all(re.fullmatch(r"[a-zA-Z0-9_.+][a-zA-Z0-9_.+-]*", name) for name in packages),
            "invalid vendor Builder manifest package name")
    with TemporaryDirectory(prefix="wma301mtk-imagebuilder-") as root:
        work = Path(root)
        subprocess.run(["tar", "--zstd", "-xf", str(bundle / ARCHIVE), "-C", work], check=True)
        builder, = work.iterdir()
        config = set((builder / ".config").read_text().splitlines())
        require("CONFIG_IB_STANDALONE=y" in config and not (builder / "repositories").exists(),
                "vendor Builder must use its local APK repository")
        profiles = (builder / ".targetinfo").read_text().splitlines()
        filogic = profiles[profiles.index("Target: mediatek/filogic"):]
        target = filogic[1:next((i for i, line in enumerate(filogic[1:], 1)
                                if line.startswith("Target: ")), len(filogic))]
        require([line for line in target if line.startswith("Target-Profile: ")] ==
                [f"Target-Profile: DEVICE_{PROFILE}"], "unexpected profiles in vendor Builder")
        overlay = work / "files"
        subprocess.run([
            str(HERE / "scripts/stage_mtk.sh"), overlay, builder / PLATFORM,
            bundle / "tempinfo-base", REVISION, str(epoch),
        ], check=True)
        images = work / "images"
        package_selection = sorted(packages) + sorted(f"-{name}" for name in STOCK_WIFI)
        env = os.environ.copy()
        clean_path = [p for p in env.get("PATH", "").split(":")
                      if p.startswith("/") and " " not in p]
        env["PATH"] = ":".join(clean_path) if clean_path else "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        # OpenWrt's bundled host openssl rejects Ubuntu's OpenSSL 3.0 providers stanza.
        env.setdefault("OPENSSL_CONF", "/dev/null")
        subprocess.run(["make", "-s", "_check_keys"], cwd=builder, env=env, check=True)
        apk_paths = sorted((builder / "packages").glob("*.apk"))
        require(all(not p.is_symlink() and p.is_file() for p in apk_paths),
                "vendor Builder contains broken APK symlinks instead of regular files")
        apks = [p.name for p in apk_paths]
        require(bool(apks), "vendor Builder contains no local APKs")
        mkndx = [
            str(builder / "staging_dir/host/bin/apk"),
            "mkndx", "--allow-untrusted", "--output", "packages.adb",
        ]
        if "CONFIG_SIGNATURE_CHECK=y" in config:
            mkndx += [
                "--keys-dir", str(builder / "keys"),
                "--sign", str(builder / "keys/local-private-key.pem"),
            ]
        mkndx += apks
        subprocess.run(mkndx, cwd=builder / "packages", env=env, check=True)
        require((builder / "packages/packages.adb").is_file(),
                "failed to create local APK index packages.adb")
        subprocess.run([
            "make", "image", f"PROFILE={PROFILE}", f"PACKAGES={' '.join(package_selection)}",
            f"FILES={overlay}", f"BIN_DIR={images}",
        ], cwd=builder, env=env, check=True)
        require(read_manifest(images / MANIFEST) == packages,
                "repack changed the kernel-matched Builder package set")
        require(fit_components(images / IMAGE) == meta["fit_components"],
                "repack changed the vendor Builder kernel or device tree")
        report = verify_persistent(images, builder / "staging_dir/host/bin", overlay, REVISION)
        assets = package_ota(images, output, overlay, {
            "build": "wma301-mt7981-vendor-imagebuilder",
            "immortalwrt_sha": BASE, "immortalwrt_revision": REVISION,
            "chasey_sha": CHASEY, "local_sha": head(HERE.parent),
            "builder_tag": tag, "builder_source_commit": meta["source_commit"],
        }, [report])
    write_checksums(output, assets)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    build = sub.add_parser("export")
    build.add_argument("--upstream", required=True, type=Path)
    build.add_argument("--output", required=True, type=Path)
    image = sub.add_parser("repack")
    image.add_argument("--builder", required=True, type=Path)
    image.add_argument("--tag", required=True)
    image.add_argument("--epoch", required=True, type=int)
    image.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.action == "export":
        print(export(args.upstream.resolve(), args.output.resolve()))
    else:
        repack(args.builder.resolve(), args.tag, args.output.resolve(), args.epoch)


if __name__ == "__main__":
    main()
