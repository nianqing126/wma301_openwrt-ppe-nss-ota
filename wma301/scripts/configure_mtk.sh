#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail

if [[ $# != 2 ]]; then
    echo "usage: $0 <prepared build tree> <verified rNNNNN-SHA>" >&2
    exit 2
fi

wma=$(cd -- "$(dirname -- "$0")/.." && pwd)
cd -- "$1"
revision=$2

test -f package/mtk/drivers/mediatek-hnat/Makefile
test ! -e files
cat "$wma/configs/wma301.config" "$wma/mtk/mt7981.config" > .config
python3 "$wma/scripts/sync_package_config.py" apply \
    --packages "$wma/configs/official-packages.txt" --config .config
make defconfig
python3 "$wma/scripts/sync_package_config.py" check \
    --packages "$wma/configs/official-packages.txt" --config .config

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

# Keep the board's manual FIT upgrade path. Shared OTA is paused for this profile.
WMA301_ENABLE_OTA=false python3 "$wma/scripts/stage_files.py" --overlay "$PWD/files"
install -Dm755 "$wma/mtk/96-wma301-mtk-mac" files/etc/uci-defaults/96-wma301-mtk-mac
install -Dm755 "$wma/mtk/98-wma301-mtk-firewall" files/etc/uci-defaults/98-wma301-mtk-firewall
install -Dm644 "$wma/mtk/12-wma301-mtk-bridge-nf.conf" files/etc/sysctl.d/12-wma301-mtk-bridge-nf.conf
install -Dm755 target/linux/mediatek/filogic/base-files/lib/upgrade/platform.sh \
    files/lib/upgrade/platform.sh
install -Dm755 "$wma/mtk/99-wma301-mtk-remove-ota-cron" files/etc/uci-defaults/99-wma301-mtk-remove-ota-cron
install -Dm755 package/emortal/autocore/files/tempinfo files/sbin/tempinfo
patch --batch --forward files/sbin/tempinfo < "$wma/mtk/tempinfo.patch"
printf '%s\n' "$revision" > .wma301-mtk-revision
