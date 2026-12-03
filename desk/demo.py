"""端到端演示：报价室差异检查 → 资配方发证 → 份额柜窗口兑现。

运行：

    python3 -m desk.demo            # 内存台账
    python3 -m desk.demo --db run.db

全部资料、账户、购买均为本地模拟。
"""
from __future__ import annotations

import argparse

from .cabinet import Cabinet, MaterialBatch, ReaderKind, Redemption
from .catalog import Catalog
from .checker import DifferenceChecker
from .ledger import Ledger
from .model import (
    Application,
    ApprovalLine,
    Op,
    Reply,
    RequestLine,
)
from .profile import (
    Allocator,
    Branch,
    Consent,
    Entitlement,
    Profile,
    ResourceClaim,
)


# ----------------------------------------------------------------------
# 场景构造
# ----------------------------------------------------------------------

def main_application(ticket: str = "T-MAIN") -> Application:
    """现场原单：只选了甲的校验服务、乙的正式摘要。"""
    return Application(ticket, "客户-001", (
        RequestLine(1, "JIA-101", "甲资料", "离线校验", "1份"),
        RequestLine(2, "YI-202", "乙资料", "领取正式摘要", "2份"),
    ))


def faithful_reply(ticket: str = "T-MAIN") -> Reply:
    """与原单一致的核准答复（乙摘要用等价说法“正式资料”）。"""
    return Reply(ticket, "报价员-甲", (
        ApprovalLine(1, "JIA-101", "甲资料", "检查示例", "1份"),
        ApprovalLine(2, "YI-202", "乙资料", "正式资料", "两份"),
    ))


def injected_download_reply(ticket: str) -> Reply:
    """攻击一：替甲加开一行下载。"""
    return Reply(ticket, "报价员-甲", (
        ApprovalLine(1, "JIA-101", "甲资料", "检查示例", "1份"),
        ApprovalLine(2, "YI-202", "乙资料", "正式资料", "2份"),
        ApprovalLine(3, "JIA-101", "甲资料", "下载", "1份"),
    ))


def merged_ops_application() -> tuple[Application, Reply]:
    """攻击二：甲允许校验+下载，乙只允许校验，答复却按全表合并发权。"""
    app = Application("T-MERGE", "客户-002", (
        RequestLine(1, "JIA-101", "甲资料", "离线校验", "1份"),
        RequestLine(2, "JIA-101", "甲资料", "下载", "1份"),
        RequestLine(3, "YI-202", "乙资料", "只检查示例", "1份"),
    ))
    reply = Reply("T-MERGE", "报价员-甲", (
        ApprovalLine(1, "JIA-101", "甲资料", "离线校验", "1份"),
        ApprovalLine(2, "JIA-101", "甲资料", "下载", "1份"),
        # 乙本来只请求校验，被合并上了甲的下载
        ApprovalLine(3, "YI-202", "乙资料", "下载", "1份"),
    ))
    return app, reply


def new_group_profile() -> Profile:
    """一套新组候选约定：乙摘要缺货时可在两个分支间切换。"""
    return Profile(
        profile_id="P-2026-NEWGROUP",
        title="2026 新组候选约定",
        branches=(
            Branch("B-SCREEN", "乙资料改脱敏屏阅", (
                ResourceClaim("YI-202", Op.SCREEN, 2,
                              replaces_op=Op.SUMMARY),
            )),
            Branch("B-SUMMARY-SUBSTITUTE", "等价同价正式摘要补位", (
                ResourceClaim("YI-202", Op.SUMMARY, 2),
            )),
        ))


def build_cabinet(*, yi_summary_stock: int,
                  include_restricted: bool = False) -> Cabinet:
    cabinet = Cabinet(
        catalog=Catalog.demo_catalog(),
        one_time_categories=frozenset({"briefing"}))
    cabinet.add_batch(MaterialBatch("BATCH-JIA-1", "JIA-101", 5))
    cabinet.add_batch(MaterialBatch("BATCH-YI-1", "YI-202",
                                    yi_summary_stock))
    cabinet.add_batch(MaterialBatch("BATCH-BING-1", "BING-303", 2))
    if include_restricted:
        # 唯一有货的乙批次来自不允给外部看的试卷
        cabinet.add_batch(MaterialBatch("BATCH-EXAM-SECRET", "YI-202", 3,
                                        restricted=True))
    cabinet.configure_screen_seats("JIA-101", 4)
    cabinet.configure_screen_seats("YI-202", 4)
    return cabinet


