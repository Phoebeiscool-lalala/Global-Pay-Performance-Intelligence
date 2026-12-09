"""SQLite persistence for the GPI prototype: schema, seed data, and row helpers.

Kept separate from the HTTP layer so the schema can be versioned and tested
without importing the web server.
"""

from __future__ import annotations

import sqlite3

MARKETS = [
    ("JP", "日本", "Japan"),
    ("KR", "韩国", "South Korea"),
    ("HK", "中国香港", "Hong Kong"),
    ("TW", "中国台湾", "Taiwan"),
]
TOPICS = [
    ("Pay", "薪酬结构", "固定薪酬、津贴与可变薪酬如何构成？"),
    ("Pay", "薪酬调整", "调薪频率、时点及绩效关联如何体现？"),
    ("Pay", "浮动奖金", "奖金资格、目标与支付频率如何设定？"),
    ("Pay", "销售激励", "佣金门槛、加速器与离职处理如何设计？"),
    ("Performance", "绩效周期", "绩效回顾周期与持续反馈如何运作？"),
    ("Performance", "目标设定", "KPI、OKR 和团队目标如何组合？"),
    ("Performance", "评价与校准", "评分方法与跨团队校准如何实施？"),
    ("Pay for Performance", "绩效与回报", "绩效如何影响调薪、奖金与晋升？"),
]

