"""产品目录：项号、品类、允许操作与同次选择互斥组。"""
from __future__ import annotations

from dataclasses import dataclass

from .model import Op


@dataclass(frozen=True)
class Product:
    item_no: str
    name: str
    category: str
    allowed_ops: frozenset[Op]
    # 同次选择中不能同时持有的操作组，例如正式摘要与屏阅二选一
    mutex_groups: tuple[frozenset[Op], ...] = ()


class Catalog:
    def __init__(self, products: tuple[Product, ...]):
        self._by_item: dict[str, Product] = {p.item_no: p for p in products}
        self._by_name: dict[str, list[Product]] = {}
        for product in products:
            self._by_name.setdefault(product.name, []).append(product)

    def by_item(self, item_no: str) -> Product | None:
        return self._by_item.get(item_no)

    def by_name(self, name: str) -> list[Product]:
        return list(self._by_name.get(name.strip(), ()))

    @staticmethod
    def demo_catalog() -> "Catalog":
        """演示用的标准目录。"""
        screen_or_summary = (frozenset({Op.SUMMARY, Op.SCREEN}),)
        return Catalog((
            Product(
                item_no="JIA-101",
                name="甲资料",
                category="data_pack",
                allowed_ops=frozenset({Op.VERIFY, Op.DOWNLOAD, Op.SUMMARY, Op.SCREEN}),
                mutex_groups=screen_or_summary,
            ),
            Product(
                item_no="YI-202",
                name="乙资料",
                category="briefing",
                allowed_ops=frozenset({Op.VERIFY, Op.SUMMARY, Op.SCREEN}),
                mutex_groups=screen_or_summary,
            ),
            Product(
                item_no="BING-303",
                name="丙资料新品",
                category="briefing",
                allowed_ops=frozenset({Op.VERIFY, Op.SUMMARY, Op.SCREEN}),
                mutex_groups=screen_or_summary,
            ),
            Product(
                item_no="DING-404",
                name="丁资料试卷",
                category="exam_paper",
                allowed_ops=frozenset({Op.VERIFY, Op.SUMMARY}),
                mutex_groups=(),
            ),
        ))
