# Builder and firmware workflows

| Variant | Builder source | Firmware workflow |
| --- | --- | --- |
| Arthur | Published `imm-builder-*` and its compatible userland layer | [Arthur firmware](../.github/workflows/firmware-simple.yml) |
| WMA301 open-source Wi-Fi | Upstream official Filogic ImageBuilder pinned by SHA-256 | [WMA301 official](../.github/workflows/wma301-firmware.yml) |
| WMA301 vendor Wi-Fi | [Standalone vendor Builder](../.github/workflows/wma301-mtk-builder.yml), published as `wma301mtk-builder-*` | [WMA301 vendor firmware](../.github/workflows/wma301-mtk.yml) |

The firmware jobs reuse their respective Builders. For vendor Wi-Fi, run the Builder workflow after changing the kernel, drivers or package set. A repack from an existing vendor Builder verifies that the kernel, DTB and installed package versions match the source build. See the [vendor build and OTA instructions](../wma301/mtk/README.md).

MX4200 v1 workflows are retired. See the [MX4200 v1 archive](../mx4200v1/README.md) for existing artifacts and sources.
