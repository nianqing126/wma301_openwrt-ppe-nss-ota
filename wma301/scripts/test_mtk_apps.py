#!/usr/bin/env python3
"""Fail early if the vendor application profile loses its safeguards."""
from pathlib import Path
import subprocess
import json

from mtk_packages import selected_packages

HERE = Path(__file__).resolve().parents[1] / "mtk"
OVERRIDES = HERE / "application-overrides"
selected = set(selected_packages())
assert {"luci-app-turboacc-mtk", "mtk-smp",
        "luci-i18n-turboacc-mtk-zh-cn",
        "-cpufreq", "-luci-app-cpufreq", "-luci-i18n-cpufreq-zh-cn",
        "-irqbalance", "-luci-app-irqbalance", "-luci-i18n-irqbalance-zh-cn",
        "-luci-app-sqm", "-sqm-scripts", "-luci-i18n-sqm-zh-cn"} <= selected
assert not {"cpufreq", "luci-app-cpufreq", "luci-i18n-cpufreq-zh-cn",
            "irqbalance", "luci-app-irqbalance", "luci-i18n-irqbalance-zh-cn",
            "luci-app-sqm", "sqm-scripts", "luci-app-eqos-mtk",
            "luci-i18n-eqos-mtk-zh-cn", "tc-full", "mtkhqos_util"} & selected
assert not (OVERRIDES / "luci-app-eqos-mtk").exists()

turbo = OVERRIDES / "luci-app-turboacc-mtk"
smp = OVERRIDES / "mtk-smp"
turbo_init = turbo / "root/etc/init.d/turboacc"
turbo_js = turbo / "htdocs/luci-static/resources/view/turboacc.js"
smp_sh = smp / "files/smp.sh"
smp_init = smp / "files/mtk_smp.init"
turbo_uci = turbo / "root/etc/uci-defaults/turboacc"
smp_hotplug = HERE / "files/etc/hotplug.d/net/99-mtk-smp"
for script in (turbo_init, turbo_uci, smp_init, smp_sh, smp_hotplug,
               HERE / "files/etc/uci-defaults/99-wma301-mtk-apps"):
    subprocess.run(["sh", "-n", script], check=True)
turbo_init_text = turbo_init.read_text()
assert 'config_get "fastpath_mh_update_nfct" "config" "fastpath_mh_update_nfct" "1"' in turbo_init_text
assert "wma301-eqos.active" not in turbo_init_text
turbo_rpc = (turbo / "root/usr/share/rpcd/ucode/luci.turboacc").read_text()
assert "popen" in turbo_rpc and "from 'fs'" in turbo_rpc
hnat_js = (HERE / "files/www/luci-static/resources/wma301/hnat.js").read_text()
assert "'require baseclass';" in hnat_js and "return baseclass.extend(" in hnat_js
wifi_js = (OVERRIDES / "luci-app-mtwifi-cfg/root/usr/share/luci-app-mtwifi-cfg/wireless-mtk.js").read_text()
assert all(k in wifi_js for k in ("穿墙模式", "均衡模式", "节能模式"))
turbo_uci_text = turbo_uci.read_text()
assert "set_default fastpath_mh_update_nfct 1" in turbo_uci_text
assert "set_default fastpath_mh_update_nfct 0" not in turbo_uci_text
smp_hotplug_text = smp_hotplug.read_text()
assert "/sbin/smp.sh" in smp_hotplug_text and "rax0" in smp_hotplug_text
turbo_js_text = turbo_js.read_text()
assert "hnatStatus.contents" in turbo_js_text
nfct_idx = turbo_js_text.index("fastpath_mh_update_nfct")
assert "o.default = o.enabled;" in turbo_js_text[nfct_idx:nfct_idx + 220]
acl = json.loads((turbo / "root/usr/share/rpcd/acl.d/luci-app-turboacc.json").read_text())
assert acl["luci-app-turboacc"]["read"]["ubus"]["luci.wma301-hnat"] == ["status"]
assert not (HERE / "files/usr/share/luci/menu.d/luci-app-wma301-hnat.json").exists()
smp_sh_text = smp_sh.read_text()
for marker in ("229 230", "237 243 245", "smp_affinity", "smp_affinity_list", "--check"):
    assert marker in smp_sh_text
