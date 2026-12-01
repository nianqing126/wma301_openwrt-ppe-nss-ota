#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail

if [[ $# != 3 ]]; then
    echo "usage: $0 <prepared build tree> <verified rNNNNN-SHA> <OTA epoch>" >&2
    exit 2
fi

wma=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd -- "$1"
revision=$2

test -f package/mtk/drivers/mediatek-hnat/Makefile
test ! -e files
cat "$wma/configs/wma301.config" "$wma/mtk/mt7981.config" > .config
python3 "$wma/scripts/mtk_packages.py" "$PWD/.wma301-mtk-packages.txt"
python3 "$wma/scripts/test_mtk_apps.py"
# Vendor HNAT does not use the upstream TC offload callbacks.
python3 "$wma/scripts/mtk_firewall_ui.py" \
    "$PWD/feeds/luci/applications/luci-app-firewall/htdocs/luci-static/resources/view/firewall/zones.js"
python3 "$wma/scripts/sync_package_config.py" apply \
    --packages "$PWD/.wma301-mtk-packages.txt" --config .config
make defconfig
grep -Fxq 'CONFIG_IB_STANDALONE=y' .config
python3 "$wma/scripts/sync_package_config.py" check \
    --packages "$PWD/.wma301-mtk-packages.txt" --config .config

for package in kmod-mediatek_hnat kmod-warp kmod-conninfra kmod-mt_wifi \
               hnat-detect mtwifi-cfg-ucode luci-app-mtwifi-cfg iwinfo-ucode ucode-mod-math wireless-tools; do
    grep -Fxq "CONFIG_PACKAGE_${package}=y" .config || {
        echo "Missing MT7981 package after make defconfig: $package" >&2
        exit 1
    }
done
for package in kmod-mt7915e kmod-mt7981-firmware mt7981-wo-firmware bridger; do
    if grep -Fxq "CONFIG_PACKAGE_${package}=y" .config; then
        echo "Conflicting MediaTek package: $package" >&2
        exit 1
    fi
done
grep -Fxq 'CONFIG_TARGET_mediatek_filogic_DEVICE_tplink_wma301-v2=y' .config
grep -Eq '^CONFIG_MTK_RT_FIRST_IF_RF_OFFSET=0x0+$' .config

"$wma/scripts/stage_mtk.sh" "$PWD/files" \
    "$PWD/target/linux/mediatek/filogic/base-files/lib/upgrade/platform.sh" \
    "$PWD/package/emortal/autocore/files/tempinfo" "$revision" "$3"
printf '%s\n' "$revision" > .wma301-mtk-revision
