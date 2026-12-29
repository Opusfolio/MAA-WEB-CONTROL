"""Shared bounds and resource-independent DepotMaintain presets, in desktop order."""


def inventory_quantity_limit(item_id: str) -> int:
    # The desktop CE preset is five million LMD. Normal Fight drops keep
    # their separate limit, as do all other inventory materials.
    return 5_000_000 if item_id == "4001" else 999_999


def inventory_presets() -> list[dict]:
    groups = (("A", "326", "323"), ("B", "325", "324"), ("C", "321", "327"), ("D", "322", "328"))
    presets = []
    for level, label, quantity in ((1, "芯片", 20), (2, "芯片组", 32)):
        rows = [{"stage": f"PR-{stage}-{level}", "item_id": f"{prefix}{level}", "quantity": quantity}
                for stage, first, second in groups for prefix in (first, second)]
        presets.append({"label": label, "targets": rows})
    for label, stage, item, quantity in (
        ("龙门币", "CE-6", "4001", 5_000_000),
        ("采购凭证", "AP-5", "4006", 8_000),
        ("技巧概要·卷3", "CA-5", "3303", 400),
    ):
        presets.append({"label": label, "targets": [{"stage": stage, "item_id": item, "quantity": quantity}]})
    return presets
