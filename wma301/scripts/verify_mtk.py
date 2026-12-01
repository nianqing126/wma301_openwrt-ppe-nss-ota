#!/usr/bin/env python3
"""Verify the full-source MT7981 FIT and assemble isolated OTA artifacts."""
from __future__ import annotations

import argparse
import json
import lzma
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory

from aurora import COMMIT, PACKAGE_NAME, PACKAGE_VERSION
from fit_inspect import parse_fit, text_prop
from mtk_packages import selected_packages
from pack_unified_ota import BANNED, IMAGE, MANIFEST, load_shared, require, sha256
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


TEMPINFO = "sbin/tempinfo"
OTA_RELEASE = "etc/immortal-ppe-ota-release"
OTA_MENU = "usr/share/luci/menu.d/zzzz-ota-flash-cache.json"
OTA_PAYLOAD = (
    OTA_RELEASE, OTA_MENU, "usr/sbin/ppe-update",
    "usr/libexec/ppe-update-wma301-preflight", "etc/init.d/ppe-update",
    "usr/share/rpcd/acl.d/luci-app-ppe-update.json",
)
HNAT_RPC = "usr/share/rpcd/ucode/luci.wma301-hnat"
HNAT_PAYLOAD = (
    HNAT_RPC, "www/luci-static/resources/wma301/hnat.js",
    "etc/uci-defaults/99-wma301-mtk-apps",
    "etc/hotplug.d/net/99-mtk-smp",
)
DEVICE = "wma301mtk"


def ota_identity(overlay: Path) -> tuple[str, int]:
    spec = load_shared().device_spec(DEVICE)
    values = dict(line.split("=", 1) for line in (overlay / OTA_RELEASE).read_text().splitlines())
    tag = values["OTA_TAG"]
    build = int(values["OTA_BUILD"])
    require(values["OTA_CHANNEL"] == spec["channel"] and
            tag.startswith(spec["tag_prefix"]) and build > 1_000_000_000,
            "wrong embedded MT7981 OTA channel")
    return tag, build


