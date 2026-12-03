import unittest

from desk.cabinet import Cabinet, MaterialBatch, ReaderKind
from desk.catalog import Catalog
from desk.model import Op
from desk.profile import Entitlement


def cabinet(yi_stock=2, restricted=False, yi_seats=4):
    box = Cabinet(Catalog.demo_catalog(), frozenset({"briefing"}))
    box.add_batch(MaterialBatch("BJ", "JIA-101", 5))
    box.add_batch(MaterialBatch("BY", "YI-202", yi_stock))
    if restricted:
        box.add_batch(MaterialBatch("BSECRET", "YI-202", 3, restricted=True))
    box.configure_screen_seats("YI-202", yi_seats)
    box.configure_screen_seats("JIA-101", 4)
    return box


def ent(ticket, item, op, qty=1, profile=False, code=None):
    return Entitlement(code or f"ENT-{ticket}-{item}-{op.value}", ticket,
                       item, op, qty,
                       source="B-SCREEN" if profile else "REQUEST_LINE",
                       requires_profile_reader=profile)


class CabinetTest(unittest.TestCase):
    def test_summary_redeems_from_external_batch(self):
        box = cabinet()
        box.register_entitlements((ent("T1", "YI-202", Op.SUMMARY, 2),))
        result = box.redeem("T1", "cust", "YI-202", Op.SUMMARY,
                            ReaderKind.LEGACY_LINE_READER,
                            frozenset({"YI-202"}), frozenset())
        self.assertTrue(result.ok)
        self.assertEqual(result.batch_id, "BY")

    def test_verify_does_not_consume_stock(self):
        box = cabinet(yi_stock=0)
        box.register_entitlements((ent("T1", "YI-202", Op.VERIFY),))
        result = box.redeem("T1", "cust", "YI-202", Op.VERIFY,
                            ReaderKind.LEGACY_LINE_READER,
                            frozenset({"YI-202"}), frozenset())
        self.assertTrue(result.ok)

    def test_historical_ticket_entitlement_does_not_cross_over(self):
        box = cabinet()
        box.historical_entitlement("T-OLD",
                                   ent("T-OLD", "JIA-101", Op.DOWNLOAD))
        result = box.redeem("T-NEW", "cust", "JIA-101", Op.DOWNLOAD,
                            ReaderKind.LEGACY_LINE_READER,
                            frozenset({"JIA-101"}), frozenset())
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "NO_ENTITLEMENT")

    def test_swapped_application_stops_window(self):
        box = cabinet()
        box.register_entitlements((ent("T1", "YI-202", Op.SUMMARY, 2),))
        result = box.redeem("T1", "cust", "YI-202", Op.SUMMARY,
                            ReaderKind.LEGACY_LINE_READER,
                            frozenset({"JIA-101"}), frozenset())
        self.assertEqual(result.reason, "WINDOW_APPLICATION_MISMATCH")

    def test_restricted_exam_batch_never_redeemed(self):
        box = cabinet(yi_stock=0, restricted=True)
        box.register_entitlements((ent("T1", "YI-202", Op.SUMMARY, 2),))
        result = box.redeem("T1", "cust", "YI-202", Op.SUMMARY,
                            ReaderKind.LEGACY_LINE_READER,
                            frozenset({"YI-202"}), frozenset())
        self.assertEqual(result.reason, "RESTRICTED_EXAM_MATERIAL")

    def test_out_of_stock_is_distinct_from_restricted(self):
        box = cabinet(yi_stock=0, restricted=False)
        box.register_entitlements((ent("T1", "YI-202", Op.SUMMARY, 2),))
        result = box.redeem("T1", "cust", "YI-202", Op.SUMMARY,
                            ReaderKind.LEGACY_LINE_READER,
                            frozenset({"YI-202"}), frozenset())
        self.assertEqual(result.reason, "OUT_OF_STOCK")

    def test_one_time_category_blocks_second_ticket_claim(self):
        box = cabinet()
        box.register_entitlements((ent("T1", "YI-202", Op.SUMMARY, 2),
                                   ent("T2", "YI-202", Op.SUMMARY, 2,
                                       code="ENT-T2")))
        first = box.redeem("T1", "cust", "YI-202", Op.SUMMARY,
                           ReaderKind.LEGACY_LINE_READER,
                           frozenset({"YI-202"}), frozenset())
        second = box.redeem("T2", "cust", "YI-202", Op.SUMMARY,
                            ReaderKind.LEGACY_LINE_READER,
                            frozenset({"YI-202"}), frozenset())
        self.assertTrue(first.ok)
        self.assertEqual(second.reason, "ALREADY_CLAIMED")

    def test_same_entitlement_replay_is_idempotent(self):
        box = cabinet()
        box.register_entitlements((ent("T1", "YI-202", Op.SUMMARY, 2),))
        common = ("T1", "cust", "YI-202", Op.SUMMARY,
                  ReaderKind.LEGACY_LINE_READER,
                  frozenset({"YI-202"}), frozenset())
        first = box.redeem(*common)
        second = box.redeem(*common)
        self.assertTrue(first.ok and second.ok)
        self.assertFalse(first.replay)
        self.assertTrue(second.replay)
        self.assertEqual(first.batch_id, second.batch_id)

    def test_legacy_reader_cannot_redeem_profile_entitlement(self):
        box = cabinet(yi_stock=0)
        box.register_entitlements((ent("T1", "YI-202", Op.SCREEN, 2,
                                       profile=True),))
        result = box.redeem("T1", "cust", "YI-202", Op.SCREEN,
                            ReaderKind.LEGACY_LINE_READER,
                            frozenset({"YI-202"}),
                            frozenset({"YI-202"}))
        self.assertEqual(result.reason, "READER_CANNOT_READ_PROFILE")

    def test_profile_reader_redeems_screen_seat(self):
        box = cabinet(yi_stock=0)
        box.register_entitlements((ent("T1", "YI-202", Op.SCREEN, 2,
                                       profile=True),))
        result = box.redeem("T1", "cust", "YI-202", Op.SCREEN,
                            ReaderKind.PROFILE_READER,
                            frozenset({"YI-202"}),
                            frozenset({"YI-202"}))
        self.assertTrue(result.ok)
        self.assertEqual(result.batch_id, "SCREEN-SEAT")

    def test_profile_entitlement_without_consent_stops(self):
        box = cabinet(yi_stock=0)
        box.register_entitlements((ent("T1", "YI-202", Op.SCREEN, 2,
                                       profile=True),))
        result = box.redeem("T1", "cust", "YI-202", Op.SCREEN,
                            ReaderKind.PROFILE_READER,
                            frozenset({"YI-202"}), frozenset())
        self.assertEqual(result.reason, "WINDOW_APPLICATION_MISMATCH")

    def test_screen_seats_are_consumed(self):
        box = cabinet(yi_stock=0, yi_seats=1)
        box.register_entitlements((ent("T1", "YI-202", Op.SCREEN, 2,
                                       profile=True, code="ENT-S"),))
        result = box.redeem("T1", "cust", "YI-202", Op.SCREEN,
                            ReaderKind.PROFILE_READER,
                            frozenset({"YI-202"}),
                            frozenset({"YI-202"}))
        self.assertEqual(result.reason, "OUT_OF_SCREEN_SEAT")


if __name__ == "__main__":
    unittest.main()
