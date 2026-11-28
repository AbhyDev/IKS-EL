import argparse
import json
import sys
import time
from pathlib import Path

from iks.agents import compare, has_quote
from iks.config import DENSE_ENABLED, GROQ_KEY, GROQ_MODEL
from iks.corpus import DenseSearch, SearchIndex, load_catalog
from iks.models import AnalysisRequest
from iks.providers import GroqModel, ServiceError
from iks.workflow import build_workflow


METHODS = {"keyword": "Keyword search", "single_pass": "Single-pass RAG", "agentic": "LangGraph agents"}


def ratio(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def evaluate(*, mode="demo", model=None, index=None, case_ids=(), pause=0):
    sources, all_cases = load_catalog()
    examples = [case for case in all_cases if not case_ids or case.id in case_ids]
    index = index if index is not None else SearchIndex()
    by_id = {source.id: source for source in sources}
    graph = build_workflow(index, groq=model)
    runs, errors = [], []

    for position, case in enumerate(examples):
        if position and pause:
            time.sleep(pause)
        request = AnalysisRequest(claim=case.claim, priority_date=case.priority_date, mode=mode, save=False)
        try:
            report = graph.invoke({"request": request, "sources": sources})["report"]
            rag_candidates, _ = index.search(case.claim, sources, case.priority_date, limit=2)
            rag = compare(case.claim, rag_candidates, model, baseline=True)
            keyword_candidates, _ = index.search(case.claim, sources, case.priority_date, keyword=True, limit=1)
        except ServiceError as error:
            errors.append({"case": case.id, "message": str(error), "retry_after": error.retry_after})
            continue

        citations = {
            "keyword": [(item.source.id, case.claim, item.source.passage) for item in keyword_candidates if item.score >= 0.20],
            "single_pass": [(item.source_id, item.claim_quote, item.source_quote) for item in rag],
            "agentic": [(item["finding"]["source_id"], item["finding"]["claim_quote"], item["finding"]["source_quote"])
                        for item in report["findings"]],
        }
        results = {}
        for method, entries in citations.items():
            expected = set(case.expected)
            predictions = {source_id for source_id, _, _ in entries}
            valid = [source_id for source_id, claim_quote, source_quote in entries
                     if source_id in expected and source_id in by_id and has_quote(claim_quote, case.claim)
                     and has_quote(source_quote, by_id[source_id].passage)]
            results[method] = {"predicted": sorted(predictions), "correct_citations": len(valid), "citations": len(entries),
                               "true_positives": len(predictions & expected), "false_positives": len(predictions - expected),
                               "false_negatives": len(expected - predictions)}
        runs.append({"case_id": case.id, "kind": case.kind, "expected": case.expected, "results": results})

    methods = []
    for method, label in METHODS.items():
        totals = {key: sum(run["results"][method][key] for run in runs) for key in
                  ("true_positives", "false_positives", "false_negatives", "correct_citations", "citations")}
        tp, fp, fn = (totals[key] for key in ("true_positives", "false_positives", "false_negatives"))
        methods.append({"id": method, "label": label, **totals, "precision": ratio(tp, tp + fp),
                        "recall": ratio(tp, tp + fn), "citation_accuracy": ratio(totals["correct_citations"], totals["citations"])})
    return {"mode": mode, "model": model.model if model else None, "case_count": len(runs),
            "cases_requested": len(examples), "methods": methods, "runs": runs, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description="Evaluate claim-to-source overlap on the bundled teaching set.")
    parser.add_argument("--mode", choices=("demo", "groq"), default="demo")
    parser.add_argument("--case", action="append", default=[], help="Only run this case ID. Repeat to select several.")
    parser.add_argument("--pause", type=float, default=0, help="Seconds to wait between cases to pace Groq requests.")
    parser.add_argument("--output", type=Path, help="Optional path for per-case results as JSON.")
    args = parser.parse_args()
    unknown = set(args.case) - {case.id for case in load_catalog()[1]}
    if unknown:
        parser.error(f"unknown case ID(s): {', '.join(sorted(unknown))}")
    if args.pause < 0:
        parser.error("--pause must be at least zero")
    if args.mode == "groq" and not GROQ_KEY:
        parser.error("set GROQ_API_KEY in .env before running the Groq evaluation")

    model = GroqModel(GROQ_KEY, GROQ_MODEL) if args.mode == "groq" else None
    index = SearchIndex(DenseSearch() if DENSE_ENABLED else None)
    result = evaluate(mode=args.mode, model=model, index=index, case_ids=args.case, pause=args.pause)
    print(f"Mode: {args.mode} | Completed cases: {result['case_count']}/{result['cases_requested']}")
    for method in result["methods"]:
        metrics = ", ".join(f"{key.replace('_', ' ')}={method[key]:.1%}" if method[key] is not None else
                            f"{key.replace('_', ' ')}=n/a" for key in ("precision", "recall", "citation_accuracy"))
        print(f"{method['label']}: {metrics}")
    for error in result["errors"]:
        print(f"Skipped {error['case']}: {error['message']}", file=sys.stderr)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return int(bool(result["errors"]))


if __name__ == "__main__":
    sys.exit(main())
