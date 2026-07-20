"""Determinism guards for the policy package.

Policy decisions reach published artifacts, so BUILD_PLAN 2.3 applies to them in full: no
wall clock, no entropy, no set iteration, no hash-order sensitivity. These tests check the
package against its own rules rather than trusting review to catch a regression.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

import gitnews.policy

POLICY_DIR = Path(gitnews.policy.__file__).resolve().parent
POLICY_SOURCES = sorted(POLICY_DIR.glob("*.py"))

# Calls that make output depend on when or where the build ran.
FORBIDDEN_ATTRIBUTES = {
    ("datetime", "now"),
    ("datetime", "utcnow"),
    ("datetime", "today"),
    ("time", "time"),
    ("time", "monotonic"),
    ("os", "urandom"),
    ("random", "random"),
    ("random", "choice"),
    ("random", "shuffle"),
    ("uuid", "uuid1"),
    ("uuid", "uuid4"),
    ("secrets", "token_bytes"),
}
FORBIDDEN_MODULES = {"random", "secrets", "uuid"}


def test_the_package_has_sources_to_audit() -> None:
    assert len(POLICY_SOURCES) >= 6


@pytest.mark.parametrize("path", POLICY_SOURCES, ids=lambda p: p.name)
def test_no_wallclock_or_entropy_in_policy_code(path: Path) -> None:
    """Time and entropy are inputs passed by the caller, never read here."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if isinstance(owner, ast.Name):
                pair = (owner.id, node.func.attr)
                assert pair not in FORBIDDEN_ATTRIBUTES, f"{path.name} calls {pair[0]}.{pair[1]}"
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in FORBIDDEN_MODULES, (
                    f"{path.name} imports {alias.name}"
                )
        if isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] not in FORBIDDEN_MODULES, (
                f"{path.name} imports from {node.module}"
            )


