#!/usr/bin/env python3
"""Verify the full-source MT7981 FIT and assemble manual upgrade artifacts."""
from __future__ import annotations

import argparse
from fnmatch import fnmatchcase
import json
import lzma
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory

from aurora import COMMIT, PACKAGE_NAME, PACKAGE_VERSION
from fit_inspect import parse_fit, text_prop
from official_builder import read_packages
from pack_unified_ota import BANNED, IMAGE, MANIFEST, require, sha256
from prepare import HERE
from prepare_mtk import BASE, CHASEY, head
from verify import BOARDS, extract, verify_one

DRIVERS = {
    "kmod-mediatek_hnat", "kmod-warp", "kmod-conninfra", "kmod-mt_wifi",
    "hnat-detect", "mtwifi-cfg-ucode", "luci-app-mtwifi-cfg", "iwinfo-ucode", "ucode-mod-math",
    "wireless-tools",
}
STOCK_WIFI = {"kmod-mt7915e", "kmod-mt7981-firmware", "mt7981-wo-firmware", "bridger"}


def mt7981_binding(image: Path) -> None:
    buf = image.read_bytes()
    size, nodes = parse_fit(buf)
    default = text_prop(nodes["/configurations"]["default"])
    fdt_name = text_prop(nodes[f"/configurations/{default}"]["fdt"])
    _, dts = parse_fit(extract(buf, size, nodes, fdt_name))
    eth = dts["/soc/ethernet@15100000"]
    require("mediatek,vendor-hnat" in eth and "mediatek,wed" not in eth,
            "incorrect Ethernet PPE/WED ownership")
    require(dts["/soc/hnat@15100000"]["compatible"] == b"mediatek,mtk-hnat_v4\0",
            "HNAT platform node missing")
    require("resets" not in dts["/soc/hnat@15100000"],
            "HNAT must not claim WOCPU0 reset")
    wan, = [v for path, v in dts.items() if "/ports/port@" in path and v.get("label") == b"wan\0"]
    require(dts["/soc/hnat@15100000"].get("mtkdsa-wan-port") == wan["reg"],
            "HNAT WAN port must match the MT7531 switch port")
    require(dts["/soc/wed@15010000"]["compatible"] == b"mediatek,wed\0",
            "vendor WARP node missing")
    wifi = dts["/soc/wifi@18000000"]
    require(wifi["compatible"] == b"mediatek,wbsys\0", "vendor Wi-Fi node missing")
    art = [p for p in dts.values() if p.get("label") == b"art\0"]
    require(len(art) == 1 and
            wifi.get("mediatek,mtd-eeprom") == art[0].get("phandle", b"") + struct.pack(">I", 0),
            "Wi-Fi EEPROM must reference the read-only ART partition at offset 0")


STOCK_FLASH = "www/luci-static/resources/view/system/flash.js"
OTA_PATHS = (
    "etc/immortal-ppe-ota-release",
    "etc/config/ppe-update",
    "etc/init.d/ppe-update",
    "etc/rc.d/*ppe-update",
    "etc/uci-defaults/zz-ppe-update",
    "lib/upgrade/keep.d/ppe-update",
    "usr/sbin/ppe-update",
    "usr/libexec/ppe-update-wma301-preflight",
    "usr/share/rpcd/acl.d/luci-app-ppe-update.json",
    "usr/share/luci/menu.d/zzzz-ota-flash-cache.json",
    "www/luci-static/resources/view/system/flash-ota-*.js",
    "usr/share/*/*/luci-app-wma301-ota.json",
    "www/luci-static/resources/view/system/wma301-ota.js",
    "etc/config/wma301-ota",
    "usr/sbin/wma301-ota",
)
TEMPINFO = "sbin/tempinfo"
CRON_CLEANUP = "etc/uci-defaults/99-wma301-mtk-remove-ota-cron"


def verify_inventory(paths: set[str]) -> None:
    require({STOCK_FLASH, TEMPINFO, CRON_CLEANUP, "usr/sbin/iwpriv"} <= paths,
            "image missing manual LuCI upgrade, WEXT or MT7981 overlay files")
    leaked = sorted(path for path in paths
                    if any(fnmatchcase(path, pattern) for pattern in OTA_PATHS))
    require(not leaked, f"OTA unexpectedly present in MT7981 image: {leaked}")


def verify_rootfs(image: Path, tool: Path, overlay: Path, revision: str) -> None:
    buf = image.read_bytes()
    size, nodes = parse_fit(buf)
    with TemporaryDirectory() as work:
        rootfs = Path(work) / "rootfs.squashfs"
        rootfs.write_bytes(extract(buf, size, nodes, "rootfs-1"))
        for name in (TEMPINFO, CRON_CLEANUP, "lib/upgrade/platform.sh",
                     "etc/sysctl.d/12-wma301-mtk-bridge-nf.conf",
                     "etc/uci-defaults/98-wma301-mtk-firewall"):
            actual = subprocess.check_output([str(tool), "-cat", str(rootfs), name])
            require(actual == (overlay / name).read_bytes(), f"wrong FIT payload for {name}")

        netifd_utils = subprocess.check_output(
            [str(tool), "-cat", str(rootfs), "lib/netifd/utils.uc"], text=True)
        require("while (true) {" in netifd_utils and "if (!line)" in netifd_utils and "while (!f.error())" not in netifd_utils,
                "netifd utils.uc missing EOF break fix")

        release = subprocess.check_output(
            [str(tool), "-cat", str(rootfs), "etc/openwrt_release"], text=True)
        require(f"DISTRIB_REVISION='{revision}'" in release.splitlines(),
                "system revision does not match the verified upstream version")

        detailed = subprocess.check_output([str(tool), "-ll", str(rootfs)], text=True)
        for name in (TEMPINFO, CRON_CLEANUP, "etc/uci-defaults/98-wma301-mtk-firewall"):
            require(any(line.startswith("-rwxr-xr-x ") and line.endswith(f" squashfs-root/{name}")
                        for line in detailed.splitlines()), f"{name} is not executable")
        inventory = subprocess.check_output([str(tool), "-ls", str(rootfs)], text=True)
        paths = {line.removeprefix("squashfs-root/") for line in inventory.splitlines()
                 if line.startswith("squashfs-root/")}
        verify_inventory(paths)
        flash = subprocess.check_output([str(tool), "-cat", str(rootfs), STOCK_FLASH])
        require(b"ppe-update" not in flash and b"sysupgrade" in flash,
                "expected the standard LuCI upgrade page")
        modules = {
            Path(path).name.removesuffix(".zst").removesuffix(".xz").removesuffix(".gz")
            for path in paths if path.startswith("lib/modules/")
        }
        expected = {"mt_wifi.ko", "mtk_warp.ko", "mtk_warp_proxy.ko",
                    "conninfra.ko", "mtkhnat.ko"}
        require(expected <= modules, f"missing FIT modules: {sorted(expected - modules)}")
        require("mt7915e.ko" not in modules, "upstream Wi-Fi module conflicts with mt_wifi")


