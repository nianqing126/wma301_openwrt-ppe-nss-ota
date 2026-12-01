# ImmortalWrt 固件 · 亚瑟 / WMA301 开源 / WMA301 闭源

仓库维护三套固件。亚瑟使用 IPQ60xx PPE/NSS。WMA301 v2.0/v2.1 的开源版使用 ImmortalWrt 的 mt76，闭源版使用 MediaTek mt_wifi、WARP、Conninfra 和 HNAT。

| 固件 | Builder | 固件打包 | OTA 通道与 Release 前缀 |
| --- | --- | --- | --- |
| 京东云 RE-SS-01（亚瑟） | [Arthur Hybrid Builder](.github/workflows/builder-immortalwrt-hybrid.yml) | [Arthur Firmware](.github/workflows/firmware-simple.yml) | `re-ss-01-immortal-ppe-nss` · `imm-re-ss-01-` |
| WMA301 开源 | [官方 Filogic ImageBuilder，按 SHA-256 校验](wma301/docs/OFFICIAL-IMAGEBUILDER.md) | [Official ImageBuilder + OTA](.github/workflows/wma301-firmware.yml) | `wma301-immortal-filogic` · `imm-wma301-` |
| WMA301 闭源 | [Build vendor ImageBuilder](.github/workflows/wma301-mtk-builder.yml) | [Vendor ImageBuilder + OTA](.github/workflows/wma301-mtk.yml) | `wma301mtk-immortal-filogic` · `imm-wma301mtk-` |

闭源 Builder 根据固定源码编译 Linux 6.18.60，把 WMA301 内核、DTB 和同一 ABI 的 APK 装入独立归档。固件打包 Action 复用指定的 `wma301mtk-builder-*`，校验内核、DTB 和完整包清单后生成带 `-mtk-` 的固件及 OTA 元数据。开源打包使用独立的官方 Builder，拒绝闭源驱动包。

OTA 入口为 **LuCI → 系统 → 备份 / 升级 → 在线固件更新**。WMA301 两套固件只发现各自的正式 Release，固件名、OTA 通道、组和标签均分别校验。两套都要求设备已迁移到 121 MiB 单 UBI 四卷布局。旧闭源固件曾嵌入开源 OTA 身份或关闭 OTA，迁入新闭源通道需手动安装一次带独立身份的固件。

闭源打包默认上传验证 Artifact。发布预览或稳定 OTA 需要主分支上手动选择发布模式，稳定发布还需确认真机测试完成。详见 [闭源构建说明](wma301/mtk/README.md) 和 [在线更新说明](docs/CUSTOM-OTA.md)。

MX4200 v1 的 Actions 构建和发布入口已停用。历史 Release、OTA 元数据及构建源码可在 [MX4200 v1 归档说明](mx4200v1/README.md) 查阅。

## 存储与兼容补丁（亚瑟专用）

- p18：SquashFS / F2FS `rootfs_data`，用于配置持久化。
- p27：单独的 ext4 数据分区；构建流程不自动格式化该分区，也不作为旧式 extroot 强行挂载。
- 暂保留 **F2FS** 与 **sysupgrade 保留配置** 两项补丁，待上游修复并实机确认后移除。参考 [F2FS PR #26577](https://github.com/openwrt/openwrt/pull/26577) 和 [sysupgrade PR #26576](https://github.com/openwrt/openwrt/pull/26576)。

排查：

```sh
df -h /overlay
block info | grep mmcblk0p27
logread | grep -Ei 'f2fs|overlay|mount_root'
```

## 文档与目录

- [MX4200 v1 历史固件](mx4200v1/README.md)
- [WMA301 v2.0 专项说明](wma301/README.md)
- [OTA 更新说明](docs/CUSTOM-OTA.md)
- [Hybrid Builder](docs/HYBRID-BUILDER.md)
- [构建与版本判定](docs/IMMORTALWRT-PPE-NSS.md)
- [临时补丁](docs/TEMPORARY-PATCHES.md)
- [PPE/NSS 监控](docs/PPE-NSS-MONITOR.md)
- [Tailscale 与 WOL](docs/TAILSCALE-WOL.md)（亚瑟 LuCI：`VPN → Tailscale`、`服务 → 网络唤醒`）
- [sing-box](docs/SINGBOX.md)（亚瑟 LuCI：`服务 → sing-box`）
- [Dr.COM 源码（不打包）](docs/DRCOM-CAMPUS.md)
- [中文本地化](docs/CHINESE-LOCALIZATION.md)

`config/` 保存亚瑟构建配置，`files/` 保存共享 LuCI/OTA 模板，`wma301/` 保存两套 WMA301 固件的构建与校验逻辑，`mx4200v1/` 保存历史构建源码。
