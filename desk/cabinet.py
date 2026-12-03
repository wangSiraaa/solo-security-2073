"""独立份额柜与受理窗口。

份额柜保存*可真正交的受验资料*、一次性品类规则和客户最终选择；它与
报价/差异检查相互独立。关键边界：

* 权益按票号隔离——历史票里同名产品的下载许可不能救新票；
* 试卷批次不允给外部看，哪怕答复核准了也不兑现；
* 一次性品类同一客户同一产品只能领一次；
* 老读头只会按行读，认不出受理档分支权益，必须停住。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from .catalog import Catalog
from .model import Op
from .profile import Entitlement


class ReaderKind(str, Enum):
    LEGACY_LINE_READER = "LEGACY_LINE_READER"   # 旧型号窗口，只会按行读
    PROFILE_READER = "PROFILE_READER"           # 会读档互斥与资源承诺的新读头


# 会真正消耗实物库存、受一次性品类约束的操作
_DELIVERY_OPS = frozenset({Op.SUMMARY, Op.DOWNLOAD})


@dataclass(frozen=True)
class MaterialBatch:
    batch_id: str
    item_no: str
    qty: int                    # 可交付余量
    restricted: bool = False    # 试卷等不允给外部看的批次


@dataclass(frozen=True)
class Redemption:
    ok: bool
    reason: Optional[str]
    ticket: str
    item_no: str
    op: Op
    qty: int
    batch_id: Optional[str] = None
    entitlement_code: Optional[str] = None
    replay: bool = False
    detail: str = ""


@dataclass
class Cabinet:
    catalog: Catalog
    one_time_categories: frozenset[str]
    _batches: dict[str, list[MaterialBatch]] = field(default_factory=dict)
    _screen_seats: dict[str, int] = field(default_factory=dict)
    _entitlements: dict[str, list[Entitlement]] = field(default_factory=dict)
    # 一次性品类已领记录：(申请人, 项号)
    _claimed: set[tuple[str, str]] = field(default_factory=set)
    # 同一权益的重复递交按幂等处理，回放原回执
    _redemption_log: dict[tuple[str, Op], Redemption] = field(default_factory=dict)

    # ---- 份额柜维护 -------------------------------------------------

    def add_batch(self, batch: MaterialBatch) -> None:
        self._batches.setdefault(batch.item_no, []).append(batch)

    def configure_screen_seats(self, item_no: str, seats: int) -> None:
        self._screen_seats[item_no] = seats

    def register_entitlements(self, entitlements: tuple[Entitlement, ...]) -> None:
        for entitlement in entitlements:
            self._entitlements.setdefault(entitlement.ticket, []).append(entitlement)

    def historical_entitlement(self, ticket: str, entitlement: Entitlement) -> None:
        """登记历史票权益（例如甲柜另一笔同名产品下载许可）。"""
        self.register_entitlements((entitlement,))

    def find_entitlement(self, ticket: str, item_no: str,
                         op: Op) -> Optional[Entitlement]:
        for entitlement in self._entitlements.get(ticket, ()):
            if entitlement.item_no == item_no and entitlement.op == op:
                return entitlement
        return None

    # ---- ResourceView 实现（供资配方查可行性） ----------------------

    def has_available(self, item_no: str, op: Op, qty: int) -> bool:
        if op == Op.VERIFY:
            return True  # 检查示例不占实物份额
        if op == Op.SCREEN:
            return self._screen_seats.get(item_no, 0) >= qty
        return self._external_stock(item_no) >= qty

    def _external_stock(self, item_no: str) -> int:
        return sum(b.qty for b in self._batches.get(item_no, ())
                   if not b.restricted)

    # ---- 窗口兑现 ---------------------------------------------------

    def redeem(self, ticket: str, applicant: str, item_no: str, op: Op,
               reader: ReaderKind, requested_item_nos: frozenset[str],
               consented_profile_items: frozenset[str]) -> Redemption:
        """拿已核答卷到窗口兑现。

        ``requested_item_nos`` 是客户原申请实际出现的项号（防掉包）；
        ``consented_profile_items`` 是客户已同意受理档覆盖的项号。
        """
        entitlement = self.find_entitlement(ticket, item_no, op)
        if entitlement is None:
            return Redemption(False, "NO_ENTITLEMENT", ticket, item_no, op, 0,
                              detail="本票号下没有对应权益；历史票的同名产品"
                                     "许可不适用于本票")

        # 掉包防护：逐行权益必须是原申请行；档分支权益只能落在同意档
        # 覆盖且原申请出现过的产品上（操作可经档切换）。
        if entitlement.requires_profile_reader:
            if reader is ReaderKind.LEGACY_LINE_READER:
                return Redemption(False, "READER_CANNOT_READ_PROFILE",
                                  ticket, item_no, op, entitlement.qty,
                                  entitlement_code=entitlement.code,
                                  detail="老读头只认普通逐行标记，"
                                         "无法读取受理档分支权益")
            if item_no not in consented_profile_items:
                return Redemption(False, "WINDOW_APPLICATION_MISMATCH",
                                  ticket, item_no, op, entitlement.qty,
                                  entitlement_code=entitlement.code,
                                  detail="该档分支未获客户同意，窗口停住")
        if item_no not in requested_item_nos:
            return Redemption(False, "WINDOW_APPLICATION_MISMATCH",
                              ticket, item_no, op, entitlement.qty,
                              entitlement_code=entitlement.code,
                              detail="原申请没有这一项，疑似掉包，窗口停住")

        # 同一权益重复递交先回放（幂等），之后才是一次性品类对“新权益”
        # 的第二次领取判定。
        log_key = (entitlement.code, op)
        if log_key in self._redemption_log:
            previous = self._redemption_log[log_key]
            return Redemption(True, None, ticket, item_no, op, previous.qty,
                              batch_id=previous.batch_id,
                              entitlement_code=entitlement.code, replay=True,
                              detail="同一权益重复递交，回放原回执")

        product = self.catalog.by_item(item_no)
        one_time = (op in _DELIVERY_OPS and product is not None
                    and product.category in self.one_time_categories)
        claim_key = (applicant, item_no)
        if one_time and claim_key in self._claimed:
            return Redemption(False, "ALREADY_CLAIMED", ticket, item_no,
                              op, entitlement.qty,
                              entitlement_code=entitlement.code,
                              detail="该品类业务上只允许领一次")

        if op == Op.VERIFY:
            receipt = Redemption(True, None, ticket, item_no, op,
                                 entitlement.qty, batch_id=None,
                                 entitlement_code=entitlement.code,
                                 detail="离线校验示例，不占实物份额")
            self._redemption_log[log_key] = receipt
            return receipt

        if op == Op.SCREEN:
            seats = self._screen_seats.get(item_no, 0)
            if seats < entitlement.qty:
                return Redemption(False, "OUT_OF_SCREEN_SEAT", ticket,
                                  item_no, op, entitlement.qty,
                                  entitlement_code=entitlement.code,
                                  detail="屏阅席位不足")
            self._screen_seats[item_no] = seats - entitlement.qty
            receipt = Redemption(True, None, ticket, item_no, op,
                                 entitlement.qty, batch_id="SCREEN-SEAT",
                                 entitlement_code=entitlement.code,
                                 detail="脱敏摘要屏阅已开位")
            self._redemption_log[log_key] = receipt
            return receipt

        # 实物交付：试卷批次先判，再扣库存（一次性品类已在前面判定）
        batch = self._pick_external_batch(item_no, entitlement.qty)
        if batch is None:
            if any(b.restricted for b in self._batches.get(item_no, ())):
                return Redemption(False, "RESTRICTED_EXAM_MATERIAL", ticket,
                                  item_no, op, entitlement.qty,
                                  entitlement_code=entitlement.code,
                                  detail="仅有的批次来自不允给外部看的试卷，"
                                         "不能兑现")
            return Redemption(False, "OUT_OF_STOCK", ticket, item_no, op,
                              entitlement.qty,
                              entitlement_code=entitlement.code,
                              detail="可对外份额无货")

        self._consume_batch(batch, entitlement.qty)
        if one_time:
            self._claimed.add(claim_key)
        receipt = Redemption(True, None, ticket, item_no, op,
                             entitlement.qty, batch_id=batch.batch_id,
                             entitlement_code=entitlement.code,
                             detail="正式资料已实交")
        self._redemption_log[log_key] = receipt
        return receipt

    def _pick_external_batch(self, item_no: str,
                             qty: int) -> Optional[MaterialBatch]:
        for batch in self._batches.get(item_no, ()):
            if not batch.restricted and batch.qty >= qty:
                return batch
        return None

    def _consume_batch(self, batch: MaterialBatch, qty: int) -> None:
        batches = self._batches[batch.item_no]
        index = batches.index(batch)
        batches[index] = MaterialBatch(
            batch_id=batch.batch_id, item_no=batch.item_no,
            qty=batch.qty - qty, restricted=batch.restricted)
