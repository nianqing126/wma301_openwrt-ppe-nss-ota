#!/usr/bin/env python3
"""Fail early if the experimental vendor application profile loses its safeguards."""
from pathlib import Path
import subprocess
import json

from mtk_packages import selected_packages

HERE = Path(__file__).resolve().parents[1] / "mtk"
OVERRIDES = HERE / "application-overrides"
selected = set(selected_packages())
assert {"luci-app-turboacc-mtk", "luci-app-eqos-mtk", "mtk-smp",
        "luci-i18n-turboacc-mtk-zh-cn", "luci-i18n-eqos-mtk-zh-cn",
        "luci-app-irqbalance", "-luci-app-sqm", "-sqm-scripts",
        "-luci-i18n-sqm-zh-cn"} <= selected
assert not {"luci-app-sqm", "sqm-scripts", "mtkhqos_util"} & selected

turbo = OVERRIDES / "luci-app-turboacc-mtk"
eqos = OVERRIDES / "luci-app-eqos-mtk"
smp = OVERRIDES / "mtk-smp"
cli = eqos / "root/usr/sbin/eqos"
for script in (cli, eqos / "root/etc/init.d/eqos",
               turbo / "root/etc/init.d/turboacc", smp / "files/mtk_smp.init",
               smp / "files/smp.sh", HERE / "files/etc/uci-defaults/99-wma301-mtk-apps"):
    subprocess.run(["sh", "-n", script], check=True)
source = cli.read_text()
assert '64-QDMA layout unavailable' in source
assert '[ -e "$ACTIVE" ] || return 0' in source
assert 'pbr.config.enabled' in source
assert 'if ! eqos check; then' in (eqos / "root/etc/init.d/eqos").read_text()
assert 'o.readonly = true;' in (eqos / "htdocs/luci-static/resources/view/eqos.js").read_text()
assert 'hnatStatus.contents' in (turbo / "htdocs/luci-static/resources/view/turboacc.js").read_text()
acl = json.loads((turbo / "root/usr/share/rpcd/acl.d/luci-app-turboacc.json").read_text())
assert acl["luci-app-turboacc"]["read"]["ubus"]["luci.wma301-hnat"] == ["status"]
assert not (HERE / "files/usr/share/luci/menu.d/luci-app-wma301-hnat.json").exists()
assert 'smp_affinity_list' in (smp / "files/smp.sh").read_text()
assert 'return 0' in (smp / "files/mtk_smp.init").read_text()
print("PASS: vendor app selection, telemetry integration and experimental safeguards")
