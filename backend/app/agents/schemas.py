"""Structured-output schemas (Gemini response_schema). Kept simple: no dicts, no defaults, enums as Literals."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AgentName = Literal["financial_analysis", "forensic_investigation", "governance", "document_intelligence",
                    "peer_analysis"]
Severity = Literal["informational", "low", "moderate", "high", "critical"]
Basis = Literal["data", "document", "interpretation"]


class PlanStep(BaseModel):
    agent: AgentName
    objective: str = Field(description="What this agent should establish for the user's question")
    document_queries: list[str] = Field(description="Up to 3 search queries; only for document_intelligence, "
                                                    "otherwise empty")


class InvestigationPlan(BaseModel):
    restated_question: str
    steps: list[PlanStep]
    rationale: str


class AgentFinding(BaseModel):
    title: str
    severity: Severity
    statement: str = Field(description="One or two sentences. Numbers must be copied from evidence.")
    evidence_ids: list[str] = Field(description="Ids of evidence items supporting this statement, e.g. FA-3")
    basis: Basis


class SpecialistOutput(BaseModel):
    summary: str = Field(description="3-6 sentence summary for this agent's domain")
    findings: list[AgentFinding]
    data_gaps: list[str] = Field(description="Missing or insufficient data that limits conclusions")


class KeyFinding(BaseModel):
    title: str
    severity: Severity
    statement: str
    evidence_ids: list[str]
    basis: Basis


class SynthesisOutput(BaseModel):
    executive_summary: str = Field(description="Answer to the user's question in 1-3 short paragraphs")
    key_findings: list[KeyFinding]
    limitations: list[str]
    further_investigation: list[str]
