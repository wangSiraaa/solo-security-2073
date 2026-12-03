import unittest

from desk.cabinet import Cabinet
from desk.catalog import Catalog
from desk.checker import DifferenceChecker
from desk.model import Application, ApprovalLine, Op, Reply, RequestLine
from desk.profile import (
    Allocator,
    Branch,
    Consent,
    Profile,
    ResourceClaim,
)


def passing_report(ticket="T1"):
    application = Application(ticket, "cust", (
        RequestLine(1, "JIA-101", "甲资料", "离线校验", "1份"),
        RequestLine(2, "YI-202", "乙资料", "正式摘要", "2份"),
    ))
    response = Reply(ticket, "clerk", (
        ApprovalLine(1, "JIA-101", "甲资料", "检查示例", "1份"),
        ApprovalLine(2, "YI-202", "乙资料", "正式资料", "两份"),
    ))
    return DifferenceChecker(Catalog.demo_catalog()).check(application, response)


def failing_report():
    application = Application("T2", "cust", (
        RequestLine(1, "JIA-101", "甲资料", "离线校验", "1份"),
    ))
    response = Reply("T2", "clerk", (
        ApprovalLine(1, "JIA-101", "甲资料", "下载", "1份"),
    ))
    return DifferenceChecker(Catalog.demo_catalog()).check(application, response)


def profile():
    return Profile("P1", "新组约定", (
        Branch("B-SCREEN", "摘要改屏阅", (
            ResourceClaim("YI-202", Op.SCREEN, 2, replaces_op=Op.SUMMARY),
        )),
        Branch("B-ALT", "同价摘要补位", (
            ResourceClaim("YI-202", Op.SUMMARY, 2),
        )),
    ))


def cabinet(stock):
    box = Cabinet(Catalog.demo_catalog(), frozenset({"briefing"}))
    from desk.cabinet import MaterialBatch
    box.add_batch(MaterialBatch("BY", "YI-202", stock))
    box.configure_screen_seats("YI-202", 4)
    return box


class AllocatorTest(unittest.TestCase):
    def test_failed_report_never_allocates(self):
        allocator = Allocator((profile(),), cabinet(0))
        result = allocator.allocate(
            failing_report(), (Consent("T2", "P1", True),))
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "DIFFERENCE_REPORT_FAILED")
        self.assertEqual(result.entitlements, ())

    def test_baseline_preferred_when_stock_available(self):
        allocator = Allocator((profile(),), cabinet(2))
        result = allocator.allocate(
            passing_report(), (Consent("T1", "P1", True),))
        self.assertTrue(result.ok)
        self.assertIsNone(result.branch_id)
        self.assertTrue(all(not e.requires_profile_reader
                            for e in result.entitlements))

    def test_out_of_stock_switches_within_consented_profile(self):
        allocator = Allocator((profile(),), cabinet(0))
        result = allocator.allocate(
            passing_report(), (Consent("T1", "P1", True),))
        self.assertTrue(result.ok)
        self.assertEqual(result.branch_id, "B-SCREEN")
        screen = next(e for e in result.entitlements
                      if e.item_no == "YI-202")
        self.assertEqual(screen.op, Op.SCREEN)
        self.assertTrue(screen.requires_profile_reader)
        # 甲的逐行校验权益仍保留
        self.assertIn(
            ("JIA-101", Op.VERIFY),
            {(e.item_no, e.op) for e in result.entitlements})

    def test_no_consent_keeps_failure_branch_no_silent_upgrade(self):
        allocator = Allocator((profile(),), cabinet(0))
        result = allocator.allocate(passing_report(), ())
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "NO_CONSENTED_PROFILE")

    def test_unconsented_profile_is_ignored(self):
        allocator = Allocator((profile(),), cabinet(0))
        result = allocator.allocate(
            passing_report(), (Consent("T1", "P1", False),))
        self.assertEqual(result.reason, "NO_CONSENTED_PROFILE")

    def test_no_feasible_branch_when_screen_full(self):
        box = cabinet(0)
        box.configure_screen_seats("YI-202", 0)
        allocator = Allocator((profile(),), box)
        result = allocator.allocate(
            passing_report(), (Consent("T1", "P1", True),))
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "NO_FEASIBLE_BRANCH")

    def test_contract_landing_shows_where_consent_lands(self):
        box = cabinet(0)
        allocator = Allocator((profile(),), box)
        consent = (Consent("T1", "P1", True),)
        current = allocator.allocate(passing_report(), consent)
        landing = allocator.where_lands(
            "T1",
            (ResourceClaim("JIA-101", Op.DOWNLOAD, 1),
             ResourceClaim("YI-202", Op.SCREEN, 2)),
            consent, current)
        download, screen = landing
        self.assertFalse(download.landed)
        self.assertEqual(download.reason, "NOT_IN_CONSENTED_PROFILE")
        self.assertTrue(screen.landed)
        self.assertEqual(screen.branch_id, "B-SCREEN")


if __name__ == "__main__":
    unittest.main()
