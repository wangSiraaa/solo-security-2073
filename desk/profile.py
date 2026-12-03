"""受理档机制（任务二选一之“可组合切换的受理档”方案）。

方案一“来源完整的逐行签认”未实现：它只能保留逐行旧单，无法把缺货的
正式摘要改报成屏阅；大票免费附的新检查项目的不足，也不能在没有客户
重新接受的前提下发出。本方案改由客户事先对若干受理档表达同意，缺货时
资配方只能在*客户同意过的档*内挑一个资源可行的分支，并且：

* 档内互斥权益不会同时落地；
* 老读头凭普通逐行标记无法兑换受理档分支（见 cabinet.ReaderKind）；
* 客户没同意任何档时返回 NO_CONSENTED_PROFILE，不做默认升级改报。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional, Protocol

from .model import DifferenceReport, Op


@dataclass(frozen=True)
class ResourceClaim:
    """分支对份额柜提出的资源承诺。

    ``replaces_op`` 指明该承诺替换基线中同产品的哪个操作（例如把缺货的
    正式摘要换成屏阅）；为 None 时按同操作替换。
    """

    item_no: str
    op: Op
    qty: int
    replaces_op: Optional[Op] = None


@dataclass(frozen=True)
class Branch:
    branch_id: str
    title: str
    claims: tuple[ResourceClaim, ...]


@dataclass(frozen=True)
class Profile:
    """一个受理档：缺货时允许切换到的候选分支集合。"""

    profile_id: str
    title: str
    branches: tuple[Branch, ...]


@dataclass(frozen=True)
class Consent:
    """客户对某张票、某个受理档的同意记录。"""

    ticket: str
    profile_id: str
    accepted: bool


class ResourceView(Protocol):
    """资配方查询份额柜资源可行性的接口（由 Cabinet 实现）。"""

    def has_available(self, item_no: str, op: Op, qty: int) -> bool: ...


@dataclass(frozen=True)
class Entitlement:
    """真正发出来的可交权益；来源必须能追到申请行或同意过的档分支。"""

    code: str
    ticket: str
    item_no: str
    op: Op
    qty: int
    source: str                 # "REQUEST_LINE" 或档分支 id
    requires_profile_reader: bool


@dataclass(frozen=True)
class AllocationResult:
    ok: bool
    reason: Optional[str]       # 失败分支稳定码
    profile_id: Optional[str]
    branch_id: Optional[str]
    entitlements: tuple[Entitlement, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class ContractLanding:
    """一份展示合同里每项选择实际落在哪个分支/是否被同意覆盖。"""

    item_no: str
    op: Op
    qty: int
    landed: bool
    reason: Optional[str]
    profile_id: Optional[str]
    branch_id: Optional[str]


def _new_code() -> str:
    return "ENT-" + uuid.uuid4().hex[:10].upper()


class Allocator:
    """资配方：差异通过后，在客户同意过的档内选资源可行的分支。"""

    def __init__(self, profiles: tuple[Profile, ...], resources: ResourceView):
        self._profiles = {p.profile_id: p for p in profiles}
        self._resources = resources

    def allocate(self, report: DifferenceReport,
                 consents: tuple[Consent, ...]) -> AllocationResult:
        if not report.passed:
            return AllocationResult(
                ok=False, reason="DIFFERENCE_REPORT_FAILED",
                profile_id=None, branch_id=None,
                detail="差异检查未通过，禁止发证；失败分支见报告 findings")

        # 基线计划：答复里通过校验的每一行直接发逐行权益（老读头可办）
        baseline_specs = tuple(
            (line.item_no, line.op, line.qty, "REQUEST_LINE", False)
            for line in report.reply_view
            if line.op is not None and line.qty is not None and line.item_no
        )
        candidates: list[tuple[Optional[str], Optional[str],
                                tuple[tuple, ...], str]] = [
            (None, None, baseline_specs, "逐行基线计划")
        ]

        accepted_profile_ids = {
            c.profile_id for c in consents
            if c.ticket == report.ticket and c.accepted and c.profile_id in self._profiles
        }
        for profile_id in sorted(accepted_profile_ids):
            profile = self._profiles[profile_id]
            for branch in profile.branches:
                specs = self._branch_specs(baseline_specs, branch)
                candidates.append((profile.profile_id, branch.branch_id,
                                   specs, f"{profile.title} / {branch.title}"))

        # 依次挑资源可行的计划；基线优先，避免无谓改报
        for profile_id, branch_id, specs, label in candidates:
            if all(self._resources.has_available(item_no, op, qty)
                   for item_no, op, qty, _src, _flag in specs):
                entitlements = tuple(
                    Entitlement(_new_code(), report.ticket, item_no, op, qty,
                                source=source, requires_profile_reader=flag)
                    for item_no, op, qty, source, flag in specs
                )
                return AllocationResult(
                    ok=True, reason=None, profile_id=profile_id,
                    branch_id=branch_id, entitlements=entitlements,
                    detail=f"采用{label}")

        return AllocationResult(
            ok=False,
            reason="NO_CONSENTED_PROFILE" if not accepted_profile_ids
            else "NO_FEASIBLE_BRANCH",
            profile_id=None, branch_id=None,
            detail=("客户未同意任何受理档，且逐行基线资源不足，"
                    "保持失败分支可追查，禁止默认升级"
                    if not accepted_profile_ids
                    else "客户同意的档内没有资源可行的分支"))

    @staticmethod
    def _branch_specs(
        baseline_specs: tuple[tuple, ...], branch: Branch
    ) -> tuple[tuple, ...]:
        """分支承诺替换基线中被声明替换的行，其余逐行权益保留。"""
        replaced = {
            (claim.item_no, claim.replaces_op or claim.op)
            for claim in branch.claims
        }
        kept = [spec for spec in baseline_specs
                if (spec[0], spec[1]) not in replaced]
        switched = [
            (claim.item_no, claim.op, claim.qty, branch.branch_id, True)
            for claim in branch.claims
        ]
        return tuple(kept + switched)

    def where_lands(self, ticket: str, displayed: tuple[ResourceClaim, ...],
                    consents: tuple[Consent, ...],
                    current: AllocationResult) -> tuple[ContractLanding, ...]:
        """查一份同时展示多项选择的合同，每项真正落在哪里。"""
        accepted = {c.profile_id for c in consents
                    if c.ticket == ticket and c.accepted}
        landings: list[ContractLanding] = []
        for claim in displayed:
            key = (claim.item_no, claim.op)
            base_match = [e for e in current.entitlements
                          if (e.item_no, e.op) == key
                          and not e.requires_profile_reader]
            if base_match:
                landings.append(ContractLanding(
                    claim.item_no, claim.op, claim.qty, True, None, None, None))
                continue

            covered = None
            for profile_id in sorted(accepted):
                profile = self._profiles.get(profile_id)
                if profile is None:
                    continue
                for branch in profile.branches:
                    if any((c.item_no, c.op) == key for c in branch.claims) \
                            and self._resources.has_available(
                                claim.item_no, claim.op, claim.qty):
                        covered = (profile_id, branch.branch_id)
            if covered:
                landings.append(ContractLanding(
                    claim.item_no, claim.op, claim.qty, True, None,
                    covered[0], covered[1]))
            else:
                landings.append(ContractLanding(
                    claim.item_no, claim.op, claim.qty, False,
                    "NOT_IN_CONSENTED_PROFILE", None, None))
        return tuple(landings)