def verify_rootfs(image: Path, tool: Path, overlay: Path, revision: str) -> None:
    buf = image.read_bytes()
    size, nodes = parse_fit(buf)
    with TemporaryDirectory() as work:
        rootfs = Path(work) / "rootfs.squashfs"
        rootfs.write_bytes(extract(buf, size, nodes, "rootfs-1"))
        menu = json.loads((overlay / OTA_MENU).read_text())
        flash = "www/luci-static/resources/view/" + menu["admin/system/flash"]["action"]["path"] + ".js"
        for name in (*OTA_PAYLOAD, *HNAT_PAYLOAD, flash, TEMPINFO, "lib/upgrade/platform.sh",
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
        for name in (TEMPINFO, HNAT_RPC, "etc/init.d/ppe-update", "etc/uci-defaults/98-wma301-mtk-firewall", "etc/hotplug.d/net/99-mtk-smp"):
            require(any(line.startswith("-rwxr-xr-x ") and line.endswith(f" squashfs-root/{name}")
                        for line in detailed.splitlines()), f"{name} is not executable")
        inventory = subprocess.check_output([str(tool), "-ls", str(rootfs)], text=True)
        paths = {line.removeprefix("squashfs-root/") for line in inventory.splitlines()
                 if line.startswith("squashfs-root/")}
        require("usr/sbin/iwpriv" in paths, "WEXT tool missing from FIT")
        required_apps = {
            "etc/init.d/turboacc", "sbin/smp.sh",
            "www/luci-static/resources/view/turboacc.js",
        }
        require(required_apps <= paths, f"missing vendor app payload: {sorted(required_apps - paths)}")
        require("usr/share/luci/menu.d/luci-app-wma301-hnat.json" not in paths,
                "obsolete standalone HNAT menu still installed")
        require("etc/init.d/sqm" not in paths, "duplicate SQM service is still installed")
        require("etc/init.d/eqos" not in paths, "unwanted EQoS service is still installed")
        require("etc/init.d/irqbalance" not in paths, "conflicting irqbalance service is still installed")
        require("etc/init.d/cpufreq" not in paths, "unsupported cpufreq service is still installed")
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
    paths = {line.removeprefix("./") for line in inventory.decode().splitlines()}
    require({TEMPINFO, OTA_RELEASE, "usr/sbin/iwpriv"} <= paths,
            "recovery is missing the vendor temperature or OTA identity")
    tempinfo = subprocess.check_output(
        [str(tool), "-i", "--quiet", "--to-stdout", TEMPINFO, f"./{TEMPINFO}"], input=archive)
    require(tempinfo == (overlay / TEMPINFO).read_bytes(), "wrong recovery temperature script")


def read_manifest(manifest: Path) -> dict[str, str]:
    installed = {}
    for line in manifest.read_text().splitlines():
        if not line.strip():
            continue
        name, separator, version = line.partition(" - ")
        require(bool(name and separator and version) and name not in installed,
                f"invalid package manifest line: {line}")
        installed[name] = version
    return installed


def verify_persistent(images: Path, tools: Path, overlay: Path, revision: str) -> dict:
    image = images / IMAGE
    installed = read_manifest(images / MANIFEST)
    selected = set(selected_packages())
    expected = DRIVERS | {item for item in selected if not item.startswith("-")}
    excluded = BANNED | STOCK_WIFI | {item[1:] for item in selected if item.startswith("-")}
    require(expected <= installed.keys(), f"missing installed packages: {sorted(expected - installed.keys())}")
    unexpected = {name for name in installed
                  if name in excluded or name.startswith(("kmod-mt76", "kmod-mt7915"))}
    require(not unexpected, f"unexpected packages: {sorted(unexpected)}")
    require(installed[PACKAGE_NAME] == PACKAGE_VERSION, "unexpected Aurora package version")
    require(1_000_000 < image.stat().st_size < 96 * 1024 * 1024,
            "sysupgrade FIT size is outside the existing WMA301 envelope")
    metadata = json.loads(subprocess.check_output(
        [str(tools / "fwtool"), "-q", "-i", "-", str(image)]))
    require({board.decode() for board in BOARDS} <= set(metadata["supported_devices"]),
            "sysupgrade metadata does not allow both WMA301 revisions")
    require(metadata["version"]["revision"] == revision,
            "FIT revision does not match the verified upstream version")
    report = verify_one(image, True)
    mt7981_binding(image)
    verify_rootfs(image, tools / "unsquashfs4", overlay, revision)
    ota_identity(overlay)
    return report


def package_ota(images: Path, output: Path, overlay: Path, provenance: dict, reports: list) -> list[str]:
    shared = load_shared()
    spec = shared.device_spec(DEVICE)
    tag, build = ota_identity(overlay)
    output.mkdir(parents=True, exist_ok=False)
    image = output / spec["image"]
    manifest = output / spec["manifest"]
    shutil.copy2(images / IMAGE, image)
    shutil.copy2(images / MANIFEST, manifest)
    first, *rest = reports
    (output / "manifest.json").write_text(json.dumps({
        **provenance, "hardware_validation": "NOT_TESTED",
        "outputs": [{**first, "file": image.name}, *rest],
    }, indent=2) + "\n")
    shared.metadata(tag=tag, build=build, upstream=provenance["immortalwrt_sha"], ppe="",
                    image=image, manifest=manifest, output=output / "ota.json",
                    builder_tag=provenance.get("builder_tag", ""),
                    source_commit=provenance["local_sha"], device=DEVICE)
    return [image.name, manifest.name, "manifest.json", "ota.json"]


def write_checksums(output: Path, names: list[str]) -> None:
    (output / "sha256sums").write_text("".join(
        f"{sha256(output / name)}  {name}\n" for name in names))


def bundle(tree: Path, output: Path) -> None:
    upstream = head(tree)
    require(upstream == BASE, "wrong ImmortalWrt source")
    images = tree / "bin/targets/mediatek/filogic"
    tools = tree / "staging_dir/host/bin"
    overlay = tree / "files"
    revision = (tree / ".wma301-mtk-revision").read_text().strip()
    report = verify_persistent(images, tools, overlay, revision)
    recovery, = images.glob("*tplink_wma301-v2*recovery.itb")
    recovery_report = verify_one(recovery, False)
    mt7981_binding(recovery)
    verify_recovery_rootfs(recovery, tools / "cpio", overlay)
    apks = list((tree / "bin").glob(f"**/{PACKAGE_NAME}-{PACKAGE_VERSION}.apk"))
    require(len(apks) == 1, "expected one native Aurora APK")
    recovery_name = recovery.name.replace("-v2-", "-v2-mtk-")
    provenance = {
        "build": "wma301-mt7981-vendor-full-source",
        "immortalwrt_sha": upstream,
        "immortalwrt_revision": revision,
        "chasey_sha": CHASEY,
        "aurora_sha": COMMIT,
        "local_sha": head(HERE.parent),
        "feeds": {p.name: head(p) for p in sorted((tree / "feeds").iterdir()) if (p / ".git").exists()},
        "build_config_sha256": sha256(tree / ".config"),
    }
    assets = package_ota(images, output, overlay, provenance, [
        report, {**recovery_report, "file": recovery_name},
    ])
    shutil.copy2(recovery, output / recovery_name)
    shutil.copy2(apks[0], output / apks[0].name)
    write_checksums(output, assets + [recovery_name, apks[0].name])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    bundle(a.upstream.resolve(), a.output.resolve())
