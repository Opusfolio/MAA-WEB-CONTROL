from __future__ import annotations

from copy import deepcopy
from typing import Any

from .default_profiles import builtin_task_params


CAPABILITIES: dict[str, Any] = {
    "version": 1,
    "features": {
        "basement": {"enabled": True},
        "copilot": {
            "enabled": True,
            "available": True,
        },
        "tools": {
            "enabled": True,
            "available": True,
        },
        "settings": {"enabled": True},
    },
    "resources": {
        "enabled": True,
        "reason": "资源驱动选项从当前 MAA 配置目录读取，失败时前端保留内置降级。",
    },
    "profiles": {
        "defaults": ["daily-shoucai", "daily-shualizhi"],
    },
    "tasks": {
        "DepotMaintain": {
            "enabled": True,
            "title": "库存保持",
            "supports_advanced": False,
            "default_params": {"targets": [], "update_depot": True},
        },
        "StartUp": {
            "enabled": True,
            "title": "开始唤醒",
            "supports_advanced": True,
            "default_params": {
                "account": "",
                "start_game_enabled": True,
                "client_type": "Official",
            },
        },
        "Fight": {
            "enabled": True,
            "title": "理智作战",
            "supports_advanced": True,
            "default_params": builtin_task_params("fight"),
        },
        "Recruit": {
            "enabled": True,
            "title": "自动公招",
            "supports_advanced": True,
            "default_params": builtin_task_params("recruit"),
        },
        "Infrast": {
            "enabled": True,
            "title": "基建换班",
            "supports_advanced": True,
            "default_params": builtin_task_params("infrast"),
        },
        "Mall": {
            "enabled": True,
            "title": "信用收支",
            "supports_advanced": True,
            "default_params": builtin_task_params("mall"),
        },
        "Award": {
            "enabled": True,
            "title": "领取奖励",
            "supports_advanced": False,
            "default_params": builtin_task_params("award"),
        },
        "SwitchTheme": {
            "enabled": True,
            "title": "更换主题",
            "supports_advanced": False,
            "default_params": {"themes": []},
        },
        "OperProgress": {
            "enabled": True,
            "title": "干员培养",
            "supports_advanced": False,
            "default_params": {"plans": []},
        },
        "Roguelike": {
            "enabled": True,
            "title": "自动肉鸽",
            "supports_advanced": True,
            "default_params": builtin_task_params("roguelike"),
        },
        "Reclamation": {
            "enabled": True,
            "title": "生息演算",
            "supports_advanced": True,
            "default_params": {
                "theme": "沙洲遗闻",
                "strategy": "有存档，通过组装支援道具刷生息点数",
            },
        },
        "CloseDown": {
            "enabled": True,
            "title": "关闭游戏",
            "supports_advanced": False,
            "default_params": {
                "client_type": "Official",
            },
        },
        "Custom": {
            "enabled": True,
            "title": "自定义任务",
            "supports_advanced": True,
            "default_params": {
                "task_names": [],
            },
        },
        "UserDataUpdate": {
            "enabled": True,
            "title": "更新用户数据",
            "supports_advanced": False,
            "default_params": {
                "update_oper_box": True,
                "update_depot": True,
                "trigger_interval": "EveryTime",
            },
        },
    },
    "supports_visit_as_mall_subtask": True,
}


def build_capabilities() -> dict[str, Any]:
    return deepcopy(CAPABILITIES)
