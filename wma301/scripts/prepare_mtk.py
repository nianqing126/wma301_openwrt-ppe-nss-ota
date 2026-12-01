#!/usr/bin/env python3
"""Stage the MT7981 vendor-driver WMA301 profile in a disposable build tree."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess

from aurora import check_source
from prepare import DEVICE, HERE, change, need, prepare

MTK = HERE / "mtk"
BASE = "73bc086a62f951d96e5d7404f04c4d73e141cad2"
CHASEY = "458d2f7e9295ee3709dc4f0d5ca5fabbd4cc1863"
VENDOR_PATCHES = (
    5102, 5103, 5104, 5105, 5107, 5108, 5109, 5111, 5112, 5114, 5115, 5116,
    5118, 5201, 5202, 5203, 5204,
)
DRIVERS = ("conninfra", "warp", "mt_wifi", "wifi-profile")
APPLICATIONS = (
    "datconf", "l1parser", "hnat-detect", "mtwifi-cfg-ucode", "luci-app-mtwifi-cfg",
    "luci-app-turboacc-mtk", "luci-app-eqos-mtk", "mtk-smp",
)
KERNEL_OVERLAY = (
    "drivers/net/ethernet/mediatek/mtk_hnat",
    "drivers/net/wireless/wifi_utility",
    "include/net/ra_nat.h",
    "include/uapi/linux/wapp",
)


def head(repo: Path) -> str:
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                   text=True).strip()


def copy_path(source: Path, dest: Path, *, ignore=None) -> None:
    need(not dest.exists(), f"existing vendor input: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, dest, ignore=ignore)
    else:
        shutil.copy2(source, dest)


def stage_kernel(upstream: Path, vendor: Path) -> None:
    target = upstream / "target/linux/mediatek"
    source = vendor / "target/linux/mediatek"
    for rel in KERNEL_OVERLAY:
        copy_path(source / "files-6.12" / rel, target / "files-6.18" / rel)
    for number in VENDOR_PATCHES:
        matches = list((source / "patches-6.12").glob(f"999-zzz-{number}-*.patch"))
        need(len(matches) == 1, f"Chasey patch {number} changed")
        copy_path(matches[0], target / "patches-6.18" / f"990-{matches[0].name}")
    for patch in sorted((MTK / "patches-6.18").glob("*.patch")):
        copy_path(patch, target / "patches-6.18" / patch.name)
    with (target / "filogic/config-6.18").open("a") as stream:
        stream.write("\nCONFIG_RESET_TI_SYSCON=y\n")


def stage_packages(upstream: Path, vendor: Path, aurora: Path) -> None:
    source = vendor / "package/mtk"
    target = upstream / "package/mtk"
    for name in DRIVERS:
        ignore = shutil.ignore_patterns("mt7986*", "mt7916*", "patches-7672")
        copy_path(source / "drivers" / name, target / "drivers" / name, ignore=ignore)
    change(target / "drivers/mt_wifi/config.in", "default 0xc0000", "default 0x0")
    for name in APPLICATIONS:
        copy_path(source / "applications" / name, target / "applications" / name)
    # Local overrides of pinned vendor applications; no kernel changes.
    overrides = MTK / "application-overrides"
    for item in sorted(overrides.rglob("*")):
        if not item.is_file():
            continue
        dest = target / "applications" / item.relative_to(overrides)
        need(dest.is_file(), f"missing pinned vendor application input: {dest}")
        shutil.copyfile(item, dest)
    detect = target / "applications/mtwifi-cfg-ucode/files/lib/wifi/mtwifi.uc"
    change(detect, '"serialize": 1', '"serialize": 1,\n        "disabled": 1')
    copy_path(MTK / "mediatek_hnat.mk", target / "drivers/mediatek-hnat/Makefile")
    for name, patchdir in (("conninfra", "patches"), ("mt_wifi", "patches-7673"), ("warp", "patches")):
        copy_path(MTK / "package-patches" / f"{name}.patch",
                  target / "drivers" / name / patchdir / "200-linux-6.18.patch")
    copy_path(vendor / "package/network/utils/iwinfo-ucode",
              upstream / "package/network/utils/iwinfo-ucode")
    change(upstream / "package/network/utils/iwinfo-ucode/Makefile",
           "DEPENDS:=+ucode-mod-iwinfo @!PACKAGE_iwinfo",
           "DEPENDS:=+ucode-mod-iwinfo +ucode-mod-math @!PACKAGE_iwinfo")
    iwinfo = upstream / "package/network/utils/iwinfo"
    vendor_iwinfo = vendor / "package/network/utils/iwinfo"
    change(iwinfo / "Makefile", "+libubus +libiwinfo-data",
           "+libubus +libiwinfo-data +libl1parser")
    change(iwinfo / "Makefile", 'BACKENDS="nl80211"', 'BACKENDS="nl80211 mtk"')
    for patch in sorted((vendor_iwinfo / "patches").glob("000*.patch")):
        copy_path(patch, iwinfo / "patches" / patch.name)
    copy_path(vendor_iwinfo / "src", iwinfo / "src")
    wtools = upstream / "package/network/utils/wireless-tools"
    vendor_wtools = vendor / "package/network/utils/wireless-tools"
    for name in ("006-fix-iwconfig-rate-print-format.patch",
                 "007-iwconfig_cannot_show_32_bytes_ssid.patch"):
        copy_path(vendor_wtools / "patches" / name, wtools / "patches" / name)
    copy_path(aurora, upstream / "package/luci-theme-aurora",
              ignore=shutil.ignore_patterns(".git", ".github"))
    change(upstream / "package/luci-theme-aurora/Makefile",
           "PKG_RELEASE:=20260920", "PKG_RELEASE:=1")
    netifd_utils = upstream / "package/network/config/netifd/files/lib/netifd/utils.uc"
    change(
        netifd_utils,
        '\t\twhile (!f.error()) {\n\t\t\tlet data = trim(f.read("line"));',
        '\t\twhile (true) {\n\t\t\tlet line = f.read("line");\n\t\t\tif (!line)\n\t\t\t\tbreak;\n\t\t\tlet data = trim(line);',
    )


def stage_imagebuilder(upstream: Path) -> None:
    # Ship only APKs installed together into the source-built FIT.
    # Older output can contain identically named kmods from another ABI.
    continuation = " \\\n"
    change(
        upstream / "target/imagebuilder/Makefile",
        continuation.join((
            "\t$(FIND) $(wildcard $(PACKAGE_SUBDIRS)) -type f -name '*.$(PACKAGE_SUFFIX)'",
            "\t\t-exec $(CP) -t $(PKG_BUILD_DIR)/packages/ {} +",
        )),
        continuation.join((
            "\tset -e; sed -n 's/ - /-/p' $(BIN_DIR)/"
            "immortalwrt-mediatek-filogic-tplink_wma301-v2.manifest |",
            "\t\twhile IFS= read -r pkg; do",
            "\t\t\t$(CP) $(PACKAGE_DIR_ALL)/$$pkg.$(PACKAGE_SUFFIX) $(PKG_BUILD_DIR)/packages/;",
            "\t\tdone",
        )),
    )


def stage(upstream: Path, vendor: Path, aurora: Path) -> None:
    need(head(upstream) == BASE, "unexpected ImmortalWrt source commit")
    need(head(vendor) == CHASEY, "unexpected Chasey source commit")
    check_source(aurora)
    target = upstream / "target/linux/mediatek"
    image = target / "image/filogic.mk"
    if DEVICE not in image.read_text():
        prepare(upstream)
    need(not (upstream / "package/mtk").exists(), "vendor profile already staged")
    vendor_device = DEVICE.replace(
        "kmod-mt7915e kmod-mt7981-firmware mt7981-wo-firmware",
        "kmod-mt_wifi kmod-warp kmod-conninfra kmod-mediatek_hnat",
    )
    vendor_device = vendor_device.replace("TARGET_DEVICES += tplink_wma301-v2",
                                          "TARGET_DEVICES := tplink_wma301-v2")
    change(image, DEVICE, vendor_device)
    main_dts = target / "dts/mt7981b-tplink-wma301-v2.dts"
    with main_dts.open("a") as stream:
        stream.write('\n#include "wma301-mtk-mt7981.dtsi"\n')
    change(target / "dts/mt7981b-tplink-wma301-v2-common.dtsi",
           "partition@480000 {", "wma301_art: partition@480000 {")
    copy_path(MTK / "mt7981.dtsi", target / "dts/wma301-mtk-mt7981.dtsi")
    stage_kernel(upstream, vendor)
    stage_packages(upstream, vendor, aurora)
    stage_imagebuilder(upstream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("upstream", "vendor", "aurora"):
        parser.add_argument("--" + arg, required=True, type=Path)
    args = parser.parse_args()
    stage(args.upstream.resolve(), args.vendor.resolve(), args.aurora.resolve())
