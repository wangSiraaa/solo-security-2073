"""SQLite 受理台账：原件与全部失败分支落库，可按票号回查。"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Optional

from .cabinet import Redemption
from .model import (
    Application,
    DifferenceReport,
    Reply,
    RequestLine,
    ApprovalLine,
)
from .profile import Consent, Entitlement

_SCHEMA = """
CREATE TABLE IF NOT EXISTS application (
    ticket TEXT PRIMARY KEY,
    applicant TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reply (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket TEXT NOT NULL,
    clerk TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS finding (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket TEXT NOT NULL,
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    line_no INTEGER,
    message TEXT NOT NULL,
    evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS consent (
    ticket TEXT NOT NULL,
    profile_id TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    PRIMARY KEY (ticket, profile_id)
);
CREATE TABLE IF NOT EXISTS entitlement (
    code TEXT PRIMARY KEY,
    ticket TEXT NOT NULL,
    item_no TEXT NOT NULL,
    op TEXT NOT NULL,
    qty INTEGER NOT NULL,
    source TEXT NOT NULL,
    requires_profile_reader INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS redemption (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entitlement_code TEXT NOT NULL,
    ticket TEXT NOT NULL,
    payload TEXT NOT NULL
);
"""


class Ledger:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(_SCHEMA)

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "Ledger":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ---- 写入 -------------------------------------------------------

    def save_application(self, application: Application) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO application(ticket, applicant, payload) "
            "VALUES (?,?,?)",
            (application.ticket, application.applicant,
             json.dumps(_application_dict(application), ensure_ascii=False)))
        self.db.commit()

    def save_reply(self, reply: Reply) -> None:
        self.db.execute(
            "INSERT INTO reply(ticket, clerk, payload) VALUES (?,?,?)",
            (reply.ticket, reply.clerk,
             json.dumps(_reply_dict(reply), ensure_ascii=False)))
        self.db.commit()

    def save_report(self, report: DifferenceReport) -> None:
        for finding in report.findings:
            self.db.execute(
                "INSERT INTO finding(ticket, code, severity, line_no, "
                "message, evidence) VALUES (?,?,?,?,?,?)",
                (finding.ticket, finding.code, finding.severity.value,
                 finding.line_no, finding.message,
                 json.dumps(finding.evidence, ensure_ascii=False)))
        self.db.commit()

    def save_consent(self, consent: Consent) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO consent(ticket, profile_id, accepted) "
            "VALUES (?,?,?)",
            (consent.ticket, consent.profile_id, int(consent.accepted)))
        self.db.commit()

    def save_entitlements(self, entitlements: tuple[Entitlement, ...]) -> None:
        for entitlement in entitlements:
            self.db.execute(
                "INSERT OR REPLACE INTO entitlement(code, ticket, item_no, "
                "op, qty, source, requires_profile_reader) "
                "VALUES (?,?,?,?,?,?,?)",
                (entitlement.code, entitlement.ticket, entitlement.item_no,
                 entitlement.op.value, entitlement.qty, entitlement.source,
                 int(entitlement.requires_profile_reader)))
        self.db.commit()

    def save_redemption(self, redemption: Redemption) -> None:
        self.db.execute(
            "INSERT INTO redemption(entitlement_code, ticket, payload) "
            "VALUES (?,?,?)",
            (redemption.entitlement_code or "", redemption.ticket,
             json.dumps(_redemption_dict(redemption), ensure_ascii=False)))
        self.db.commit()

    # ---- 回查 -------------------------------------------------------

    def load_application(self, ticket: str) -> Optional[Application]:
        row = self.db.execute(
            "SELECT payload FROM application WHERE ticket=?", (ticket,)
        ).fetchone()
        if row is None:
            return None
        return _application_from_json(json.loads(row["payload"]))

    def latest_reply(self, ticket: str) -> Optional[Reply]:
        row = self.db.execute(
            "SELECT payload FROM reply WHERE ticket=? ORDER BY id DESC LIMIT 1",
            (ticket,)).fetchone()
        if row is None:
            return None
        return _reply_from_json(json.loads(row["payload"]))

    def findings(self, ticket: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT code, severity, line_no, message, evidence FROM finding "
            "WHERE ticket=? ORDER BY id", (ticket,)).fetchall()
        return [
            {"code": r["code"], "severity": r["severity"],
             "line_no": r["line_no"], "message": r["message"],
             "evidence": json.loads(r["evidence"])}
            for r in rows
        ]

    def consents(self, ticket: str) -> tuple[Consent, ...]:
        rows = self.db.execute(
            "SELECT profile_id, accepted FROM consent WHERE ticket=?",
            (ticket,)).fetchall()
        return tuple(Consent(ticket, r["profile_id"], bool(r["accepted"]))
                     for r in rows)

    def entitlements(self, ticket: str) -> tuple[Entitlement, ...]:
        rows = self.db.execute(
            "SELECT code, item_no, op, qty, source, "
            "requires_profile_reader FROM entitlement WHERE ticket=?",
            (ticket,)).fetchall()
        from .model import Op
        return tuple(
            Entitlement(r["code"], ticket, r["item_no"], Op(r["op"]),
                        r["qty"], r["source"],
                        bool(r["requires_profile_reader"]))
            for r in rows)

    def ticket_view(self, ticket: str) -> dict[str, Any]:
        application = self.load_application(ticket)
        if application is None:
            raise KeyError(ticket)
        reply = self.latest_reply(ticket)
        return {
            "ticket": ticket,
            "applicant": application.applicant,
            "request": _application_dict(application)["lines"],
            "latest_reply": _reply_dict(reply) if reply else None,
            "findings": self.findings(ticket),
            "consents": [
                {"profile_id": c.profile_id, "accepted": c.accepted}
                for c in self.consents(ticket)],
            "entitlements": [
                {"code": e.code, "item_no": e.item_no, "op": e.op.value,
                 "qty": e.qty, "source": e.source,
                 "requires_profile_reader": e.requires_profile_reader}
                for e in self.entitlements(ticket)],
        }


# ---- JSON 序列化辅助 ----------------------------------------------------

def _line_dict(line: RequestLine | ApprovalLine) -> dict[str, Any]:
    return {"line_no": line.line_no, "item_no": line.item_no,
            "product_name": line.product_name, "op_expr": line.op_expr,
            "qty_expr": line.qty_expr}


def _application_dict(application: Application) -> dict[str, Any]:
    return {"ticket": application.ticket,
            "applicant": application.applicant,
            "lines": [_line_dict(line) for line in application.lines]}


def _reply_dict(reply: Reply) -> dict[str, Any]:
    return {"ticket": reply.ticket, "clerk": reply.clerk,
            "lines": [_line_dict(line) for line in reply.lines]}


def _redemption_dict(redemption: Redemption) -> dict[str, Any]:
    return {"ok": redemption.ok, "reason": redemption.reason,
            "ticket": redemption.ticket, "item_no": redemption.item_no,
            "op": redemption.op.value, "qty": redemption.qty,
            "batch_id": redemption.batch_id,
            "entitlement_code": redemption.entitlement_code,
            "replay": redemption.replay, "detail": redemption.detail}


def _request_from_json(data: dict[str, Any]) -> RequestLine:
    return RequestLine(data["line_no"], data.get("item_no"),
                       data["product_name"], data["op_expr"], data["qty_expr"])


def _approval_from_json(data: dict[str, Any]) -> ApprovalLine:
    return ApprovalLine(data["line_no"], data.get("item_no"),
                        data["product_name"], data["op_expr"],
                        data["qty_expr"])


def _application_from_json(data: dict[str, Any]) -> Application:
    return Application(data["ticket"], data["applicant"],
                       tuple(_request_from_json(line) for line in data["lines"]))


def _reply_from_json(data: dict[str, Any]) -> Reply:
    return Reply(data["ticket"], data["clerk"],
                 tuple(_approval_from_json(line) for line in data["lines"]))
