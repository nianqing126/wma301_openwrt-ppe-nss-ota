#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail

if [[ $# != 5 ]]; then
    echo "usage: $0 <new overlay> <platform.sh> <base tempinfo> <revision> <OTA epoch>" >&2
    exit 2
fi

wma=$(cd -- "$(dirname -- "$0")/.." && pwd)
overlay=$1
build=$5
test ! -e "$overlay"
tag=$(python3 "$wma/../scripts/ota_version.py" wma301mtk "$build" --revision "$4")

WMA301_ENABLE_OTA=false python3 "$wma/scripts/stage_files.py" --overlay "$overlay"
python3 "$wma/scripts/stage_files.py" --source "$wma/mtk/files" --overlay "$overlay"
install -Dm755 "$wma/mtk/96-wma301-mtk-mac" "$overlay/etc/uci-defaults/96-wma301-mtk-mac"
install -Dm755 "$wma/mtk/98-wma301-mtk-firewall" "$overlay/etc/uci-defaults/98-wma301-mtk-firewall"
install -Dm644 "$wma/mtk/12-wma301-mtk-bridge-nf.conf" "$overlay/etc/sysctl.d/12-wma301-mtk-bridge-nf.conf"
install -Dm755 "$2" "$overlay/lib/upgrade/platform.sh"
install -Dm755 "$3" "$overlay/sbin/tempinfo"
patch --batch --forward "$overlay/sbin/tempinfo" < "$wma/mtk/tempinfo.patch"
python3 "$wma/scripts/stage_unified_ota.py" \
    --overlay "$overlay" --tag "$tag" --build "$build" --device wma301mtk
