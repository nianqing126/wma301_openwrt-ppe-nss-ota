# WMA301 v2.x 原厂 MT7981 驱动构建

| 构建输入 | 固定版本 |
| --- | --- |
| ImmortalWrt master | `73bc086a62f951d96e5d7404f04c4d73e141cad2`，`r43519-73bc086a62` |
| Linux | 6.18.60 |
| Chasey `25.12` | `458d2f7e9295ee3709dc4f0d5ca5fabbd4cc1863`，参考内核 6.12 |
| Aurora | 1.4.0，`84c27b66952e6fc4be60128067a6b88bfd34afb5` |

## 移植顺序和范围

1. 在 ImmortalWrt 的 Linux 6.18 补丁栈上复用 `wma301/scripts/prepare.py`。WMA301 v2.0/v2.1 的双套 LED、MT7531、NAND 和 UBI 卷约定继续来自同一设备定义。
2. 移入原厂 HNAT 模块及其所需的 VLAN、网桥、PPPoE、DSA 钩子。6.18 的 Ethernet 驱动仅在这个设备树显式请求时把 PPE 交给 HNAT。此时上游 TC 流卸载回调返回不支持。套件保留原厂转发元数据、复位通知和 RX PPD 链路，收包重定向使用 RCU 保护。
3. 加入 MT7981 的 Conninfra、WARP v2、mt_wifi 7.6.7.3、固件与无线用户空间管理。WARP 使用本板的 WO/WED 资源，mt_wifi 通过校准辅助代码读取只读 ART 分区，偏移为 `0x0`。所有模块使用同一内核构建。原厂射频配置依据 MT7981 参考配置，射频校准和 OEM 无线 MAC 仍需上线后实测。
4. 全源码构建使用已有插件清单和共享 OTA。先核对 FIT、DTB、NAND 布局和实际 APK 清单，再生成本地测试附件。

原厂参考板分区、RSS/HWLRO、NETSYS v3、TOPS/NPU、MT7986/MT7987/MT7988 的设备定义及上游 WED 补丁系列未纳入本配置。补丁对照确认原厂 `999-wed-22` 的保留缓冲区修复已在 6.18 基线存在。上游 Ethernet 已有逐 DSA conduit 的队列映射，HNAT 复用它计算队列数。6.18 的 `timer_delete_sync`、`timer_container_of`、`page_frag_cache_drain` 及 `ccflags-y` 分别接管原厂代码中的旧接口。

## 构建和校验

在 Linux 文件系统准备三个源码副本并检出上表提交。以下命令假设当前目录有 `ota`、`immortalwrt`、`chasey`、`aurora`。由 ImmortalWrt 的 `scripts/feeds` 获取预装软件源。当前全量 feeds 若纳入 video 的 Qt 或 `luci-app-fwknopd` 会产生 Kconfig 循环，WMA301 无需这些包。

```sh
python3 ota/wma301/scripts/prepare_mtk.py --upstream immortalwrt --vendor chasey --aurora aurora
(
    cd immortalwrt
    ./scripts/feeds update -a
    ./scripts/feeds install -a
    ./scripts/feeds uninstall luci-app-fwknopd
    if [ -d package/feeds/video ]; then
        find package/feeds/video -maxdepth 1 -type l -delete
    fi
)
ota/wma301/scripts/configure_mtk.sh immortalwrt r43519-73bc086a62 "$(date -u +%s)"
make -C immortalwrt -j16 V=s REVISION="$(cat immortalwrt/.wma301-mtk-revision)"
python3 ota/wma301/scripts/verify_mtk.py --upstream immortalwrt --output wma301-mtk-test
(cd wma301-mtk-test && sha256sum -c sha256sums)
```

测试产物使用和原版一致的 WMA301 v2.x sysupgrade FIT、设备标识、OTA 通道和单 UBI 四卷布局。恢复 FIT 供内存启动检查。持久升级镜像适用于已完成单 UBI 四卷迁移的设备。
