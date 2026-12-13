"""
Truth Answer Engine Service.
Evaluates normalized canonical questions against TruthBaseService and enforces policy matrix:
AUTO, GENERATE, SKIP, HITL, BLOCK.
"""

from typing import Dict, Any, Optional
from pydantic import BaseModel, Field
import logging

from career_agent.services.truth_service import TruthBaseService
from career_agent.services.question_normalizer import QuestionNormalizer

logger = logging.getLogger(__name__)


class AnswerResolutionPolicy:
    AUTO = "AUTO"
    GENERATE = "GENERATE"
    SKIP = "SKIP"
    HITL = "HITL"
    BLOCK = "BLOCK"


class ResolutionResult(BaseModel):
    canonical_key: Optional[str]
    value: Optional[Any]
    policy: str  # AUTO, GENERATE, SKIP, HITL, BLOCK
    confidence: float
    provenance: str
    reason: str


class TruthAnswerEngine:
    """
    Evaluates form field questions against Truth Base facts and Standing User Authorization.
    Enforces strict zero-hallucination and safety policy.
    """

    def __init__(self, truth_service: TruthBaseService):
        self.truth_service = truth_service
        self.normalizer = QuestionNormalizer()

    def resolve_field(
        self,
        label_text: str,
        is_required: bool,
        name_attr: str = "",
        field_id: str = "",
        context: Optional[Dict[str, Any]] = None
    ) -> ResolutionResult:
        """
        Resolves a form field label to an authoritative value and execution policy.
        """
        canonical_key, confidence = self.normalizer.normalize(label_text, name_attr, field_id)

        # Dangerous Legal Clauses always route to HITL
        if canonical_key and canonical_key.startswith("dangerous."):
            return ResolutionResult(
                canonical_key=canonical_key,
                value=None,
                policy=AnswerResolutionPolicy.HITL,
                confidence=1.0,
                provenance="DANGEROUS_LEGAL_CLAUSE",
                reason=f"Dangerous legal clause detected: '{label_text}' requires explicit human review"
            )

        if not canonical_key:
            # Unmapped question
            if is_required:
                return ResolutionResult(
                    canonical_key=None,
                    value=None,
                    policy=AnswerResolutionPolicy.HITL,
                    confidence=0.0,
                    provenance="UNMAPPED",
                    reason="Required field cannot be safely answered automatically"
                )
            else:
                return ResolutionResult(
                    canonical_key=None,
                    value=None,
                    policy=AnswerResolutionPolicy.SKIP,
                    confidence=0.0,
                    provenance="UNMAPPED",
                    reason="Optional field unmapped in Truth Base"
                )

        # Lookup in Truth Base
        fact = self.truth_service.get_fact(canonical_key, context)
        val = fact.get("value")
        status = fact.get("status")
        provenance = fact.get("provenance", "STANDING_USER_AUTHORIZATION")

        if status == "VERIFIED" and val is not None:
            return ResolutionResult(
                canonical_key=canonical_key,
                value=val,
                policy=AnswerResolutionPolicy.AUTO,
                confidence=confidence,
                provenance=provenance,
                reason=f"Authoritative Truth Base match for '{canonical_key}'"
            )

        elif status == "UNKNOWN":
            if is_required:
                return ResolutionResult(
                    canonical_key=canonical_key,
                    value=None,
                    policy=AnswerResolutionPolicy.HITL,
                    confidence=0.0,
                    provenance="UNKNOWN_FACT",
                    reason=f"Required fact '{canonical_key}' is UNKNOWN in Truth Base"
                )
            else:
                return ResolutionResult(
                    canonical_key=canonical_key,
                    value=None,
                    policy=AnswerResolutionPolicy.SKIP,
                    confidence=0.0,
                    provenance="UNKNOWN_FACT",
                    reason=f"Optional fact '{canonical_key}' is UNKNOWN in Truth Base"
                )

        return ResolutionResult(
            canonical_key=canonical_key,
            value=None,
            policy=AnswerResolutionPolicy.HITL,
            confidence=0.0,
            provenance="UNKNOWN",
            reason="Unresolved question state"
        )
