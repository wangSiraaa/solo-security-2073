"""真实批准差异检查。

判断答复各条核准画格是否确实建立在客户原请求上：产品、操作、份数
逐项对齐，并检查同次选择的互斥权益。本模块是纯函数，只出报告不发证：
办不到原需求时只留下带稳定 code 的失败分支，任何升级/替换都不在此处
悄悄发生。
"""
from __future__ import annotations

from collections import Counter
from typing import Optional

from .catalog import Catalog, Product
from .equivalence import ExpressionError, normalize_op, parse_qty
from .model import (
    Application,
    ApprovalLine,
    CanonicalLine,
    DifferenceReport,
    Finding,
    Op,
    Reply,
    RequestLine,
    Severity,
)


def _finding(code: str, severity: Severity, ticket: str, line_no: Optional[int],
             message: str, **evidence: object) -> Finding:
    return Finding(code, severity, ticket, line_no, message, evidence)


def _resolve_product(catalog: Catalog, ticket: str, line_no: int,
                     item_no: Optional[str], product_name: str, side: str
                     ) -> tuple[Optional[Product], list[Finding]]:
    """按项号优先、名称兜底解析产品；重名且无项号属于歧义失败。"""
    if item_no:
        product = catalog.by_item(item_no)
        if product is None:
            return None, [_finding(
                "UNKNOWN_ITEM", Severity.ERROR, ticket, line_no,
                f"{side}第{line_no}行项号 {item_no} 不在产品目录",
                item_no=item_no, product_name=product_name)]
        if product.name != product_name.strip():
            return None, [_finding(
                "PRODUCT_NAME_ITEM_CONFLICT", Severity.ERROR, ticket, line_no,
                f"{side}第{line_no}行项号 {item_no} 对应「{product.name}」，"
                f"与所写「{product_name}」不一致",
                item_no=item_no, written_name=product_name,
                catalog_name=product.name)]
        return product, []

    products = catalog.by_name(product_name)
    if not products:
        return None, [_finding(
            "UNKNOWN_PRODUCT", Severity.ERROR, ticket, line_no,
            f"{side}第{line_no}行产品「{product_name}」无目录记录且未给项号",
            product_name=product_name)]
    if len(products) > 1:
        return None, [_finding(
            "AMBIGUOUS_PRODUCT_NAME", Severity.ERROR, ticket, line_no,
            f"{side}第{line_no}行「{product_name}」重名 {len(products)} 项，"
            "未给项号无法判定",
            product_name=product_name,
            candidates=[p.item_no for p in products])]
    return products[0], []


def _canonicalize(catalog: Catalog, ticket: str, line: RequestLine | ApprovalLine,
                  side: str) -> tuple[Optional[CanonicalLine], list[Finding]]:
    findings: list[Finding] = []
    product, product_findings = _resolve_product(
        catalog, ticket, line.line_no, line.item_no, line.product_name, side)
    findings.extend(product_findings)

    try:
        op = normalize_op(line.op_expr)
    except ExpressionError:
        op = None
        findings.append(_finding(
            "UNKNOWN_OP_EXPR", Severity.ERROR, ticket, line.line_no,
            f"{side}第{line.line_no}行操作表达 {line.op_expr!r} 不在等价约定表",
            raw=line.op_expr))

    try:
        qty = parse_qty(line.qty_expr)
        if qty <= 0:
            raise ExpressionError("份数必须为正数")
    except ExpressionError:
        qty = None
        findings.append(_finding(
            "UNKNOWN_QTY_EXPR", Severity.ERROR, ticket, line.line_no,
            f"{side}第{line.line_no}行份数表达 {line.qty_expr!r} 无法解析",
            raw=line.qty_expr))

    # 产品在目录里，但该产品业务上不允许这个操作
    if product is not None and op is not None and op not in product.allowed_ops:
        findings.append(_finding(
            "OP_NOT_ALLOWED_FOR_PRODUCT", Severity.ERROR, ticket, line.line_no,
            f"{side}第{line.line_no}行「{product.item_no}」不允许操作 "
            f"{op.value}，目录允许 {sorted(o.value for o in product.allowed_ops)}",
            item_no=product.item_no, op=op.value))

    view = CanonicalLine(
        side=side, line_no=line.line_no,
        item_no=product.item_no if product else (line.item_no or None),
        product_name=line.product_name, op=op, qty=qty,
        raw_op_expr=line.op_expr, raw_qty_expr=line.qty_expr)
    return view, findings


