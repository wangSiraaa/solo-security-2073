"""领域模型：客户申请、受理答复、规范化行与差异发现。"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class Op(str, Enum):
    """规范化后的四种权益操作。"""

    VERIFY = "VERIFY"        # 离线校验 / 检查示例
    DOWNLOAD = "DOWNLOAD"    # 下载
    SUMMARY = "SUMMARY"      # 正式摘要 / 正式资料领取（可带走的交付物）
    SCREEN = "SCREEN"        # 脱敏摘要屏阅（只阅不带走）


class Severity(str, Enum):
    ERROR = "ERROR"  # 阻断发证
    WARN = "WARN"    # 留痕但不阻断


@dataclass(frozen=True)
class RequestLine:
    """客户原申请表上的一行（原始措辞，未经规范化）。"""

    line_no: int
    item_no: Optional[str]          # 项号；缺失时靠产品名解析，重名即歧义
    product_name: str
    op_expr: str                    # 操作的原始表达
    qty_expr: str                   # 份数的原始表达


@dataclass(frozen=True)
class ApprovalLine:
    """受理答复核准画格上的一行（原始措辞，可能使用等价说法）。"""

    line_no: int
    item_no: Optional[str]
    product_name: str
    op_expr: str
    qty_expr: str


@dataclass(frozen=True)
class Application:
    ticket: str
    applicant: str
    lines: tuple[RequestLine, ...]


@dataclass(frozen=True)
class Reply:
    ticket: str
    clerk: str
    lines: tuple[ApprovalLine, ...]


@dataclass(frozen=True)
class CanonicalLine:
    """规范化后的一行；解析失败的字段为 None，证据保留在 Finding 里。"""

    side: str                       # "request" 或 "reply"
    line_no: int
    item_no: Optional[str]
    product_name: str
    op: Optional[Op]
    qty: Optional[int]
    raw_op_expr: str
    raw_qty_expr: str


@dataclass(frozen=True)
class Finding:
    """一条可追查的差异发现。code 是稳定的机器可读分支码。"""

    code: str
    severity: Severity
    ticket: str
    line_no: Optional[int]
    message: str
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class DifferenceReport:
    ticket: str
    passed: bool
    request_view: list[CanonicalLine]
    reply_view: list[CanonicalLine]
    findings: list[Finding]

    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == Severity.ERROR]
