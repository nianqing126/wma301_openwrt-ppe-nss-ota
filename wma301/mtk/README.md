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
4. 全源码构建使用已有插件清单。闭源固件使用独立 OTA 通道，保留 LuCI 手动固件升级。先核对 FIT、DTB、NAND 布局和实际 APK 清单，再生成本地测试附件。

原厂参考板分区、RSS/HWLRO、NETSYS v3、TOPS/NPU、MT7986/MT7987/MT7988 的设备定义及上游 WED 补丁系列未纳入本配置。补丁对照确认原厂 `999-wed-22` 的保留缓冲区修复已在 6.18 基线存在。上游 Ethernet 已有逐 DSA conduit 的队列映射，HNAT 复用它计算队列数。6.18 的 `timer_delete_sync`、`timer_container_of`、`page_frag_cache_drain` 及 `ccflags-y`（含 `conninfra` 转发 `EXTRA_CFLAGS`）分别接管原厂代码中的旧接口，并为 `iwinfo-ucode` 补齐 `ucode-mod-math` 依赖以及修复 `netifd` `utils.uc` 在多无线后端 `dump` 时未判 EOF 空行导致的死循环。

## Actions 与 OTA

1. 运行 [Build vendor ImageBuilder](../../.github/workflows/wma301-mtk-builder.yml)。它编译内核、DTB 和 APK，把单板型 ImageBuilder、固件和分阶段 RAM 镜像上传到 Actions。在主分支可手动选择 publish_builder 发布 ImageBuilder。
2. 对 Actions 中的固件完成真机验证后，运行 [Publish verified MTK firmware](../../.github/workflows/wma301-mtk-publish.yml)，填写原 Builder run ID 并确认测试。发布直接使用原产物。
3. 只调整软件包时，运行 [Vendor ImageBuilder + OTA](../../.github/workflows/wma301-mtk.yml)，输入 Builder tag 复用同一套内核、DTB 和 APK。默认输出 Actions 测试产物。

OTA 使用 `wma301mtk-immortal-filogic` 通道，匹配 `imm-wma301mtk-SNAPSHOT-*`。旧闭源固件需手动安装一次 `*-mtk-squashfs-sysupgrade.itb` 才能切换到该通道。在仍使用开源 OTA 身份的旧闭源固件上，通过 LuCI 原生上传入口迁移。两套固件的无线配置格式不同，跨版本类型手动切换时需重配无线。

## 构建和校验

在 Linux 文件系统准备三个源码副本并检出上表提交。以下命令假设当前目录有 `ota`、`immortalwrt`、`chasey`、`aurora`。由 ImmortalWrt 的 `scripts/feeds` 获取预装软件源。当前全量 feeds 若纳入 video 的 Qt 或 `luci-app-fwknopd` 会产生 Kconfig 循环，WMA301 无需这些包。

```sh
python3 ota/wma301/scripts/prepare_mtk.py --upstream immortalwrt --vendor chasey --aurora aurora
cp ota/wma301/mtk/feeds.conf immortalwrt/feeds.conf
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
tag=$(python3 ota/wma301/scripts/mtk_builder.py export --upstream immortalwrt --output wma301-mtk-builder)
python3 ota/wma301/scripts/mtk_builder.py repack --builder wma301-mtk-builder \
    --tag "$tag" --epoch "$(date -u +%s)" --output wma301-mtk-repack
(cd wma301-mtk-repack && sha256sum -c sha256sums)
```

测试产物使用和原版一致的 WMA301 v2.x sysupgrade FIT、设备标识和单 UBI 四卷布局。LuCI 状态总览通过 `iwpriv stat` 显示已启用频段的 2.4 GHz 和 5 GHz 温度。恢复 FIT 供内存启动检查。持久升级镜像适用于已完成单 UBI 四卷迁移的设备。

## 原厂驱动构建与分阶段真机验证

GitHub Actions 工作流 `wma301-mtk-builder.yml` 使用固定版本的源码和 feeds，输出完整固件及三个 RAM 测试镜像。校验完整固件后执行下列命令生成三个阶段的镜像，宿主机需要安装 device-tree-compiler 提供的 fdtput。

```sh
python3 ota/wma301/scripts/mtk_ram_stages.py --upstream immortalwrt --output wma301-ram
```

三个目录中的 ITB 都通过 U-Boot 内存启动，按 RAMBOOT.md 的方法载入。每个阶段独立重启，使用相同 LAN 口和电脑。先在 `01-lan` 检查 DHCP、ARP 和管理地址，再在 `02-hnat` 重复检查，并验证 LAN 到 WAN 的双向流量和 PPE 流表。最后在 `03-full` 检查有线回归、双频关联和无线到有线的转发。仅收到 DHCP 租约不足以验证硬件卸载。三个阶段均通过后，再验证已迁移到单 UBI 四卷布局设备的 NAND 启动和手动升级。

## MTK 应用测试版（第一阶段）

本分支追加 `mtk/packages.txt`，只覆盖闭源固件的软件包选择。TurboACC MTK 提供 HNAT 启停、绑定阈值、conntrack 计数同步和 TCP 拥塞控制；原先独立 HNAT/WARP 页面合并至网络 → TurboACC，继续使用已测试的只读 RPC。原生防火墙流分载选项不再显示。SQM 及其 LuCI、中文包不打入闭源测试镜像，旧 UCI 配置保留但禁用；其他设备和开源 WMA301 的公共清单不改。

**EQoS 仍是实验组件，不是已实现的硬件 QoS。** Chasey 的 EQoS 需要 64 个 QDMA TX 队列和 `/sys/kernel/debug/mtketh/qdma_*` 控制接口；当前 6.18 基线的 MT7981 只有 16 个队列，且没有移植 Chasey 的 999-eth-90/999-zzz-5113/999-eth-27 配套修改。第一阶段不碰 Ethernet 数据面，UI 锁定启用项，命令行启动先校验完整队列和控制节点；禁用时不清理其他服务的队列。PBR 和 EQoS 的标记尚未验证，禁止同时启动。后续单独移植 QDMA 并实机验证后再解除 UI 锁定。未引入 mtkhqos_util。

MTK SMP 的上游固定 IRQ 号不直接执行；`/sbin/smp.sh --check` 只读输出实际中断、亲和性和 RPS，保留 irqbalance 直到实机对比验证。不能把诊断脚本当作已经生效的 IRQ 优化。

新的应用需全源码 Builder 构建；旧 standalone Builder 不含新 APK，不能直接重打包。push 只生成 Actions Artifact，禁止自动发布 OTA。

验收：检查 TurboACC 页面及 WARP/PPE 状态；关闭/启用 HNAT 后检查 WAN 连通性、绑定流表和统计；打开 conntrack 同步后对比 nlbwmon 与实际流量；确认 EQoS 无可用布局时无法启动且不修改队列；记录 SMP inventory；核对 WAN 换口、PBR、Wi-Fi 历史及 OTA。此阶段不宣称硬件限速或 SMP 已经通过真机验证。
