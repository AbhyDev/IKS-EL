from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Source(Model):
    id: str = Field(pattern=r"^[A-Z0-9][A-Z0-9-]{2,63}$")
    title: str = Field(min_length=3, max_length=160)
    publisher: str = Field(min_length=2, max_length=100)
    url: HttpUrl
    locator: str = Field(min_length=2, max_length=160)
    passage: str = Field(min_length=25, max_length=1800)
    passage_type: Literal["excerpt", "summary", "contributed"]
    language: str = Field(min_length=2, max_length=40)
    published_on: date | None = None
    historical_context: str = Field(max_length=300)
    # Each inner list contains alternative expressions for the same concept.
    concepts: list[list[str]] = Field(default_factory=list, max_length=8)


class Contribution(Model):
    title: str = Field(min_length=3, max_length=160)
    publisher: str = Field(min_length=2, max_length=100)
    url: HttpUrl
    locator: str = Field(min_length=2, max_length=160)
    passage: str = Field(min_length=25, max_length=1800)
    language: str = Field(min_length=2, max_length=40)
    published_on: date | None = None
    historical_context: str = Field(default="", max_length=300)
    search_concepts: str = Field(default="", max_length=800)


class AnalysisRequest(Model):
    claim: str = Field(min_length=15, max_length=3000)
    patent_id: str = Field(default="", max_length=45, pattern=r"^[A-Za-z0-9./ -]*$")
    priority_date: date | None = None
    mode: Literal["demo", "groq"] = "demo"
    save: bool = True
    search_patents: bool = False


class Example(Model):
    id: str
    title: str
    kind: Literal["historical", "synthetic"]
    claim: str
    patent_id: str = ""
    priority_date: date | None = None
    claim_locator: str = ""
    patent_url: HttpUrl | None = None
    context_url: HttpUrl | None = None
    note: str
    expected: list[str]


class Extraction(Model):
    language: str
    english_summary: str
    subjects: list[str]
    uses: list[str]
    limitations: list[str]
    search_terms: list[str]


class SourceExtraction(Model):
    concepts: list[list[str]]


class Candidate(Model):
    source: Source
    score: float
    chronology: Literal["before_date", "on_or_after_date", "date_unknown", "no_claim_date"]


class Finding(Model):
    source_id: str
    claim_quote: str
    source_quote: str
    explanation: str
    missing_elements: list[str]
    strength: Literal["strong", "partial"]


class Comparison(Model):
    findings: list[Finding]


class VerificationItem(Model):
    source_id: str
    supported: bool
    reason: str


class Verification(Model):
    checks: list[VerificationItem]


class CheckedFinding(Model):
    finding: Finding
    accepted: bool
    reason: str


class PatentHit(Model):
    patent_id: str
    title: str
    url: HttpUrl
    publication_date: date | None = None


class TraceEvent(Model):
    agent: str
    message: str


def chronology(source: Source, priority_date: date | None) -> str:
    if not priority_date:
        return "no_claim_date"
    if not source.published_on:
        return "date_unknown"
    return "before_date" if source.published_on < priority_date else "on_or_after_date"