SCHEMA = """

        CREATE TABLE IF NOT EXISTS markets (
            code TEXT PRIMARY KEY, name_zh TEXT NOT NULL, name_en TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS practices (
            id INTEGER PRIMARY KEY, market TEXT NOT NULL REFERENCES markets(code),
            domain TEXT NOT NULL, category TEXT NOT NULL, question TEXT NOT NULL,
            claim TEXT NOT NULL DEFAULT '', population TEXT NOT NULL DEFAULT 'General',
            industry TEXT NOT NULL DEFAULT 'All', company_size TEXT NOT NULL DEFAULT 'Unknown',
            prevalence TEXT NOT NULL DEFAULT 'Unknown', status TEXT NOT NULL DEFAULT 'Research candidate',
            confidence INTEGER NOT NULL DEFAULT 0, last_verified TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(market, domain, category, population, industry)
        );
        CREATE TABLE IF NOT EXISTS evidence (
            id INTEGER PRIMARY KEY, practice_id INTEGER NOT NULL REFERENCES practices(id),
            source_name TEXT NOT NULL, url TEXT NOT NULL, domain TEXT NOT NULL,
            tier INTEGER NOT NULL CHECK(tier BETWEEN 1 AND 5),
            stance TEXT NOT NULL CHECK(stance IN ('supports','contradicts','context')),
            excerpt TEXT NOT NULL, published_on TEXT, checked_on TEXT NOT NULL,
            population TEXT NOT NULL DEFAULT 'General',
            UNIQUE(practice_id, url)
        );
        CREATE TABLE IF NOT EXISTS vendors (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, hq TEXT NOT NULL DEFAULT '',
            website TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS vendor_capabilities (
            vendor_id INTEGER NOT NULL REFERENCES vendors(id), market TEXT NOT NULL REFERENCES markets(code),
            capability TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN
                ('Confirmed','Vendor Claimed','Third-party Confirmed','Unknown','Conflicting')),
            source_url TEXT NOT NULL DEFAULT '', checked_on TEXT,
            PRIMARY KEY(vendor_id, market, capability)
        );
        CREATE TABLE IF NOT EXISTS claim_history (
            id INTEGER PRIMARY KEY, practice_id INTEGER NOT NULL REFERENCES practices(id),
            old_claim TEXT NOT NULL, new_claim TEXT NOT NULL,
            old_confidence INTEGER NOT NULL, new_confidence INTEGER NOT NULL,
            reason TEXT NOT NULL, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS company_archetypes (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
            company_origin TEXT NOT NULL DEFAULT 'Unknown', company_size TEXT NOT NULL DEFAULT 'Unknown',
            industry TEXT NOT NULL DEFAULT 'Unknown', workforce TEXT NOT NULL DEFAULT 'Unknown',
            operating_model TEXT NOT NULL DEFAULT 'Unknown', evidence_context TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS regional_patterns (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, domain TEXT NOT NULL,
            scope TEXT NOT NULL, observed_components TEXT NOT NULL DEFAULT '[]',
            markets_observed TEXT NOT NULL DEFAULT '[]', archetypes_observed TEXT NOT NULL DEFAULT '[]',
            counter_evidence TEXT NOT NULL DEFAULT '', limitations TEXT NOT NULL DEFAULT '',
            confidence TEXT NOT NULL CHECK(confidence IN ('High','Medium','Low')),
            status TEXT NOT NULL CHECK(status IN ('Emerging','Established','Weakening','Conflicting')),
            first_detected TEXT NOT NULL, last_verified TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS regional_pattern_claims (
            pattern_id INTEGER NOT NULL REFERENCES regional_patterns(id),
            practice_id INTEGER NOT NULL REFERENCES practices(id), relation TEXT NOT NULL
                CHECK(relation IN ('supports','contradicts','context')),
            PRIMARY KEY(pattern_id, practice_id, relation)
        );
        CREATE TABLE IF NOT EXISTS design_patterns (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, pattern_type TEXT NOT NULL,
            structure TEXT NOT NULL, observed_markets TEXT NOT NULL DEFAULT '[]',
            observed_archetypes TEXT NOT NULL DEFAULT '[]', potential_advantages TEXT NOT NULL DEFAULT '[]',
            trade_offs TEXT NOT NULL DEFAULT '[]', operational_complexity TEXT NOT NULL,
            limitations TEXT NOT NULL DEFAULT '', evidence_refs TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS context_profiles (
            id INTEGER PRIMARY KEY, country TEXT NOT NULL, industry TEXT NOT NULL DEFAULT 'Unknown',
            employee_scale TEXT NOT NULL DEFAULT 'Unknown', workforce TEXT NOT NULL DEFAULT 'Unknown',
            current_model TEXT NOT NULL DEFAULT '', pain_point TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS scenarios (
            id INTEGER PRIMARY KEY, context_id INTEGER NOT NULL REFERENCES context_profiles(id),
            name TEXT NOT NULL, design_structure TEXT NOT NULL, evidence_refs TEXT NOT NULL DEFAULT '[]',
            assumptions TEXT NOT NULL DEFAULT '[]', operational_complexity TEXT NOT NULL,
            cost_volatility TEXT NOT NULL, explainability TEXT NOT NULL,
            administration_impact TEXT NOT NULL, trade_offs TEXT NOT NULL DEFAULT '[]',
            evidence_gaps TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS requirement_profiles (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, markets TEXT NOT NULL DEFAULT '[]',
            employee_scale TEXT NOT NULL DEFAULT 'Unknown', industry TEXT NOT NULL DEFAULT 'Unknown',
            workforce TEXT NOT NULL DEFAULT 'Unknown', capabilities TEXT NOT NULL DEFAULT '[]',
            implementation_requirement TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS vendor_fit_records (
            requirement_id INTEGER NOT NULL REFERENCES requirement_profiles(id),
            vendor_id INTEGER NOT NULL REFERENCES vendors(id), capability TEXT NOT NULL,
            coverage_status TEXT NOT NULL CHECK(coverage_status IN
                ('Confirmed Coverage','Partial Coverage','Unknown','Capability Gap','Evidence Gap')),
            evidence_url TEXT NOT NULL DEFAULT '', rationale TEXT NOT NULL DEFAULT '', checked_on TEXT,
            PRIMARY KEY(requirement_id, vendor_id, capability)
        );
        CREATE TABLE IF NOT EXISTS rfi_questions (
            id INTEGER PRIMARY KEY, requirement_id INTEGER NOT NULL REFERENCES requirement_profiles(id),
            vendor_id INTEGER REFERENCES vendors(id), section TEXT NOT NULL, question TEXT NOT NULL,
            source_gap TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Draft'
        );
        CREATE TABLE IF NOT EXISTS market_signals (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, signal_type TEXT NOT NULL,
            markets_mentioned TEXT NOT NULL DEFAULT '[]', first_detected TEXT NOT NULL,
            signal_strength TEXT NOT NULL CHECK(signal_strength IN ('Weak','Building','Established')),
            direction TEXT NOT NULL CHECK(direction IN ('Increasing','Stable','Weakening','Mixed')),
            confidence TEXT NOT NULL CHECK(confidence IN ('High','Medium','Low')),
            why_it_matters TEXT NOT NULL, last_verified TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS signal_evidence (
            signal_id INTEGER NOT NULL REFERENCES market_signals(id),
            evidence_id INTEGER NOT NULL REFERENCES evidence(id), relation TEXT NOT NULL
                CHECK(relation IN ('supports','counter')),
            PRIMARY KEY(signal_id, evidence_id, relation)
        );
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS regions (
            id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS countries (
            code TEXT PRIMARY KEY REFERENCES markets(code), region_id TEXT NOT NULL REFERENCES regions(id),
            name TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sources (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, source_type TEXT NOT NULL,
            authority_level INTEGER NOT NULL CHECK(authority_level BETWEEN 0 AND 5),
            is_first_party INTEGER NOT NULL DEFAULT 0, is_independent INTEGER NOT NULL DEFAULT 0,
            commercial_interest INTEGER NOT NULL DEFAULT 0, publisher TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL, published_date TEXT, effective_date TEXT, last_verified TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS claims (
            id TEXT PRIMARY KEY, claim_type TEXT NOT NULL, claim_text TEXT NOT NULL,
            subject_type TEXT NOT NULL, subject_id TEXT NOT NULL,
            verification_status TEXT NOT NULL DEFAULT 'INSUFFICIENT'
                CHECK(verification_status IN ('VERIFIED','SUPPORTED','CONFLICTING','INSUFFICIENT','STALE')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS facts (
            id TEXT PRIMARY KEY, claim_id TEXT NOT NULL REFERENCES claims(id), normalized_fact TEXT NOT NULL,
            country_code TEXT REFERENCES countries(code), effective_date TEXT, valid_to TEXT,
            review_status TEXT NOT NULL DEFAULT 'DRAFT'
        );
        CREATE TABLE IF NOT EXISTS claim_evidence (
            claim_id TEXT NOT NULL REFERENCES claims(id), source_id TEXT NOT NULL REFERENCES sources(id),
            stance TEXT NOT NULL CHECK(stance IN ('supports','contradicts','context')),
            excerpt TEXT NOT NULL DEFAULT '', directness INTEGER NOT NULL DEFAULT 0 CHECK(directness BETWEEN 0 AND 5),
            coverage INTEGER NOT NULL DEFAULT 0 CHECK(coverage BETWEEN 0 AND 5),
            PRIMARY KEY(claim_id, source_id, stance)
        );
        CREATE TABLE IF NOT EXISTS regulations (
            id TEXT PRIMARY KEY, country_code TEXT NOT NULL REFERENCES countries(code), name TEXT NOT NULL,
            effective_date TEXT, status TEXT NOT NULL DEFAULT 'ACTIVE', claim_id TEXT REFERENCES claims(id)
        );
        CREATE TABLE IF NOT EXISTS operational_requirements (
            id TEXT PRIMARY KEY, country_code TEXT REFERENCES countries(code), name TEXT NOT NULL,
            capability TEXT NOT NULL, rationale TEXT NOT NULL DEFAULT '', criticality TEXT NOT NULL DEFAULT 'IMPORTANT',
            evidence_status TEXT NOT NULL DEFAULT 'INSUFFICIENT'
                CHECK(evidence_status IN ('VERIFIED','SUPPORTED','CONFLICTING','INSUFFICIENT','STALE'))
        );
        CREATE TABLE IF NOT EXISTS practice_requirements (
            practice_id INTEGER NOT NULL REFERENCES practices(id),
            requirement_id TEXT NOT NULL REFERENCES operational_requirements(id),
            PRIMARY KEY(practice_id, requirement_id)
        );
        CREATE TABLE IF NOT EXISTS vendor_capability_evidence (
            vendor_id INTEGER NOT NULL REFERENCES vendors(id), market TEXT NOT NULL REFERENCES markets(code),
            capability TEXT NOT NULL, claim_id TEXT NOT NULL REFERENCES claims(id),
            PRIMARY KEY(vendor_id, market, capability, claim_id)
        );
        CREATE TABLE IF NOT EXISTS scenario_requirements (
            scenario_id INTEGER NOT NULL REFERENCES scenarios(id),
            requirement_id TEXT NOT NULL REFERENCES operational_requirements(id),
            PRIMARY KEY(scenario_id, requirement_id)
        );
        CREATE TABLE IF NOT EXISTS decision_insights (
            id TEXT PRIMARY KEY, scenario_id INTEGER REFERENCES scenarios(id), insight_type TEXT NOT NULL,
            insight_text TEXT NOT NULL, evidence_status TEXT NOT NULL DEFAULT 'INSUFFICIENT',
            human_review_status TEXT NOT NULL DEFAULT 'PENDING', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS entity_relationships (
            id INTEGER PRIMARY KEY, from_type TEXT NOT NULL, from_id TEXT NOT NULL,
            relation_type TEXT NOT NULL, to_type TEXT NOT NULL, to_id TEXT NOT NULL,
            claim_id TEXT REFERENCES claims(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(from_type, from_id, relation_type, to_type, to_id, claim_id)
        );
        CREATE TABLE IF NOT EXISTS source_snapshots (
            id INTEGER PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id), content_hash TEXT NOT NULL,
            captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, content_excerpt TEXT NOT NULL DEFAULT '',
            UNIQUE(source_id, content_hash)
        );
        CREATE TABLE IF NOT EXISTS change_events (
            id INTEGER PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id), old_snapshot_id INTEGER REFERENCES source_snapshots(id),
            new_snapshot_id INTEGER NOT NULL REFERENCES source_snapshots(id), change_type TEXT NOT NULL,
            summary TEXT NOT NULL, verification_status TEXT NOT NULL DEFAULT 'PENDING',
            detected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS affected_entities (
            change_event_id INTEGER NOT NULL REFERENCES change_events(id), entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL, impact TEXT NOT NULL, review_status TEXT NOT NULL DEFAULT 'PENDING',
            PRIMARY KEY(change_event_id, entity_type, entity_id)
        );
        CREATE INDEX IF NOT EXISTS idx_practice_market ON practices(market, domain);
        CREATE INDEX IF NOT EXISTS idx_evidence_practice ON evidence(practice_id);
        CREATE INDEX IF NOT EXISTS idx_pattern_domain ON regional_patterns(domain, status);
        CREATE INDEX IF NOT EXISTS idx_vendor_fit_requirement ON vendor_fit_records(requirement_id);
        CREATE INDEX IF NOT EXISTS idx_signal_strength ON market_signals(signal_strength, direction);
        CREATE INDEX IF NOT EXISTS idx_claim_subject ON claims(subject_type, subject_id);
        CREATE INDEX IF NOT EXISTS idx_claim_status ON claims(verification_status, claim_type);
        CREATE INDEX IF NOT EXISTS idx_claim_evidence_claim ON claim_evidence(claim_id, stance);
        CREATE INDEX IF NOT EXISTS idx_requirement_country ON operational_requirements(country_code, capability);
        CREATE INDEX IF NOT EXISTS idx_relationship_from ON entity_relationships(from_type, from_id);
        CREATE INDEX IF NOT EXISTS idx_relationship_to ON entity_relationships(to_type, to_id);
        CREATE INDEX IF NOT EXISTS idx_change_source ON change_events(source_id, detected_at);
        """


def create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)


def seed(connection: sqlite3.Connection) -> None:
    connection.executemany("INSERT OR IGNORE INTO markets VALUES (?,?,?)", MARKETS)
    connection.execute("INSERT OR IGNORE INTO regions(id,name) VALUES ('east-asia','East Asia')")
    connection.executemany("INSERT OR IGNORE INTO countries(code,region_id,name) VALUES (?,?,?)",
                           [(code, "east-asia", name_en) for code, _, name_en in MARKETS])
    connection.execute("INSERT OR IGNORE INTO schema_migrations(version,name) VALUES (2,'V2 evidence graph foundation')")
    connection.executemany(
        "INSERT OR IGNORE INTO practices(market,domain,category,question) VALUES (?,?,?,?)",
        [(market, domain, category, question)
         for market, _, _ in MARKETS for domain, category, question in TOPICS],
    )
    connection.execute("PRAGMA optimize")


def rows(cursor: sqlite3.Cursor) -> list[dict]:
    return [dict(row) for row in cursor.fetchall()]
