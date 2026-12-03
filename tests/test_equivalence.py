import unittest

from desk.equivalence import ExpressionError, normalize_op, parse_qty
from desk.model import Op


class EquivalenceTest(unittest.TestCase):
    def test_synonyms_map_to_canonical_ops(self):
        self.assertEqual(normalize_op("离线校验"), Op.VERIFY)
        self.assertEqual(normalize_op("只检查示例"), Op.VERIFY)
        self.assertEqual(normalize_op("检查示例"), Op.VERIFY)
        self.assertEqual(normalize_op("下载许可"), Op.DOWNLOAD)
        self.assertEqual(normalize_op("正式资料"), Op.SUMMARY)
        self.assertEqual(normalize_op("查看脱敏摘要"), Op.SCREEN)
        self.assertEqual(normalize_op("屏阅"), Op.SCREEN)

    def test_unregistered_expression_fails_branch(self):
        with self.assertRaises(ExpressionError):
            normalize_op("转售")
        with self.assertRaises(ExpressionError):
            normalize_op("  ")

    def test_quantity_units_and_chinese_numbers(self):
        for expr, expected in [
            ("1份", 1), ("2套", 2), ("3次", 3), ("两份", 2),
            ("十份", 10), ("十二份", 12), ("二十份", 20), (" 2 份", 2),
        ]:
            self.assertEqual(parse_qty(expr), expected, expr)

    def test_bad_quantity_raises(self):
        for expr in ("份", "若干份", "-1份"):
            with self.assertRaises(ExpressionError, msg=expr):
                parse_qty(expr)
        # 0 可解析但不是正份数，由检查器按 UNKNOWN_QTY_EXPR 拒绝
        self.assertEqual(parse_qty("0份"), 0)


if __name__ == "__main__":
    unittest.main()