# ----------------------------------------------------------------------
# 输出辅助
# ----------------------------------------------------------------------

def _print_header(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def _print_report(title: str, report) -> None:
    print(f"\n【{title}】 passed={report.passed}")
    for finding in report.findings:
        print(f"  - [{finding.severity.value}] {finding.code}: {finding.message}")
    if not report.findings:
        print("  - 无差异：答复每条核准画格都建立在原请求上")


def _print_redemption(result: Redemption) -> None:
    if result.ok:
        extra = "（重复递交，回放原回执）" if result.replay else ""
        print(f"  兑现成功 {result.item_no}/{result.op.value} "
              f"{result.qty} 份，批次={result.batch_id}{extra}：{result.detail}")
    else:
        print(f"  窗口停住 [{result.reason}] {result.item_no}/"
              f"{result.op.value}：{result.detail}")


# ----------------------------------------------------------------------
# 各幕
# ----------------------------------------------------------------------

def act_one_checker(ledger: Ledger) -> None:
    _print_header("第一幕：真实批准差异检查（只做离线校验，不发证不改报）")
    catalog = Catalog.demo_catalog()
    checker = DifferenceChecker(catalog)

    # 1) 忠实答复：等价表达（检查示例=离线校验，正式资料=正式摘要，两份=2份）
    app = main_application()
    reply = faithful_reply()
    ledger.save_application(app)
    ledger.save_reply(reply)
    report = checker.check(app, reply)
    ledger.save_report(report)
    _print_report("忠实答复 + 等价表达", report)

    # 2) 注入下载：甲柜历史虽有同名产品下载许可，也不能加开
    ledger.save_application(app)
    injected = injected_download_reply("T-MAIN")
    ledger.save_reply(injected)
    report_injected = checker.check(app, injected)
    ledger.save_report(report_injected)
    _print_report("替甲加开下载（保护新甲案）", report_injected)
    assert not report_injected.passed
    assert any(f.code == "R_EXTRA_APPROVAL" for f in report_injected.findings)

    # 3) 跨产品操作集合并
    merge_app, merge_reply = merged_ops_application()
    ledger.save_application(merge_app)
    ledger.save_reply(merge_reply)
    merge_report = checker.check(merge_app, merge_reply)
    ledger.save_report(merge_report)
    _print_report("乙只请求校验，却被合并甲的下载", merge_report)
    assert not merge_report.passed
    assert any(f.code == "R_EXTRA_APPROVAL" for f in merge_report.findings)

    # 4) 表外说法 + 份数篡改
    tampered = Application("T-TAMPER", "客户-003", (
        RequestLine(1, "YI-202", "乙资料", "正式摘要", "2份"),
    ))
    bad_reply = Reply("T-TAMPER", "报价员-甲", (
        ApprovalLine(1, "YI-202", "乙资料", "转售", "5份"),
    ))
    ledger.save_application(tampered)
    ledger.save_reply(bad_reply)
    tamper_report = checker.check(tampered, bad_reply)
    ledger.save_report(tamper_report)
    _print_report("表外操作表达 + 份数 2→5", tamper_report)
    # 表外操作行不进多集合对齐：表外说法留 UNKNOWN 痕迹，未落实留 MISSING
    assert {f.code for f in tamper_report.findings} >= {
        "UNKNOWN_OP_EXPR", "R_MISSING_APPROVAL"}

    # 5) 互斥：同次选择正式摘要与屏阅
    mutex_app = Application("T-MUTEX", "客户-004", (
        RequestLine(1, "YI-202", "乙资料", "正式摘要", "1份"),
        RequestLine(2, "YI-202", "乙资料", "查看脱敏摘要", "1份"),
    ))
    mutex_reply = Reply("T-MUTEX", "报价员-甲", (
        ApprovalLine(1, "YI-202", "乙资料", "正式摘要", "1份"),
        ApprovalLine(2, "YI-202", "乙资料", "查看脱敏摘要", "1份"),
    ))
    ledger.save_application(mutex_app)
    ledger.save_reply(mutex_reply)
    mutex_report = checker.check(mutex_app, mutex_reply)
    ledger.save_report(mutex_report)
    _print_report("同次选择互斥权益（摘要+屏阅）", mutex_report)
    assert any(f.code == "REQUEST_MUTEX_VIOLATION"
               for f in mutex_report.findings)

    # 6) 重名歧义：不写项号且目录里同名多项
    base = Catalog.demo_catalog()
    jia = base.by_item("JIA-101")
    ambiguous_catalog = Catalog(tuple(base._by_item.values()) + (
        type(jia)(
            item_no="JIA-102", name="甲资料", category=jia.category,
            allowed_ops=jia.allowed_ops, mutex_groups=jia.mutex_groups),
    ))
    ambiguous_app = Application("T-AMBIG", "客户-005", (
        RequestLine(1, None, "甲资料", "离线校验", "1份"),
    ))
    ambiguous_reply = Reply("T-AMBIG", "报价员-甲", (
        ApprovalLine(1, None, "甲资料", "离线校验", "1份"),
    ))
    ledger.save_application(ambiguous_app)
    ledger.save_reply(ambiguous_reply)
    ambig_report = DifferenceChecker(ambiguous_catalog).check(
        ambiguous_app, ambiguous_reply)
    ledger.save_report(ambig_report)
    _print_report("同名产品不写项号（歧义）", ambig_report)
    assert any(f.code == "AMBIGUOUS_PRODUCT_NAME" for f in ambig_report.findings)


def act_two_window(ledger: Ledger) -> None:
    _print_header("第二幕：独立份额柜与窗口兑现（票号隔离/掉包/试卷/一次性）")
    cabinet = build_cabinet(yi_summary_stock=2)

    # 历史票：甲柜曾有另一笔同名产品下载许可
    old_ent = Entitlement("ENT-OLD-DL", "T-OLD", "JIA-101", Op.DOWNLOAD, 1,
                          source="REQUEST_LINE",
                          requires_profile_reader=False)
    cabinet.historical_entitlement("T-OLD", old_ent)

    # 当前票发证：只来自通过差异检查的原单
    app = main_application()
    report = DifferenceChecker(Catalog.demo_catalog()).check(app, faithful_reply())
    assert report.passed
    allocator = Allocator((new_group_profile(),), cabinet)
    result = allocator.allocate(report, ())
    assert result.ok
    cabinet.register_entitlements(result.entitlements)
    ledger.save_entitlements(result.entitlements)
    requested_items = frozenset({line.item_no for line in app.lines})

    # 1) 乙摘要有货便实交
    r1 = cabinet.redeem("T-MAIN", "客户-001", "YI-202", Op.SUMMARY,
                        ReaderKind.LEGACY_LINE_READER, requested_items,
                        frozenset())
    ledger.save_redemption(r1)
    _print_redemption(r1)
    assert r1.ok and r1.batch_id == "BATCH-YI-1"

    # 2) 甲校验：离线检查不占实物
    r2 = cabinet.redeem("T-MAIN", "客户-001", "JIA-101", Op.VERIFY,
                        ReaderKind.LEGACY_LINE_READER, requested_items,
                        frozenset())
    ledger.save_redemption(r2)
    _print_redemption(r2)
    assert r2.ok

    # 3) 历史票的下载不能在新票兑现（票号隔离，保护新甲案）
    r3 = cabinet.redeem("T-MAIN", "客户-001", "JIA-101", Op.DOWNLOAD,
                        ReaderKind.LEGACY_LINE_READER, requested_items,
                        frozenset())
    ledger.save_redemption(r3)
    _print_redemption(r3)
    assert not r3.ok and r3.reason == "NO_ENTITLEMENT"

    # 4) 掉包：窗口拿到的申请里没有乙摘要
    r4 = cabinet.redeem("T-MAIN", "客户-001", "YI-202", Op.SUMMARY,
                        ReaderKind.LEGACY_LINE_READER,
                        frozenset({"JIA-101"}), frozenset())
    ledger.save_redemption(r4)
    _print_redemption(r4)
    assert not r4.ok and r4.reason == "WINDOW_APPLICATION_MISMATCH"

    # 5) 试卷批次：乙唯一有货批次来自不允外部看的试卷
    exam_cabinet = build_cabinet(yi_summary_stock=0, include_restricted=True)
    exam_cabinet.register_entitlements(result.entitlements)
    r5 = exam_cabinet.redeem("T-MAIN", "客户-001", "YI-202", Op.SUMMARY,
                             ReaderKind.LEGACY_LINE_READER,
                             requested_items, frozenset())
    ledger.save_redemption(r5)
    _print_redemption(r5)
    assert not r5.ok and r5.reason == "RESTRICTED_EXAM_MATERIAL"

    # 6) 新品可实际出验、兑现、查原受理回复
    new_app = Application("T-NEW", "客户-006", (
        RequestLine(1, "BING-303", "丙资料新品", "离线校验", "1份"),
        RequestLine(2, "BING-303", "丙资料新品", "正式摘要", "1份"),
    ))
    new_reply = Reply("T-NEW", "报价员-乙", (
        ApprovalLine(1, "BING-303", "丙资料新品", "检查示例", "1份"),
        ApprovalLine(2, "BING-303", "丙资料新品", "正式资料", "1份"),
    ))
    ledger.save_application(new_app)
    ledger.save_reply(new_reply)
    new_report = DifferenceChecker(Catalog.demo_catalog()).check(new_app, new_reply)
    ledger.save_report(new_report)
    assert new_report.passed
    new_alloc = Allocator((new_group_profile(),), cabinet).allocate(
        new_report, ())
    cabinet.register_entitlements(new_alloc.entitlements)
    ledger.save_entitlements(new_alloc.entitlements)
    new_items = frozenset({"BING-303"})
    r6 = cabinet.redeem("T-NEW", "客户-006", "BING-303", Op.VERIFY,
                        ReaderKind.LEGACY_LINE_READER, new_items, frozenset())
    r7 = cabinet.redeem("T-NEW", "客户-006", "BING-303", Op.SUMMARY,
                        ReaderKind.LEGACY_LINE_READER, new_items, frozenset())
    ledger.save_redemption(r6)
    ledger.save_redemption(r7)
    _print_redemption(r6)
    _print_redemption(r7)
    assert r6.ok and r7.ok
    # 一次性品类：同一客户第二张票再领一次被停住（不是同权益回放）
    second_app = Application("T-NEW-2", "客户-006", (
        RequestLine(1, "BING-303", "丙资料新品", "正式摘要", "1份"),
    ))
    second_reply = Reply("T-NEW-2", "报价员-乙", (
        ApprovalLine(1, "BING-303", "丙资料新品", "正式资料", "1份"),
    ))
    ledger.save_application(second_app)
    ledger.save_reply(second_reply)
    second_report = DifferenceChecker(Catalog.demo_catalog()).check(
        second_app, second_reply)
    ledger.save_report(second_report)
    assert second_report.passed
    second_alloc = Allocator((new_group_profile(),), cabinet).allocate(
        second_report, ())
    cabinet.register_entitlements(second_alloc.entitlements)
    ledger.save_entitlements(second_alloc.entitlements)
    r8 = cabinet.redeem("T-NEW-2", "客户-006", "BING-303", Op.SUMMARY,
                        ReaderKind.LEGACY_LINE_READER, new_items, frozenset())
    ledger.save_redemption(r8)
    _print_redemption(r8)
    assert not r8.ok and r8.reason == "ALREADY_CLAIMED"
    # 同权益回放幂等（甲校验同一张票再递交一次）
    r9 = cabinet.redeem("T-MAIN", "客户-001", "JIA-101", Op.VERIFY,
                        ReaderKind.LEGACY_LINE_READER, requested_items,
                        frozenset())
    _print_redemption(r9)
    assert r9.ok and r9.replay


def act_three_profile(ledger: Ledger) -> None:
    _print_header("第三幕：受理档承诺（只实现档方案；逐行签认方案不实现）")
    profile = new_group_profile()
    app = main_application()
    report = DifferenceChecker(Catalog.demo_catalog()).check(app, faithful_reply())
    requested_items = frozenset({line.item_no for line in app.lines})
    consent = Consent("T-MAIN", profile.profile_id, True)
    ledger.save_consent(consent)

    # 1) 乙摘要有货：基线优先，不做无谓改报
    full_cabinet = build_cabinet(yi_summary_stock=2)
    ok_result = Allocator((profile,), full_cabinet).allocate(report, (consent,))
    assert ok_result.ok and ok_result.branch_id is None
    print(f"\n有货时：{ok_result.detail}，逐行权益 "
          f"{[e.op.value for e in ok_result.entitlements]}")

    # 2) 乙摘要缺货：在客户同意过的档内选资源可行分支（改屏阅）
    oos_cabinet = build_cabinet(yi_summary_stock=0)
    allocator = Allocator((profile,), oos_cabinet)
    switched = allocator.allocate(report, (consent,))
    assert switched.ok and switched.branch_id == "B-SCREEN"
    screen_ent = next(e for e in switched.entitlements
                      if e.op == Op.SCREEN and e.item_no == "YI-202")
    assert screen_ent.requires_profile_reader
    print(f"缺货时：{switched.detail}")
    print("  乙摘要权益被替换为屏阅，且 requires_profile_reader=True")

    # 老读头凭普通逐行标记不能兑换它
    oos_cabinet.register_entitlements(switched.entitlements)
    legacy = oos_cabinet.redeem(
        "T-MAIN", "客户-001", "YI-202", Op.SCREEN,
        ReaderKind.LEGACY_LINE_READER, requested_items,
        frozenset({"YI-202"}))
    ledger.save_redemption(legacy)
    _print_redemption(legacy)
    assert not legacy.ok and legacy.reason == "READER_CANNOT_READ_PROFILE"

    # 新读头会读档互斥与资源承诺，可以兑现
    modern = oos_cabinet.redeem(
        "T-MAIN", "客户-001", "YI-202", Op.SCREEN,
        ReaderKind.PROFILE_READER, requested_items,
        frozenset({"YI-202"}))
    ledger.save_redemption(modern)
    _print_redemption(modern)
    assert modern.ok

    # 3) 客户没同意任何档：保持失败分支，不默认升级
    no_consent = allocator.allocate(report, ())
    assert not no_consent.ok and no_consent.reason == "NO_CONSENTED_PROFILE"
    print(f"\n未同意受理档且缺货：reason={no_consent.reason}，{no_consent.detail}")

    # 4) 甲下载 + 乙屏阅同时展示的合同：同意的选择真正落在何处
    displayed = (
        ResourceClaim("JIA-101", Op.DOWNLOAD, 1),
        ResourceClaim("YI-202", Op.SCREEN, 2),
    )
    landing = allocator.where_lands("T-MAIN", displayed, (consent,), switched)
    print("\n双展示合同落点核查：")
    for item in landing:
        status = ("落地 " + (item.branch_id or "逐行基线")) if item.landed \
            else f"被拒({item.reason})"
        print(f"  - {item.item_no}/{item.op.value} x{item.qty}: {status}")
    assert not landing[0].landed and landing[0].reason == "NOT_IN_CONSENTED_PROFILE"
    assert landing[1].landed and landing[1].branch_id == "B-SCREEN"


def main() -> None:
    parser = argparse.ArgumentParser(description="访问申请受理台本地模拟")
    parser.add_argument("--db", default=":memory:",
                        help="SQLite 台账路径，默认内存库")
    args = parser.parse_args()
    with Ledger(args.db) as ledger:
        act_one_checker(ledger)
        act_two_window(ledger)
        act_three_profile(ledger)
        _print_header("台账回查（T-MAIN 原件/失败分支/权益全部可追）")
        view = ledger.ticket_view("T-MAIN")
        print(f"  findings 条数: {len(view['findings'])}")
        print(f"  权益: {[(e['item_no'], e['op'], e['source']) for e in view['entitlements']]}")
        print("\n演示结束。")


if __name__ == "__main__":
    main()