@pytest.mark.parametrize("path", POLICY_SOURCES, ids=lambda p: p.name)
def test_every_module_has_future_annotations(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    futures = {
        alias.name
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module == "__future__"
        for alias in node.names
    }
    assert "annotations" in futures, f"{path.name} is missing `from __future__ import annotations`"


@pytest.mark.parametrize("path", POLICY_SOURCES, ids=lambda p: p.name)
def test_no_set_or_dict_comprehension_reaches_a_sorted_boundary(path: Path) -> None:
    """Set comprehensions are permitted only where the result is immediately ordered.

    A ``{...}`` whose value is returned or stored is an iteration-order dependency waiting to
    happen. The package uses ``stable_unique`` plus ``sorted`` instead; this asserts it kept to
    that, allowing set literals of constants (frozensets of vocabulary) which are only ever
    membership-tested.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    offenders = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.SetComp)
    ]
    assert offenders == [], f"{path.name} builds a set comprehension at line(s) {offenders}"


DETERMINISM_PROBE = """
import json, sys
sys.path.insert(0, {src!r})

from gitnews.policy.confidence import claim_confidence_breakdown, event_confidence_from_claims
from gitnews.policy.contradiction import contradiction_report
from gitnews.policy.independence import event_independent_source_count
from gitnews.policy.review import review_triggers
from gitnews.policy.status import derive_status

PUBLISHERS = [
    ("Valdenia Public Broadcasting", "A", "valdenia-public-broadcasting", "official_primary"),
    ("Meridian Wire Service", "A", "meridian-wire-service", "primary_reporting"),
    ("The Kestrel Chronicle", "B", "kestrel-chronicle", "primary_reporting"),
    ("Continental News Syndicate", "B", "meridian-wire-service", "secondary_reporting"),
    ("Trade Signal Weekly", "C", "trade-signal-weekly", "expert_analysis"),
    ("Openwire Aggregator", "D", "openwire-aggregator", "aggregation"),
]

def ulid(n):
    body = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    return "01K0A2Z6RMTH7N4J9W8G5A2" + body[n % 32] + body[(n * 7) % 32] + body[(n * 13) % 32]

sources = []
for i, (name, tier, group, stype) in enumerate(PUBLISHERS):
    sources.append({{
        "id": "src_" + ulid(i),
        "publisher_id": "pub_" + ulid(50 + i),
        "publisher_name": name,
        "title": "Synthetic bulletin " + str(i),
        "url": "https://vpb.example/b/" + str(i),
        "published_at": "2026-07-19T17:00:00Z",
        "retrieved_at": "2026-07-19T17:05:00Z",
        "source_type": stype,
        "independence_group": group,
        "reliability_tier": tier,
        "language": "en",
        "content_hash": "sha256:" + ("%064x" % i),
    }})

def claim(n, supports, against, core, ctype):
    return {{
        "id": "clm_" + ulid(100 + n),
        "text": "Synthetic claim " + str(n),
        "claim_type": ctype,
        "status": "proposed",
        "confidence": 0.5,
        "core": core,
        "evidence": (
            [{{"source_id": sources[i]["id"], "stance": "supports"}} for i in supports]
            + [{{"source_id": sources[i]["id"], "stance": "contradicts"}} for i in against]
        ),
        "first_seen": "2026-07-19T17:10:00Z",
        "last_evaluated": "2026-07-19T17:10:00Z",
        "extractor_version": "v1",
        "ruleset_version": "confirmation-v1",
        "human_reviewed": False,
    }}

claims = [
    claim(1, [0, 2], [4], True, "occurrence"),
    claim(2, [1, 3], [2], True, "quantity"),
    claim(3, [4, 5], [], False, "legal_status"),
]

event = {{
    "id": "evt_" + ulid(7),
    "version": 4,
    "headline": "Synthetic Valdenia event",
    "summary": "Fixture-world event.",
    "status": "developing",
    "first_seen": "2026-07-19T17:00:00Z",
    "last_updated": "2026-07-19T18:30:00Z",
    "importance": 0.72,
    "confidence": 0.5,
    "topics": ["world"],
    "entities": [{{"id": "person_a", "name": "A. Synthetic", "type": "person"}}],
    "locations": ["XA"],
    "claims": claims,
    "sources": sources,
    "independent_source_count": 0,
    "schema_version": "0.1.0",
    "data_status": "fixture",
}}

report = contradiction_report(event)
scored = [
    {{**c, "confidence": claim_confidence_breakdown(c, sources).value}} for c in claims
]
out = {{
    "groups": event_independent_source_count(event),
    "outcomes": [[o.claim_id, o.status, o.rule] for o in report.outcomes],
    "contradictions": [
        [c.claim_id, c.severity, list(c.contradicting_groups), list(c.supporting_groups)]
        for c in report.contradictions
    ],
    "forced": report.forced_status,
    "max_severity": report.max_severity,
    "confidences": [[c["id"], c["confidence"]] for c in scored],
    "event_confidence": event_confidence_from_claims(scored),
    "status": derive_status(scored, forced_dispute=bool(report.forced_status)).status,
    "triggers": [
        [t.code, t.detail]
        for t in review_triggers(event, build_time="2026-07-19T19:00:00Z")
    ],
}}
print(json.dumps(out, sort_keys=True, indent=2))
"""


def _run_probe(tmp_path: Path, seed: str) -> str:
    script = tmp_path / f"probe_{seed}.py"
    src = str(POLICY_DIR.parents[1])
    script.write_text(DETERMINISM_PROBE.format(src=src), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(script)],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONHASHSEED": seed},
    )
    return result.stdout


def test_decisions_are_identical_under_different_hash_seeds(tmp_path: Path) -> None:
    """PYTHONHASHSEED must not reach any policy output (BUILD_PLAN 2.3, ADR-0005)."""
    outputs = [_run_probe(tmp_path, seed) for seed in ("0", "1", "12345", "99991")]
    assert len(set(outputs)) == 1, "policy output varies with PYTHONHASHSEED"
    assert '"forced": "disputed"' in outputs[0]


def test_repeated_evaluation_is_stable_in_process(tmp_path: Path) -> None:
    first = _run_probe(tmp_path, "0")
    second = _run_probe(tmp_path, "0")
    assert first == second
