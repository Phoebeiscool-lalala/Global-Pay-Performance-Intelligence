"""Local evidence-first prototype for Global Pay & Performance Decision Intelligence.

No external research, LLM, scheduler, or authentication is implied by this server.
Bind only to loopback until those production controls exist.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from database import MARKETS, TOPICS, create_schema, rows, seed
from models import ClaimType, EvidenceItem, ScenarioContext, Source
from services.scenario_engine import build_options, build_requirements
from services.vendor_fit_engine import match_vendor

logger = logging.getLogger("gpi")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("GPI_DB_PATH", ROOT / "intelligence.sqlite3"))
STATIC = ROOT
V2_DATA_PATH = ROOT / "data" / "v2-demo.json"
CAPABILITIES = [
    "Payroll Processing", "Payroll Outsourcing", "Tax", "Statutory Reporting",
    "Compensation Consulting", "Salary Benchmark", "Incentive Design",
    "Performance Management", "Commission Management", "API Integration",
    "Local Team", "Managed Service", "Off-cycle Payroll",
]


@contextmanager
def db():
    # A 10s busy timeout plus WAL mode keeps the threaded dev server from
    # failing with "database is locked" on concurrent reads/writes.
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=10000")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        create_schema(connection)
        seed(connection)


def confidence_for(connection: sqlite3.Connection, practice_id: int) -> tuple[int, str]:
    items = rows(connection.execute("SELECT * FROM evidence WHERE practice_id=?", (practice_id,)))
    # Tier 4 vendor material and Tier 5 UGC cannot establish a market practice.
    supporting = [e for e in items if e["stance"] == "supports" and e["tier"] <= 3]
    contradicting = [e for e in items if e["stance"] == "contradicts" and e["tier"] <= 3]
    independent = {e["domain"] for e in supporting}
    if not items:
        return 0, "Research candidate"
    if contradicting:
        return min(59, 15 + 12 * len(independent)), "Conflicting"
    if not supporting:
        return 0, "Insufficient evidence"
    # Transparent provisional score; never call a single source independently verified.
    source_quality = 30 if any(e["tier"] <= 2 for e in supporting) else 18
    source_count = 25 if len(independent) >= 2 else 8
    consistency = 20 if len(independent) >= 2 else 5
    dated = [e["published_on"] for e in supporting if e["published_on"]]
    age = max((date.today() - date.fromisoformat(day)).days for day in dated) if dated else None
    freshness = 15 if age is not None and age <= 180 else 8 if age is not None and age <= 365 else 0
    specificity = 10 if any(e["population"] != "General" for e in supporting) else 5
    score = source_quality + source_count + consistency + freshness + specificity
    if len(independent) < 2:
        return min(score, 59), "Insufficient evidence"
    return score, "Verified" if score >= 60 else "Needs review"


def practice_list(connection: sqlite3.Connection, market: str = "", domain: str = "") -> list[dict]:
    sql = """SELECT p.*, (SELECT COUNT(*) FROM evidence e WHERE e.practice_id=p.id) AS evidence_count
             FROM practices p WHERE (?='' OR p.market=?) AND (?='' OR p.domain=?)
             ORDER BY p.market,p.id"""
    return rows(connection.execute(sql, (market, market, domain, domain)))


def overview(connection: sqlite3.Connection) -> dict:
    practices = practice_list(connection)
    return {
        "markets": [dict(row) for row in connection.execute("SELECT * FROM markets")],
        "total": len(practices),
        "verified": sum(p["status"] == "Verified" for p in practices),
        "review": sum(p["status"] in ("Insufficient evidence", "Needs review", "Conflicting") for p in practices),
        "sources": connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0],
        "vendors": connection.execute("SELECT COUNT(*) FROM vendors").fetchone()[0],
        "refreshed": datetime.now(UTC).date().isoformat(),
    }


def data_readiness(connection: sqlite3.Connection) -> dict:
    total = connection.execute("SELECT COUNT(*) FROM practices").fetchone()[0]
    evidence_backed = connection.execute(
        "SELECT COUNT(*) FROM practices WHERE status IN ('Verified','Ready to publish','Needs review','Conflicting')"
    ).fetchone()[0]
    traceable = connection.execute(
        "SELECT COUNT(DISTINCT practice_id) FROM evidence WHERE url<>''"
    ).fetchone()[0]
    multi_source = connection.execute("""
        SELECT COUNT(*) FROM (
          SELECT practice_id FROM evidence WHERE tier<=3 GROUP BY practice_id
          HAVING COUNT(DISTINCT domain)>=2
        )
    """).fetchone()[0]
    vendors_by_market = {row[0]: row[1] for row in connection.execute(
        "SELECT market,COUNT(DISTINCT vendor_id) FROM vendor_capabilities GROUP BY market")}
    gates = {
        "practice_coverage": {"value": evidence_backed / total if total else 0, "target": 0.80},
        "traceability": {"value": traceable / total if total else 0, "target": 0.90},
        "multi_source_validation": {"value": multi_source / total if total else 0, "target": 0.70},
        "vendor_coverage": {"value": min(vendors_by_market.get(code, 0) for code, _, _ in MARKETS), "target": 5},
    }
    return {"ready_for_automated_phase2": all(item["value"] >= item["target"] for item in gates.values()),
            "gates": gates, "unknown_discipline": "Missing values remain Unknown; no AI imputation."}


def v2_demo_data() -> dict:
    return json.loads(V2_DATA_PATH.read_text(encoding="utf-8"))


def v2_graph(data: dict) -> dict:
    """Convert the V2 demo JSON evidence graph into assessable EvidenceItems."""
    sources = {item["id"]: Source(
        id=item["id"], name=item["name"], source_type=item["sourceType"],
        authority_level=item["authorityLevel"], is_first_party=item["isFirstParty"],
        is_independent=item["isIndependent"], commercial_interest=item["commercialInterest"],
        url=item["url"], published_date=item.get("publishedDate"),
        effective_date=item.get("effectiveDate"), last_verified=item.get("lastVerified"),
    ) for item in data["sources"]}
    claims: dict[str, list[EvidenceItem]] = {}
    for claim in data["claims"]:
        claim_type = ClaimType(claim["claimType"])
        items = []
        for evidence in claim.get("evidence", []):
            source = sources.get(evidence["sourceId"])
            if not source:
                continue
            items.append(EvidenceItem(evidence["sourceId"], source, claim_type, evidence["stance"],
                                      evidence.get("directness", 0), evidence.get("coverage", 0),
                                      evidence.get("excerpt", "")))
        claims[claim["id"]] = items
    return claims


def japan_retail_demo() -> dict:
    data = v2_demo_data()
    context = ScenarioContext(
        country="JP", employee_count=300, industry="Retail", payroll_frequency="Monthly",
        payroll_complexity="Medium", commission_required=True, local_hr_capacity=2,
        outsourcing_preference="Preferred", reporting_requirement="Local statutory + regional",
        integration_requirement="HRIS + Finance", compliance_complexity="High",
    )
    requirements = build_requirements(context)
    claims_by_id = v2_graph(data)
    vendor_results = [
        {"vendor": vendor["name"],
         "requirements": [asdict(item) for item in match_vendor(requirements, vendor, claims_by_id)]}
        for vendor in data["vendors"]
    ]
    return {
        "context": asdict(context),
        "practices": [item for item in data["practices"] if item["country"] == context.country],
        "regulations": [item for item in data["regulations"] if item["country"] == context.country],
        "requirements": [asdict(item) for item in requirements],
        "options": build_options(context, requirements),
        "vendor_fit": vendor_results,
        "guardrails": [
            "No vendor ranking or total score.",
            "Unknown remains Unknown when evidence is missing.",
            "Decision support only; human review is required.",
        ],
    }


def validate_url(value: str) -> tuple[str, str]:
    parsed = urlparse(value)
    if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("请输入公开的 http(s) 来源链接")
    hostname = parsed.hostname.lower()
    if hostname in ("localhost", "127.0.0.1", "::1") or hostname.endswith(".local"):
        raise ValueError("不接受本地地址")
    return value, hostname.removeprefix("www.")


class Handler(BaseHTTPRequestHandler):
    server_version = "GPIDecisionPrototype/0.2"

    def end_headers(self) -> None:
        # Defence-in-depth for the local UI: no framing, no MIME sniffing,
        # no third-party scripts/fonts, and no inline script execution.
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        super().end_headers()

    def send_json(self, value: object, status: int = 200) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path, query = parsed.path, parse_qs(parsed.query)
        try:
            with db() as connection:
                if path == "/api/overview":
                    return self.send_json(overview(connection))
                if path == "/api/phase2/readiness":
                    return self.send_json(data_readiness(connection))
                if path == "/api/phase2/schema":
                    return self.send_json({"objects": [
                        "CompanyArchetype", "RegionalPattern", "DesignPattern", "ContextProfile", "Scenario",
                        "RequirementProfile", "VendorFitRecord", "RFIQuestion", "MarketSignal", "PracticeEvolution"
                    ], "guardrail": "Decision support only; final HR decisions remain human-owned."})
                if path == "/api/v2/schema":
                    return self.send_json({
                        "chain": ["Source", "Claim", "Fact", "Practice", "OperationalRequirement",
                                  "VendorCapability", "Scenario", "DecisionInsight"],
                        "evidence_status": ["VERIFIED", "SUPPORTED", "CONFLICTING", "INSUFFICIENT", "STALE"],
                        "fit_status": ["FIT", "PARTIAL_FIT", "GAP", "UNKNOWN"],
                        "source_reliability": "Source Authority × Claim Type × Independence × Commercial Interest",
                    })
                if path == "/api/v2/demo/japan-retail":
                    return self.send_json(japan_retail_demo())
                if path == "/api/practices":
                    return self.send_json(practice_list(connection, query.get("market", [""])[0], query.get("domain", [""])[0]))
                if re.fullmatch(r"/api/practices/\d+", path):
                    identifier = int(path.rsplit("/", 1)[1])
                    item = connection.execute("SELECT * FROM practices WHERE id=?", (identifier,)).fetchone()
                    if not item:
                        return self.send_json({"error": "记录不存在"}, 404)
                    result = dict(item)
                    result["evidence"] = rows(connection.execute(
                        "SELECT * FROM evidence WHERE practice_id=? ORDER BY checked_on DESC,id DESC", (identifier,)))
                    result["history"] = rows(connection.execute(
                        "SELECT * FROM claim_history WHERE practice_id=? ORDER BY id DESC", (identifier,)))
                    return self.send_json(result)
                if path == "/api/compare":
                    codes = [c for c in query.get("markets", ["JP,KR"])[0].split(",") if c in {m[0] for m in MARKETS}]
                    records = practice_list(connection)
                    return self.send_json({"markets": codes[:4], "rows": [
                        {"domain": domain, "category": category,
                         "cells": {market: next((p for p in records if p["market"] == market and
                          p["domain"] == domain and p["category"] == category), None) for market in codes[:4]}}
                        for domain, category, _ in TOPICS]})
                if path == "/api/vendors":
                    vendors = rows(connection.execute("SELECT * FROM vendors ORDER BY name"))
                    for vendor in vendors:
                        vendor["capabilities"] = rows(connection.execute(
                            "SELECT market,capability,status,source_url,checked_on FROM vendor_capabilities WHERE vendor_id=?",
                            (vendor["id"],)))
                    return self.send_json(vendors)
                if path == "/api/changes":
                    return self.send_json(rows(connection.execute("""
                        SELECT h.*,p.market,p.domain,p.category FROM claim_history h
                        JOIN practices p ON p.id=h.practice_id ORDER BY h.id DESC LIMIT 50""")))
                if path == "/api/ask":
                    term = query.get("q", [""])[0].strip()[:100]
                    verified = [p for p in practice_list(connection) if p["status"] == "Verified"]
                    matched = [p for p in verified if term and any(
                        token.casefold() in " ".join([p["claim"], p["category"], p["market"]]).casefold()
                        for token in term.split() if len(token) > 1)][:5]
                    return self.send_json({"query": term, "results": matched,
                        "message": "仅检索已核验的内部情报；当前没有足够证据回答。" if not matched else
                                   "以下是已核验记录，请展开查看原始证据与适用范围。"})
            if path == "/" or path.startswith(("/index.html", "/app.js", "/styles.css", "/data/", "/engines/")):
                name = "index.html" if path == "/" else path.lstrip("/")
                target = (STATIC / name).resolve()
                if STATIC.resolve() not in target.parents and target != STATIC.resolve():
                    return self.send_json({"error": "Not found"}, 404)
                if not target.is_file() or target.suffix not in {".html", ".css", ".js", ".json"}:
                    return self.send_json({"error": "Not found"}, 404)
                content = target.read_bytes()
                mime = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json"}[target.suffix]
                self.send_response(200)
                self.send_header("Content-Type", mime + "; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                return self.wfile.write(content)
            self.send_json({"error": "Not found"}, 404)
        except Exception:
            logger.exception("Unhandled error in GET %s", self.path)
            self.send_json({"error": "服务器内部错误，请查看服务端日志。"}, 500)

    def do_POST(self) -> None:
        origin = self.headers.get("Origin", "")
        if origin and origin != f"http://{self.headers.get('Host')}":
            return self.send_json({"error": "Origin not allowed"}, 403)
        if self.headers.get("Content-Type", "").split(";", 1)[0] != "application/json":
            return self.send_json({"error": "JSON required"}, 415)
        length = int(self.headers.get("Content-Length", "0"))
        if length > 65536 or length <= 0:
            return self.send_json({"error": "Invalid request size"}, 413)
        try:
            payload = json.loads(self.rfile.read(length))
            with db() as connection:
                if self.path == "/api/evidence":
                    practice_id = int(payload.get("practice_id", 0))
                    record = connection.execute("SELECT * FROM practices WHERE id=?", (practice_id,)).fetchone()
                    if not record:
                        return self.send_json({"error": "记录不存在"}, 404)
                    url, domain = validate_url(str(payload.get("url", "")).strip())
                    tier = int(payload.get("tier", 0))
                    stance = payload.get("stance")
                    if tier not in range(1, 6) or stance not in ("supports", "contradicts", "context"):
                        raise ValueError("来源层级或证据方向无效")
                    name = str(payload.get("source_name", "")).strip()[:120]
                    excerpt = str(payload.get("excerpt", "")).strip()[:2000]
                    if not name or len(excerpt) < 15:
                        raise ValueError("请填写来源名称及至少 15 字的原文摘录")
                    published = str(payload.get("published_on", "")).strip() or None
                    if published and date.fromisoformat(published) > date.today():
                        raise ValueError("发布日期不能晚于今天")
                    connection.execute("""INSERT INTO evidence(practice_id,source_name,url,domain,tier,stance,
                        excerpt,published_on,checked_on,population) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (practice_id, name, url, domain, tier, stance, excerpt, published,
                         date.today().isoformat(), str(payload.get("population", "General"))[:80]))
                    score, status = confidence_for(connection, practice_id)
                    if status == "Verified" and not record["claim"]:
                        status = "Ready to publish"
                    connection.execute("UPDATE practices SET confidence=?,status=?,last_verified=? WHERE id=?",
                                       (score, status, date.today().isoformat(), practice_id))
                    return self.send_json({"confidence": score, "status": status}, 201)
                if self.path == "/api/vendors":
                    name = str(payload.get("name", "")).strip()[:120]
                    if not name:
                        raise ValueError("供应商名称不能为空")
                    website = str(payload.get("website", "")).strip()
                    if website:
                        validate_url(website)
                    cursor = connection.execute("INSERT INTO vendors(name,hq,website,notes) VALUES (?,?,?,?)",
                        (name, str(payload.get("hq", ""))[:80], website, str(payload.get("notes", ""))[:500]))
                    return self.send_json({"id": cursor.lastrowid}, 201)
                if self.path == "/api/vendor-capability":
                    vendor_id = int(payload.get("vendor_id", 0))
                    market, capability, status = (payload.get(k) for k in ("market", "capability", "status"))
                    if not connection.execute("SELECT 1 FROM vendors WHERE id=?", (vendor_id,)).fetchone():
                        raise ValueError("供应商不存在")
                    if market not in {m[0] for m in MARKETS} or capability not in CAPABILITIES or status not in (
                        "Confirmed", "Vendor Claimed", "Third-party Confirmed", "Unknown", "Conflicting"):
                        raise ValueError("市场、能力或状态无效")
                    source_url = str(payload.get("source_url", "")).strip()
                    if status != "Unknown" and not source_url:
                        raise ValueError("非 Unknown 状态必须提供来源")
                    if source_url:
                        validate_url(source_url)
                    connection.execute("""INSERT INTO vendor_capabilities VALUES (?,?,?,?,?,?)
                        ON CONFLICT(vendor_id,market,capability) DO UPDATE SET
                        status=excluded.status,source_url=excluded.source_url,checked_on=excluded.checked_on""",
                        (vendor_id, market, capability, status, source_url, date.today().isoformat()))
                    return self.send_json({"ok": True}, 201)
                if self.path == "/api/practice-claim":
                    practice_id = int(payload.get("practice_id", 0))
                    item = connection.execute("SELECT * FROM practices WHERE id=?", (practice_id,)).fetchone()
                    if not item:
                        return self.send_json({"error": "记录不存在"}, 404)
                    claim = str(payload.get("claim", "")).strip()[:1000]
                    reason = str(payload.get("reason", "")).strip()[:300]
                    if not claim or not reason:
                        raise ValueError("请填写结论及变更原因")
                    score, status = confidence_for(connection, practice_id)
                    if status != "Verified":
                        raise ValueError("需要至少两个独立来源且达到可信度阈值，才能发布结论")
                    connection.execute("""INSERT INTO claim_history(practice_id,old_claim,new_claim,
                        old_confidence,new_confidence,reason) VALUES (?,?,?,?,?,?)""",
                        (practice_id, item["claim"], claim, item["confidence"], score, reason))
                    connection.execute("UPDATE practices SET claim=?,status=?,confidence=?,last_verified=? WHERE id=?",
                        (claim, status, score, date.today().isoformat(), practice_id))
                    return self.send_json({"ok": True}, 201)
            return self.send_json({"error": "Not found"}, 404)
        except (ValueError, KeyError, sqlite3.IntegrityError, json.JSONDecodeError) as exc:
            return self.send_json({"error": str(exc)}, 400)
        except Exception:
            logger.exception("Unhandled error in POST %s", self.path)
            return self.send_json({"error": "服务器内部错误，请查看服务端日志。"}, 500)


def main() -> None:
    initialize()
    port = int(os.environ.get("PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    logger.info("Global Pay Intelligence: http://127.0.0.1:%s", port)
    server.serve_forever()


if __name__ == "__main__":
    main()
