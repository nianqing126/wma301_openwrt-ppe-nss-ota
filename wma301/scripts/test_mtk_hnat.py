#!/usr/bin/env python3
"""Exercise the shipped rpcd code against vendor debugfs/procfs samples."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

source = (Path(__file__).resolve().parents[1] /
          "mtk/files/usr/share/rpcd/ucode/luci.wma301-hnat").read_text()
host = Path(sys.argv[1]).resolve()
with TemporaryDirectory() as tmp:
    root = Path(tmp)
    hnat, warp = root / "hnat", root / "warp_ctrl"
    script = root / "backend.uc"
    script.write_text(source.replace("/sys/kernel/debug/hnat", str(hnat))
                      .replace("/proc/warp_ctrl", str(warp)))

    def sample():
        return json.loads(subprocess.check_output([
            host / "bin/ucode", "-L", host / "lib/ucode", "-e",
            'print(loadfile(ARGV[0])()["luci.wma301-hnat"].status.call());', script,
        ]))

    assert all(value is None for value in sample().values())
    hnat.mkdir()
    engine = warp / "warp0"
    engine.mkdir(parents=True)
    (hnat / "hook_toggle").write_text("enabled\n")
    (hnat / "hnat_wan_if").write_text("lan2\ng_wandev=lan2\n")
    (hnat / "whnat_interface").write_text("0:ra0\n2:rax0\n")
    (engine / "ctrl").write_text("HW_TX_EN\t: TRUE\nATC_EN\t: FALSE\necho [0:HW_TX_EN ...\n")
    stats = hnat / "hnat_stats"
    header = "PPE num=2\n"
    zero = "PPE0: entry num=8192, BIND state num=0\n"
    stats.write_text(header + zero + "PPE1: entry num=8192, BIND state num=7\n")
    assert sample() == {
        "hook": True, "wan": "lan2", "wan_device": "lan2", "wireless": ["ra0", "rax0"],
        "warp": [{"id": 0, "hw_tx": True}], "ppe": [
            {"id": 0, "size": 8192, "state": "BIND", "count": 0},
            {"id": 1, "size": 8192, "state": "BIND", "count": 7},
        ],
    }
    stats.write_text("PPE num=1\nPPE0: entry num=8192, Unbind state num=128\n")
    (hnat / "hook_toggle").write_text("disabled\n")
    (hnat / "whnat_interface").write_text("")
    (engine / "ctrl").write_text("HW_TX_EN\t: FALSE\n")
    result = sample()
    assert result["ppe"][0]["state"] == "Unbind" and result["hook"] is False
    assert result["warp"][0]["hw_tx"] is False and result["wireless"] == []
    (engine / "ctrl").write_text("echo [0:HW_TX_EN |1:ATC_EN] [0:FALSE|1:TRUE] > ctrl\n")
    assert sample()["warp"][0]["hw_tx"] is None
    for broken in (header + zero, header + zero + zero, zero, header + "unrecognized\n"):
        stats.write_text(broken)
        assert sample()["ppe"] is None
print("PASS: vendor HNAT and WARP telemetry")