def verify_recovery_rootfs(image: Path, tool: Path, overlay: Path) -> None:
    buf = image.read_bytes()
    size, nodes = parse_fit(buf)
    default = text_prop(nodes["/configurations"]["default"])
    ramdisk = text_prop(nodes[f"/configurations/{default}"]["ramdisk"])
    archive = lzma.decompress(extract(buf, size, nodes, ramdisk))
    inventory = subprocess.check_output([str(tool), "-it", "--quiet"], input=archive)
    verify_inventory({line.removeprefix("./") for line in inventory.decode().splitlines()})
    tempinfo = subprocess.check_output(
        [str(tool), "-i", "--quiet", "--to-stdout", TEMPINFO, f"./{TEMPINFO}"], input=archive)
    require(tempinfo == (overlay / TEMPINFO).read_bytes(), "wrong recovery temperature script")


def bundle(tree: Path, output: Path) -> None:
    upstream = head(tree)
    require(upstream == BASE, "wrong ImmortalWrt source")
    require(not (output / "ota.json").exists(), "use a fresh output directory without old OTA assets")
    images = tree / "bin/targets/mediatek/filogic"
    image = images / IMAGE
    manifest = images / MANIFEST
    selected = set(read_packages(HERE / "configs/official-packages.txt"))
    expected = DRIVERS | {item for item in selected if not item.startswith("-")}
    excluded = BANNED | STOCK_WIFI | {item[1:] for item in selected if item.startswith("-")}
    revision = (tree / ".wma301-mtk-revision").read_text().strip()
    installed = {}
    for line in manifest.read_text().splitlines():
        if not line.strip():
            continue
        name, separator, version = line.partition(" - ")
        require(bool(name and separator and version), f"invalid package manifest line: {line}")
        installed[name] = version
    require(not (expected - installed.keys()), f"missing installed packages: {sorted(expected - installed.keys())}")
    require(not excluded.intersection(installed), f"unexpected packages: {sorted(excluded.intersection(installed))}")
    require(installed[PACKAGE_NAME] == PACKAGE_VERSION, "unexpected Aurora package version")
    apks = list((tree / "bin").glob(f"**/{PACKAGE_NAME}-{PACKAGE_VERSION}.apk"))
    require(len(apks) == 1, "expected one native Aurora APK")
    require(1_000_000 < image.stat().st_size < 96 * 1024 * 1024,
            "sysupgrade FIT size is outside the existing WMA301 envelope")
    tools = tree / "staging_dir/host/bin"
    metadata = json.loads(subprocess.check_output(
        [str(tools / "fwtool"), "-q", "-i", "-", str(image)]))
    require({board.decode() for board in BOARDS} <= set(metadata["supported_devices"]),
            "sysupgrade metadata does not allow both WMA301 revisions")
    require(metadata["version"]["revision"] == revision,
            "FIT revision does not match the verified upstream version")
    report = verify_one(image, True)
    mt7981_binding(image)
    recovery = sorted(images.glob("*tplink_wma301-v2*recovery.itb"))
    require(len(recovery) == 1, "expected one recovery FIT")
    recovery_report = verify_one(recovery[0], False)
    mt7981_binding(recovery[0])

    overlay = tree / "files"
    verify_rootfs(image, tools / "unsquashfs4", overlay, revision)
    verify_recovery_rootfs(recovery[0], tools / "cpio", overlay)
    output.mkdir(parents=True, exist_ok=True)
    for path in (image, manifest, recovery[0], apks[0]):
        shutil.copy2(path, output / path.name)
    provenance = {
        "build": "wma301-mt7981-vendor-full-source",
        "immortalwrt_sha": upstream,
        "immortalwrt_revision": revision,
        "chasey_sha": CHASEY,
        "aurora_sha": COMMIT,
        "local_sha": head(HERE.parent),
        "feeds": {p.name: head(p) for p in sorted((tree / "feeds").iterdir()) if (p / ".git").exists()},
        "build_config_sha256": sha256(tree / ".config"),
        "ota": "disabled",
        "hardware_validation": "NOT_TESTED",
    }
    (output / "manifest.json").write_text(
        json.dumps({**provenance, "outputs": [report, recovery_report]}, indent=2) + "\n")
    assets = (image.name, manifest.name, recovery[0].name, apks[0].name, "manifest.json")
    (output / "sha256sums").write_text("".join(
        f"{sha256(output / name)}  {name}\n" for name in assets))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    bundle(a.upstream.resolve(), a.output.resolve())
