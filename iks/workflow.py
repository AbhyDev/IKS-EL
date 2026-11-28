import operator
import re
from typing import Annotated, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from iks.agents import compare, extract, verify
from iks.corpus import words
from iks.models import AnalysisRequest, Candidate, CheckedFinding, Extraction, Finding, PatentHit, Source, TraceEvent
from iks.providers import ServiceError
from iks.registry import digest


class State(TypedDict, total=False):
    request: AnalysisRequest
    sources: list[Source]
    extraction: Extraction
    candidates: list[Candidate]
    findings: list[Finding]
    checks: list[CheckedFinding]
    patents: list[PatentHit]
    trace: Annotated[list[TraceEvent], operator.add]
    warnings: Annotated[list[str], operator.add]
    round: int
    strategy: str
    report: dict


def event(agent, message):
    return [TraceEvent(agent=agent, message=message)]


def patent_number(value):
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def build_workflow(index, registry=None, groq=None, epo=None, examples=()):
    def backend(state):
        if state["request"].mode == "demo":
            return None
        if groq is None or not groq.key:
            raise ServiceError("Set GROQ_API_KEY in .env and restart the app to enable Groq.", 503)
        return groq

    def planner(state):
        if "round" not in state:
            backend(state)
            return {"round": 0, "trace": event("Planner", "Selected structured extraction and corpus retrieval.")}
        return {"round": 1, "trace": event("Planner", "No finding passed. Broadened the search once.")}

    def extraction(state):
        result = extract(state["request"].claim, state["sources"], backend(state))
        return {"extraction": result, "trace": event("Extraction", f"Produced {len(result.search_terms)} search term(s).")}

    def retrieval(state):
        request, structured = state["request"], state["extraction"]
        expanded = structured.search_terms[:5]
        if state["round"]:
            expanded += structured.subjects + structured.uses + [structured.english_summary]
        candidates, strategy = index.search(request.claim, state["sources"], request.priority_date,
                                            limit=4 if state["round"] else 2, expansions=expanded)
        update = {"candidates": candidates, "strategy": strategy,
                  "trace": event("Retrieval", f"Ranked {len(candidates)} source(s) using {strategy}.")}
        if state["round"]:
            return update
        claim_words = words(f"{request.claim} {' '.join(expanded)}")
        local_hits = {}
        for case in examples:
            if case.patent_url and (patent_number(case.patent_id) == patent_number(request.patent_id)
                                    or len(claim_words & words(case.title)) >= 2):
                local_hits[case.patent_id] = PatentHit(patent_id=case.patent_id, title=case.title, url=case.patent_url)
        if request.search_patents:
            if epo is None or not epo.configured:
                update["warnings"] = ["EPO OPS credentials are missing. Related patents come from the bundled case catalog."]
            else:
                try:
                    terms = structured.subjects + structured.uses or expanded or sorted(claim_words, key=lambda word: (-len(word), word))
                    for hit in epo.search(terms):
                        local_hits[hit.patent_id] = hit
                    update["trace"] += event("Retrieval", "Checked EPO OPS for related patent publications.")
                except ServiceError as error:
                    update["warnings"] = [str(error)]
        update["patents"] = list(local_hits.values())
        return update

    def comparison(state):
        findings = compare(state["request"].claim, state["candidates"], backend(state))
        return {"findings": findings, "trace": event("Comparison", f"Proposed {len(findings)} cited overlap(s).")}

    def verification(state):
        batch = verify(state["request"].claim, state["candidates"], state["findings"], backend(state))
        accepted = sum(check.accepted for check in batch)
        return {"checks": state.get("checks", []) + batch,
                "trace": event("Verification", f"Accepted {accepted} of {len(batch)} finding(s) for review.")}

    def after_verification(state):
        return "report" if state["round"] or any(check.accepted for check in state["checks"]) else "planner"

    def report(state):
        request = state["request"]
        accepted = [check for check in state["checks"] if check.accepted]
        sources = {candidate.source.id: candidate for candidate in state["candidates"]}
        trace = state["trace"] + event("Registry", "Saved the verified findings." if accepted and request.save and registry else
                                       "No findings were saved for this run.")
        result = {
            "run_id": str(uuid4()), "claim": request.claim, "patent_id": request.patent_id,
            "priority_date": request.priority_date.isoformat() if request.priority_date else None,
            "mode": request.mode, "model": groq.model if request.mode == "groq" else None,
            "status": "review" if accepted else "no_overlap", "strategy": state["strategy"],
            "extraction": state["extraction"].model_dump(mode="json"),
            "findings": [{**check.model_dump(mode="json"), "evidence": sources[check.finding.source_id].model_dump(mode="json")}
                         for check in accepted],
            "rejected": [check.model_dump(mode="json") for check in state["checks"] if not check.accepted],
            "candidates": [candidate.model_dump(mode="json") for candidate in state["candidates"]],
            "patents": [patent.model_dump(mode="json") for patent in state["patents"]],
            "trace": [item.model_dump() for item in trace], "warnings": state.get("warnings", []),
        }
        if accepted and request.save and registry:
            identity = {"claim": " ".join(request.claim.casefold().split()), "patent": patent_number(request.patent_id)}
            record = registry.append("finding", "R-" + digest(identity)[:20].upper(), result)
            result = {**result, "registry": {key: record[key] for key in ("record_id", "version", "hash", "created_at")}}
        return {"report": result}

    builder = StateGraph(State)
    for node in (planner, extraction, retrieval, comparison, verification, report):
        builder.add_node(node.__name__, node)
    builder.add_edge(START, "planner")
    builder.add_conditional_edges("planner", lambda state: "extraction" if not state["round"] else "retrieval",
                                  {"extraction": "extraction", "retrieval": "retrieval"})
    builder.add_edge("extraction", "retrieval")
    builder.add_edge("retrieval", "comparison")
    builder.add_edge("comparison", "verification")
    builder.add_conditional_edges("verification", after_verification, {"report": "report", "planner": "planner"})
    builder.add_edge("report", END)
    return builder.compile()
