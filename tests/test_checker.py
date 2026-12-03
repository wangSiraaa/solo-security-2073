import unittest

from desk.catalog import Catalog, Product
from desk.checker import DifferenceChecker
from desk.model import Application, ApprovalLine, Op, Reply, RequestLine

CATALOG = Catalog.demo_catalog()
CHECKER = DifferenceChecker(CATALOG)


def app(ticket="T1", lines=()):
    return Application(ticket, "cust", tuple(lines))


def reply(ticket="T1", lines=()):
    return Reply(ticket, "clerk", tuple(lines))


def req(no, item, name, op_expr, qty_expr):
    return RequestLine(no, item, name, op_expr, qty_expr)


def apr(no, item, name, op_expr, qty_expr):
    return ApprovalLine(no, item, name, op_expr, qty_expr)


def codes(report):
    return {f.code for f in report.findings}


class CheckerHappyPathTest(unittest.TestCase):
    def test_equivalent_expressions_pass(self):
        application = app(lines=(
            req(1, "JIA-101", "甲资料", "离线校验", "1份"),
            req(2, "YI-202", "乙资料", "领取正式摘要", "2份"),
        ))
        response = reply(lines=(
            apr(1, "JIA-101", "甲资料", "检查示例", "1份"),
            apr(2, "YI-202", "乙资料", "正式资料", "两份"),
        ))
        report = CHECKER.check(application, response)
        self.assertTrue(report.passed, report.findings)
        self.assertEqual(report.reply_view[1].op, Op.SUMMARY)
        self.assertEqual(report.reply_view[1].qty, 2)

    def test_duplicate_same_product_ops_are_allowed_when_requested(self):
        # 同一产品重复写两个操作是合法的，按多集合逐份对齐
        application = app(lines=(
            req(1, "JIA-101", "甲资料", "离线校验", "1份"),
            req(2, "JIA-101", "甲资料", "下载", "1份"),
        ))
        response = reply(lines=(
            apr(1, "JIA-101", "甲资料", "离线校验", "1份"),
            apr(2, "JIA-101", "甲资料", "下载", "1份"),
        ))
        self.assertTrue(CHECKER.check(application, response).passed)

    def test_duplicate_line_number_fails(self):
        application = app(lines=(
            req(1, "JIA-101", "甲资料", "离线校验", "1份"),
            req(1, "YI-202", "乙资料", "正式摘要", "1份"),
        ))
        response = reply(lines=(
            apr(1, "JIA-101", "甲资料", "离线校验", "1份"),
            apr(2, "YI-202", "乙资料", "正式摘要", "1份"),
        ))
        self.assertIn("DUPLICATE_LINE_NO", codes(CHECKER.check(application, response)))


