import unittest

from desk.cabinet import Redemption
from desk.ledger import Ledger
from desk.model import Application, Op, Reply, RequestLine, ApprovalLine
from desk.profile import Consent, Entitlement


def application():
    return Application("T1", "cust", (
        RequestLine(1, "JIA-101", "甲资料", "离线校验", "1份"),
        RequestLine(2, "YI-202", "乙资料", "正式摘要", "2份"),
    ))


def response():
    return Reply("T1", "clerk", (
        ApprovalLine(1, "JIA-101", "甲资料", "检查示例", "1份"),
        ApprovalLine(2, "YI-202", "乙资料", "正式资料", "两份"),
    ))


class LedgerTest(unittest.TestCase):
    def test_round_trip_application_and_reply(self):
        ledger = Ledger()
        ledger.save_application(application())
        ledger.save_reply(response())
        loaded = ledger.load_application("T1")
        self.assertEqual(loaded.lines[1].op_expr, "正式摘要")
        self.assertEqual(ledger.latest_reply("T1").lines[1].qty_expr, "两份")

    def test_findings_and_consents_are_queryable(self):
        ledger = Ledger()
        ledger.save_application(application())
        ledger.save_reply(response())
        from desk.catalog import Catalog
        from desk.checker import DifferenceChecker
        report = DifferenceChecker(Catalog.demo_catalog()).check(
            application(), response())
        ledger.save_report(report)
        ledger.save_consent(Consent("T1", "P1", True))
        view = ledger.ticket_view("T1")
        self.assertEqual(view["findings"], [])
        self.assertEqual(view["consents"], [{"profile_id": "P1",
                                             "accepted": True}])

    def test_entitlements_and_redemptions_persist(self):
        ledger = Ledger()
        entitlement = Entitlement("ENT-1", "T1", "YI-202", Op.SUMMARY, 2,
                                  "REQUEST_LINE", False)
        ledger.save_entitlements((entitlement,))
        ledger.save_redemption(Redemption(
            True, None, "T1", "YI-202", Op.SUMMARY, 2,
            batch_id="BY", entitlement_code="ENT-1"))
        got = ledger.entitlements("T1")
        self.assertEqual(got[0].op, Op.SUMMARY)
        self.assertEqual(got[0].qty, 2)

    def test_unknown_ticket_raises_keyerror(self):
        with self.assertRaises(KeyError):
            Ledger().ticket_view("NOPE")

    def test_persists_to_file(self):
        import tempfile, os
        path = tempfile.mktemp(suffix=".db")
        try:
            with Ledger(path) as ledger:
                ledger.save_application(application())
            with Ledger(path) as reopened:
                self.assertEqual(
                    reopened.load_application("T1").applicant, "cust")
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
