"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
"""
from __future__ import annotations

from typing import Any

from app.seed import AUX_SEED_ROWS, SEED_ROWS


class Store:
    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        # 辅助工作流表（如演练占用清单、场次、回执）不参与业务模块统计，
        # 避免把跨模块流程误当成第 19 个模块。
        self._aux_tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in AUX_SEED_ROWS.items()
        }

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def aux(self, name: str) -> list[dict[str, Any]]:
        """演练占用清单等工作流表：独立命名空间，按需建立。"""
        return self._aux_tables.setdefault(name, [])

    def reset_aux(self) -> None:
        """把工作流表恢复为种子数据，测试与演示均可重复执行。"""
        self._aux_tables = {
            name: [dict(row) for row in rows] for name, rows in AUX_SEED_ROWS.items()
        }


    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
