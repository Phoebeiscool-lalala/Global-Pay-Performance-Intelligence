"""Requirement-level vendor fit matching. No total score or recommendation.

Fit status describes evidence coverage, not vendor suitability. The logic here
mirrors engines/vendor-fit-engine.js; tests/test_v2_contract.py keeps the two
implementations in sync.
"""

from __future__ import annotations

from models import EvidenceStatus, FitStatus, OperationalRequirement, VendorFitResult
from services.evidence_engine import assess_evidence

# Same best-status ordering as engines/vendor-fit-engine.js.
_STATUS_RANK = [EvidenceStatus.VERIFIED, EvidenceStatus.SUPPORTED, EvidenceStatus.STALE,
                EvidenceStatus.CONFLICTING, EvidenceStatus.INSUFFICIENT]


def evidence_status_for(claim_ids: list[str], claims_by_id: dict | None) -> EvidenceStatus:
    """Assess the evidence attached to a capability record.

    Missing claims stay INSUFFICIENT; the best supporting claim status wins,
    matching the JS engine's behaviour.
    """
    if not claim_ids or not claims_by_id:
        return EvidenceStatus.INSUFFICIENT
    statuses = []
    for claim_id in claim_ids:
        items = claims_by_id.get(claim_id)
        if items:
            statuses.append(assess_evidence(items).status)
    if not statuses:
        return EvidenceStatus.INSUFFICIENT
    return min(statuses, key=_STATUS_RANK.index)


def match_vendor(requirements: list[OperationalRequirement], vendor: dict,
                 claims_by_id: dict | None = None) -> list[VendorFitResult]:
    capabilities = vendor.get("capabilities", {})
    results: list[VendorFitResult] = []
    for requirement in requirements:
        record = capabilities.get(requirement.capability)
        claim_ids = list(record.get("claimIds", [])) if record else []
        evidence = evidence_status_for(claim_ids, claims_by_id)
        if not record:
            fit = FitStatus.UNKNOWN
            gaps = ("No evidence-backed capability record is available.",)
        elif record["status"] == "NOT_SUPPORTED":
            fit, gaps = FitStatus.GAP, ("The capability is explicitly not covered.",)
        elif record["status"] in {"CONFIRMED", "THIRD_PARTY_CONFIRMED"} \
                and evidence in {EvidenceStatus.VERIFIED, EvidenceStatus.SUPPORTED}:
            fit, gaps = FitStatus.FIT, ()
        elif record["status"] in {"VENDOR_CLAIMED", "PARTIAL", "CONFIRMED", "THIRD_PARTY_CONFIRMED"}:
            fit = FitStatus.PARTIAL_FIT
            gaps = ("Independent or scope-specific validation is required.",)
        else:
            fit = FitStatus.UNKNOWN
            gaps = ("Capability coverage remains unknown.",)
        results.append(VendorFitResult(
            vendor["name"], requirement.id, requirement.capability, fit, evidence,
            strengths=(requirement.name,) if fit == FitStatus.FIT else (), gaps=gaps,
            trade_offs=("Fit status describes evidence coverage, not vendor suitability.",),
        ))
    return results
