# SPDX-License-Identifier: GPL-2.0-only
include $(TOPDIR)/rules.mk
include $(INCLUDE_DIR)/kernel.mk

PKG_NAME:=mediatek-hnat
PKG_RELEASE:=1

include $(INCLUDE_DIR)/package.mk

define KernelPackage/mediatek_hnat
  SUBMENU:=Network Devices
  TITLE:=MediaTek MT7981 vendor hardware NAT
  DEPENDS:=@TARGET_mediatek_filogic +kmod-nf-conntrack +kmod-nf-nat
  KCONFIG:=CONFIG_NET_MEDIATEK_HNAT CONFIG_MTK_VENDOR_WIFI=y \
	CONFIG_BRIDGE_NETFILTER=y CONFIG_NETFILTER_FAMILY_BRIDGE=y
  FILES:=$(LINUX_DIR)/drivers/net/ethernet/mediatek/mtk_hnat/mtkhnat.ko
  AUTOLOAD:=$(call AutoProbe,mtkhnat)
endef

define Build/Compile
endef

$(eval $(call KernelPackage,mediatek_hnat))