class DifferenceChecker:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog

    def check(self, application: Application, reply: Reply) -> DifferenceReport:
        findings: list[Finding] = []
        ticket = application.ticket
        if reply.ticket != ticket:
            findings.append(_finding(
                "TICKET_MISMATCH", Severity.ERROR, ticket, None,
                f"答卷票号 {reply.ticket} 与申请票号 {ticket} 不一致",
                application_ticket=ticket, reply_ticket=reply.ticket))

        request_view: list[CanonicalLine] = []
        reply_view: list[CanonicalLine] = []
        for line in application.lines:
            view, line_findings = _canonicalize(self.catalog, ticket, line, "申请")
            request_view.append(view)
            findings.extend(line_findings)
        for line in reply.lines:
            view, line_findings = _canonicalize(self.catalog, ticket, line, "答复")
            reply_view.append(view)
            findings.extend(line_findings)

        # 只有解析完整的行才进入对齐与互斥，避免在坏数据上再猜
        good_request = [v for v in request_view if v.op is not None and v.qty is not None]
        good_reply = [v for v in reply_view if v.op is not None and v.qty is not None]
        self._check_duplicate_line_no(ticket, application.lines, reply.lines, findings)
        self._check_multisets(ticket, good_request, good_reply, findings)
        self._check_mutex(ticket, good_request, findings, "REQUEST")
        self._check_mutex(ticket, good_reply, findings, "REPLY")
        return DifferenceReport(
            ticket=ticket,
            passed=not any(f.severity == Severity.ERROR for f in findings),
            request_view=request_view,
            reply_view=reply_view,
            findings=findings)

    @staticmethod
    def _check_duplicate_line_no(ticket: str,
                                 request_lines: tuple[RequestLine, ...],
                                 reply_lines: tuple[ApprovalLine, ...],
                                 findings: list[Finding]) -> None:
        for side, lines in (("申请", request_lines), ("答复", reply_lines)):
            counter = Counter(line.line_no for line in lines)
            for line_no, count in counter.items():
                if count > 1:
                    findings.append(_finding(
                        "DUPLICATE_LINE_NO", Severity.ERROR, ticket, line_no,
                        f"{side}画格行号 {line_no} 出现 {count} 次，行号必须唯一",
                        count=count))

    @staticmethod
    def _check_multisets(ticket: str, request: list[CanonicalLine],
                         reply: list[CanonicalLine],
                         findings: list[Finding]) -> None:
        """按 (项号, 操作) 做多集合对齐：份数少了缺权，多了越权。"""
        req_counter: Counter[tuple[str, Op]] = Counter()
        rep_counter: Counter[tuple[str, Op]] = Counter()
        for line in request:
            req_counter[(line.item_no, line.op)] += line.qty
        for line in reply:
            rep_counter[(line.item_no, line.op)] += line.qty

        for key in sorted(rep_counter.keys() | req_counter.keys()):
            item_no, op = key
            asked = req_counter.get(key, 0)
            granted = rep_counter.get(key, 0)
            if granted > asked:
                findings.append(_finding(
                    "R_EXTRA_APPROVAL", Severity.ERROR, ticket, None,
                    f"项号 {item_no} 的 {op.value} 核准 {granted} 份，"
                    f"超出原请求 {asked} 份（疑似合并别产品操作或加开）",
                    item_no=item_no, op=op.value, asked=asked,
                    granted=granted))
            elif granted < asked:
                findings.append(_finding(
                    "R_MISSING_APPROVAL", Severity.ERROR, ticket, None,
                    f"项号 {item_no} 的 {op.value} 仅核准 {granted} 份，"
                    f"原请求 {asked} 份未落实",
                    item_no=item_no, op=op.value, asked=asked,
                    granted=granted))

    def _check_mutex(self, ticket: str, lines: list[CanonicalLine],
                     findings: list[Finding], side: str) -> None:
        """同一次选择中，同一产品落入同一互斥组的操作只能出现一种。"""
        code = ("REQUEST_MUTEX_VIOLATION" if side == "REQUEST"
                else "REPLY_MUTEX_VIOLATION")
        side_cn = "申请" if side == "REQUEST" else "答复"
        by_item: dict[str, set[Op]] = {}
        line_nos: dict[str, list[int]] = {}
        for line in lines:
            if line.item_no is None:
                continue
            by_item.setdefault(line.item_no, set()).add(line.op)
            line_nos.setdefault(line.item_no, []).append(line.line_no)
        for item_no, ops in by_item.items():
            product = self.catalog.by_item(item_no)
            if product is None:
                continue
            for group in product.mutex_groups:
                conflict = ops & group
                if len(conflict) > 1:
                    findings.append(_finding(
                        code, Severity.ERROR, ticket, None,
                        f"{side_cn}中项号 {item_no} 同次选择了互斥权益 "
                        f"{sorted(op.value for op in conflict)}，只能二选一",
                        item_no=item_no,
                        ops=sorted(op.value for op in conflict),
                        line_nos=line_nos[item_no]))