smp_init_text = smp_init.read_text()
assert "/sbin/smp.sh" in smp_init_text
assert 'procd_add_reload_trigger "wireless"' in smp_init_text

# WMA301 LED schedule, WPS physical button & mt_wifi 11k/v/r + SCS + GreenAP checks
mtk_files = HERE / "files"
for script in (
    mtk_files / "etc/init.d/wma301-ledbtn",
    mtk_files / "usr/libexec/wma301-ledbtn",
    mtk_files / "etc/rc.button/wps",
    mtk_files / "etc/uci-defaults/98-wma301-ledbtn",
):
    subprocess.run(["sh", "-n", script], check=True)

menu_leds = json.loads((mtk_files / "usr/share/luci/menu.d/luci-mod-system-wma301.json").read_text())
assert menu_leds["admin/system/leds"]["title"] == "LED 与按键配置"

leds_js = (mtk_files / "www/luci-static/resources/view/system/leds.js").read_text()
for token in ("leds_off", "led_schedule", "night_enabled", "wma301_button",
              "short_action", "long_action", "cycle_txpower", "GridSection", "'led'"):
    assert token in leds_js, f"missing {token} in system/leds.js"

files_wifi_js = (mtk_files / "usr/share/luci-app-mtwifi-cfg/wireless-mtk.js").read_text()
assert files_wifi_js == wifi_js, "files/ wireless-mtk.js must stay synced with application-overrides/"
for token in ("ieee80211k", "ieee80211v", "ieee80211r", "'scs'", "'greenap'"):
    assert token in wifi_js, f"missing {token} in wireless-mtk.js"

dat_defs = json.loads((mtk_files / "usr/share/schema/mtwifi/dat-defs.json").read_text())
assert dat_defs["VIF_CFGS"]["RRMEnable"] == "1"
assert dat_defs["VIF_CFGS"]["WNMEnable"] == "1"
assert dat_defs["VIF_CFGS"]["FtSupport"] == "1"
assert dat_defs["VIF_CFGS"]["FtOnly"] == "0"
assert dat_defs["CHIP_CFGS"]["greenap"] == ["GreenAP", "1"]

dev_schema = json.loads((mtk_files / "usr/share/schema/mtwifi/wireless.device.json").read_text())
assert {"scs", "greenap"} <= set(dev_schema["properties"])
iface_schema = json.loads((mtk_files / "usr/share/schema/mtwifi/wireless.iface.json").read_text())
assert {"ieee80211v", "ieee80211r"} <= set(iface_schema["properties"])

converter_uc = (mtk_files / "usr/share/ucode/mtwifi/converter.uc").read_text()
for token in ("SCSEnable", "WNMEnable", "FtSupport", "FtOnly", "RRMEnable", 'type(conf[uci_key]) == "bool"'):
    assert token in converter_uc, f"missing {token} in converter.uc"

config_uc = (mtk_files / "usr/share/ucode/mtwifi/config.uc").read_text()
assert "sync_wnm_config" in config_uc

mtwifi_uc = (mtk_files / "lib/wifi/mtwifi.uc").read_text()
for token in ('"scs": 1', '"greenap":', '"ieee80211k": 1', '"ieee80211v": 1', '"ieee80211r": 1'):
    assert token in mtwifi_uc, f"missing {token} in mtwifi.uc"

assert "cp -fpL $(PACKAGE_DIR_ALL)/$$pkg.$(PACKAGE_SUFFIX)" in (HERE.parent / "scripts/prepare_mtk.py").read_text()
print("PASS: vendor app selection, telemetry integration and safeguards")
