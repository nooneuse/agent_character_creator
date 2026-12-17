# SPDX-License-Identifier: Apache-2.0
"""Agent guidance only. Generating a brief or preview never requests a quote."""
from typing import Optional

from server.settings_store import SettingsStore


def lookup_enabled(settings: Optional[SettingsStore]) -> bool:
    return settings is not None and settings.load().get("defaults", {}).get("agent_price_lookup") is True


def price_guidance(enabled: bool) -> str:
    action = (
        "主动查价已开启。没有可靠报价时，同一计费配置只查一次供应商官方定价，查不到就说明未知。"
        if enabled else
        "主动查价已关闭。不另行搜索价格或打开定价页，缺少报价就说明未知。"
    )
    return (
        action + "沿用本轮同站点、账号、订阅、通道和计费配置下的可靠报价。网页提交前核对页面总积分，勿套用到 API。"
        "上传、付费仍需授权。无法核实符合用户预算时不提交。"
    )