class CheckerAttackTest(unittest.TestCase):
    def _base_application(self):
        return app(lines=(
            req(1, "JIA-101", "甲资料", "离线校验", "1份"),
            req(2, "YI-202", "乙资料", "正式摘要", "2份"),
        ))

    def test_injected_download_is_extra_approval(self):
        response = reply(lines=(
            apr(1, "JIA-101", "甲资料", "离线校验", "1份"),
            apr(2, "YI-202", "乙资料", "正式摘要", "2份"),
            apr(3, "JIA-101", "甲资料", "下载", "1份"),
        ))
        report = CHECKER.check(self._base_application(), response)
        self.assertFalse(report.passed)
        extra = [f for f in report.findings if f.code == "R_EXTRA_APPROVAL"]
        self.assertEqual(extra[0].evidence["op"], "DOWNLOAD")

    def test_cross_product_merge_is_blocked(self):
        application = app("T2", (
            req(1, "JIA-101", "甲资料", "离线校验", "1份"),
            req(2, "JIA-101", "甲资料", "下载", "1份"),
            req(3, "YI-202", "乙资料", "只检查示例", "1份"),
        ))
        response = reply("T2", (
            apr(1, "JIA-101", "甲资料", "离线校验", "1份"),
            apr(2, "JIA-101", "甲资料", "下载", "1份"),
            apr(3, "YI-202", "乙资料", "下载", "1份"),  # 乙只允许校验
        ))
        report = CHECKER.check(application, response)
        self.assertFalse(report.passed)
        self.assertTrue(
            any(f.code == "R_EXTRA_APPROVAL"
                and f.evidence["item_no"] == "YI-202"
                for f in report.findings))

    def test_qty_inflation_is_extra_approval(self):
        response = reply(lines=(
            apr(1, "JIA-101", "甲资料", "离线校验", "1份"),
            apr(2, "YI-202", "乙资料", "正式摘要", "5份"),
        ))
        report = CHECKER.check(self._base_application(), response)
        self.assertIn("R_EXTRA_APPROVAL", codes(report))

    def test_qty_reduction_is_missing_approval(self):
        response = reply(lines=(
            apr(1, "JIA-101", "甲资料", "离线校验", "1份"),
            apr(2, "YI-202", "乙资料", "正式摘要", "1份"),
        ))
        report = CHECKER.check(self._base_application(), response)
        self.assertIn("R_MISSING_APPROVAL", codes(report))

    def test_dropped_line_is_missing_approval(self):
        response = reply(lines=(
            apr(1, "JIA-101", "甲资料", "离线校验", "1份"),
        ))
        report = CHECKER.check(self._base_application(), response)
        self.assertIn("R_MISSING_APPROVAL", codes(report))

    def test_unknown_expression_keeps_traceable_branch(self):
        response = reply(lines=(
            apr(1, "JIA-101", "甲资料", "转售", "1份"),
            apr(2, "YI-202", "乙资料", "正式摘要", "2份"),
        ))
        report = CHECKER.check(self._base_application(), response)
        self.assertIn("UNKNOWN_OP_EXPR", codes(report))
        self.assertFalse(report.passed)

    def test_mutex_summary_and_screen(self):
        application = app("T3", (
            req(1, "YI-202", "乙资料", "正式摘要", "1份"),
            req(2, "YI-202", "乙资料", "查看脱敏摘要", "1份"),
        ))
        response = reply("T3", (
            apr(1, "YI-202", "乙资料", "正式摘要", "1份"),
            apr(2, "YI-202", "乙资料", "查看脱敏摘要", "1份"),
        ))
        report = CHECKER.check(application, response)
        self.assertIn("REQUEST_MUTEX_VIOLATION", codes(report))
        self.assertIn("REPLY_MUTEX_VIOLATION", codes(report))

    def test_op_not_allowed_for_product(self):
        application = app("T4", (req(1, "DING-404", "丁资料试卷", "下载", "1份"),))
        response = reply("T4", (apr(1, "DING-404", "丁资料试卷", "下载", "1份"),))
        report = CHECKER.check(application, response)
        self.assertIn("OP_NOT_ALLOWED_FOR_PRODUCT", codes(report))

    def test_ambiguous_name_without_item_no(self):
        jia = CATALOG.by_item("JIA-101")
        catalog = Catalog(tuple(CATALOG._by_item.values()) + (
            Product("JIA-102", "甲资料", jia.category, jia.allowed_ops,
                    jia.mutex_groups),
        ))
        application = app("T5", (req(1, None, "甲资料", "离线校验", "1份"),))
        response = reply("T5", (apr(1, None, "甲资料", "离线校验", "1份"),))
        report = DifferenceChecker(catalog).check(application, response)
        self.assertIn("AMBIGUOUS_PRODUCT_NAME", codes(report))

    def test_item_name_conflict(self):
        response = reply(lines=(
            apr(1, "YI-202", "甲资料", "离线校验", "1份"),  # 项号与名称不符
        ))
        application = app(lines=(req(1, "YI-202", "甲资料", "离线校验", "1份"),))
        report = CHECKER.check(application, response)
        self.assertIn("PRODUCT_NAME_ITEM_CONFLICT", codes(report))

    def test_ticket_mismatch(self):
        application = app("T6", (req(1, "JIA-101", "甲资料", "离线校验", "1份"),))
        response = reply("T-OTHER", (apr(1, "JIA-101", "甲资料", "离线校验", "1份"),))
        self.assertIn("TICKET_MISMATCH", codes(CHECKER.check(application, response)))

    def test_checker_never_rewrites_reply(self):
        original = reply(lines=(
            apr(1, "JIA-101", "甲资料", "离线校验", "1份"),
            apr(2, "YI-202", "乙资料", "正式摘要", "5份"),
        ))
        snapshot = tuple(original.lines)
        CHECKER.check(self._base_application(), original)
        self.assertEqual(tuple(original.lines), snapshot)


if __name__ == "__main__":
    unittest.main()
