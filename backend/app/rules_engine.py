"""Rules Engine — evaluates medical-necessity thresholds and approval likelihood.

Threshold: Volume Loss > 10% OR Cortical Thinning > 1.5 mm => insurance_threshold_met = True
"""

CORTICAL_THINNING_THRESHOLD_MM = 1.5
VOLUME_LOSS_THRESHOLD_PCT = 10.0


def evaluate_threshold(thinning_mm: float | None, volume_loss_pct: float | None) -> bool:
    thinning_met = thinning_mm is not None and thinning_mm > CORTICAL_THINNING_THRESHOLD_MM
    volume_met = volume_loss_pct is not None and volume_loss_pct > VOLUME_LOSS_THRESHOLD_PCT
    return thinning_met or volume_met


def approval_likelihood_pct(thinning_mm: float | None, volume_loss_pct: float | None) -> int:
    """Heuristic 5-97% score: how far each metric exceeds its threshold, capped at 2x."""
    thinning_ratio = (thinning_mm / CORTICAL_THINNING_THRESHOLD_MM) if thinning_mm else 0.0
    volume_ratio = (volume_loss_pct / VOLUME_LOSS_THRESHOLD_PCT) if volume_loss_pct else 0.0
    thinning_score = min(thinning_ratio, 2.0) * 25
    volume_score = min(volume_ratio, 2.0) * 25
    score = round(thinning_score + volume_score)
    return max(5, min(score, 97))


def evaluate_findings(findings: list[dict]) -> list[dict]:
    evaluated = []
    for f in findings:
        thinning = f["measured_cortical_thinning_mm"]
        volume_loss = f["structural_volume_loss_pct"]
        evaluated.append(
            {
                **f,
                "insurance_threshold_met": evaluate_threshold(thinning, volume_loss),
                "approval_likelihood_pct": approval_likelihood_pct(thinning, volume_loss),
            }
        )
    return evaluated


def _severity(finding: dict) -> float:
    thinning_ratio = (finding["measured_cortical_thinning_mm"] or 0) / CORTICAL_THINNING_THRESHOLD_MM
    volume_ratio = (finding["structural_volume_loss_pct"] or 0) / VOLUME_LOSS_THRESHOLD_PCT
    return max(thinning_ratio, volume_ratio)


def select_primary_finding(findings: list[dict]) -> dict:
    return max(findings, key=_severity)


# --- Simulated payer decision + physician action plan -----------------------------------
#
# Real insurer determinations depend on payer-specific policy, plan documents, and a human
# reviewer — AuthNeuro cannot know or guarantee the actual outcome. This stage produces an
# ILLUSTRATIVE, rules-based projection of how a typical commercial payer tends to respond to
# findings at this approval-likelihood level, plus the standard next actions available to the
# treating physician at each stage of a real prior-authorization/appeal workflow. It is decision
# support for case planning, not an actual insurance determination.

DECISION_APPROVED = "Likely Approved"
DECISION_PENDING = "Pending — Additional Documentation Requested"
DECISION_DENIED = "Likely Denied"

APPROVED_THRESHOLD = 70
PENDING_THRESHOLD = 40


def simulate_insurance_decision(likelihood_pct: int, threshold_met: bool) -> dict:
    """Projects how a typical payer would likely respond, based on approval likelihood."""
    if threshold_met and likelihood_pct >= APPROVED_THRESHOLD:
        return {
            "status": DECISION_APPROVED,
            "reasoning": (
                "The measured findings clearly exceed the payer's medical-necessity threshold "
                "for this indication, which typically supports a favorable initial determination."
            ),
        }
    if likelihood_pct >= PENDING_THRESHOLD:
        return {
            "status": DECISION_PENDING,
            "reasoning": (
                "The findings approach the medical-necessity threshold but are not unambiguous. "
                "Payers commonly issue a pended determination and request supporting "
                "documentation before deciding."
            ),
        }
    return {
        "status": DECISION_DENIED,
        "reasoning": (
            "The findings fall below the typical medical-necessity threshold for this "
            "indication, which commonly results in an initial denial."
        ),
    }


def recommended_next_steps(decision_status: str) -> list[str]:
    """Standard physician/clinical-coordinator action plan for the projected payer decision."""
    if decision_status == DECISION_APPROVED:
        return [
            "Proceed with scheduling the requested treatment, procedure, or diagnostic study.",
            "File the generated case documentation in the patient record as support for the authorization on file.",
            "No appeal action is needed unless the payer later issues a written denial.",
        ]
    if decision_status == DECISION_PENDING:
        return [
            "Submit the additional documentation a payer is likely to request: updated imaging, "
            "specialist consult notes, or treatment history.",
            "Request a peer-to-peer review with the payer's medical director before the "
            "determination is finalized.",
            "Track the payer's response deadline — non-response by that date can result in an "
            "automatic denial.",
        ]
    return [
        "File a formal Level 1 appeal using the generated appeal letter, attaching the full "
        "imaging dataset and the treating physician's notes.",
        "Request a peer-to-peer review with the payer's medical director.",
        "If the Level 1 appeal is denied, escalate to a Level 2 internal appeal.",
        "If internal appeals are exhausted, request an external independent review (state "
        "insurance commissioner or an accredited Independent Review Organization), as permitted "
        "by the payer's policy and applicable state law.",
    ]
