"""约定好的可替换等价表达。

答复允许换一种说法，但只能换成本表登记过的等价表达；表外表达一律走
UNKNOWN_OP_EXPR / UNKNOWN_QTY_EXPR 失败分支，而不是猜。
"""
from __future__ import annotations

from .model import Op


class ExpressionError(ValueError):
    """原始表达无法按约定规范化。"""


# 操作等价说法：键为规范操作，值为客户/受理台都认可的替代表达
SYNONYMS: dict[Op, tuple[str, ...]] = {
    Op.VERIFY: (
        "校验", "离线校验", "只检查示例", "检查示例", "示例校验", "验证",
    ),
    Op.DOWNLOAD: (
        "下载", "资料下载", "下载许可", "正式下载",
    ),
    Op.SUMMARY: (
        "正式摘要", "正式资料", "领取正式资料", "领取正式摘要", "摘要领取",
    ),
    Op.SCREEN: (
        "脱敏摘要", "查看脱敏摘要", "屏阅", "屏幕阅览", "在线屏阅",
    ),
}

_EXPR_TO_OP: dict[str, Op] = {
    expr: op for op, exprs in SYNONYMS.items() for expr in exprs
}

# 份数单位等价：份 / 套 / 次 都只记数量
_QUANTITY_UNITS = "份套次"
_CN_DIGITS = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}


def normalize_op(expr: str) -> Op:
    """把操作的原始表达换成规范 Op，表外说法抛 ExpressionError。"""
    key = expr.strip()
    try:
        return _EXPR_TO_OP[key]
    except KeyError as exc:
        raise ExpressionError(f"未登记的操作表达: {expr!r}") from exc


def _chinese_number(text: str) -> int:
    if text == "十":
        return 10
    if "十" in text:
        head, tail = text.split("十", 1)
        tens = _CN_DIGITS[head] if head else 1
        ones = _CN_DIGITS[tail] if tail else 0
        return tens * 10 + ones
    if len(text) == 1 and text in _CN_DIGITS:
        return _CN_DIGITS[text]
    raise ExpressionError(f"未登记的中文数量: {text!r}")


def parse_qty(expr: str) -> int:
    """解析份数：阿拉伯数字或中文数字，单位 份/套/次 等价。"""
    text = expr.strip().replace(" ", "")
    while text and text[-1] in _QUANTITY_UNITS:
        text = text[:-1]
    if not text:
        raise ExpressionError(f"空份数表达: {expr!r}")
    if text.isdigit():
        return int(text)
    if all(ch in _CN_DIGITS or ch == "十" for ch in text):
        return _chinese_number(text)
    raise ExpressionError(f"未登记的份数表达: {expr!r}")
