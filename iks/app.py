from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from iks.config import DENSE_ENABLED, EPO_KEY, EPO_SECRET, GROQ_KEY, GROQ_MODEL, ROOT, RUNTIME
from iks.corpus import DenseSearch, SearchIndex, load_catalog
from iks.evaluation import evaluate
from iks.models import AnalysisRequest, Contribution, Source, SourceExtraction
from iks.providers import EpoSearch, GroqModel, ServiceError
from iks.registry import Registry, digest
from iks.workflow import build_workflow


def create_app(runtime=RUNTIME, groq=None, epo=None, index=None):
    app = FastAPI(title="IKS Prior Art Lab", version="1.0.0")
    registry = Registry(runtime / "registry.sqlite3")
    sources, examples = load_catalog()
    for source in sources:
        registry.append("source", source.id, source.model_dump(mode="json"))
    groq = groq if groq is not None else GroqModel(GROQ_KEY, GROQ_MODEL)
    epo = epo if epo is not None else EpoSearch(EPO_KEY, EPO_SECRET)
    index = index if index is not None else SearchIndex(DenseSearch() if DENSE_ENABLED else None)
    workflow = build_workflow(index, registry, groq, epo, examples)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @app.exception_handler(ServiceError)
    async def service_error(_request: Request, error: ServiceError):
        headers = {"Retry-After": error.retry_after} if error.retry_after else None
        return JSONResponse({"detail": str(error)}, status_code=error.status, headers=headers)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(ROOT / "static/index.html")

    @app.get("/api/config")
    def config():
        return {"groq_configured": bool(groq.key), "model": groq.model, "epo_configured": epo.configured,
                "semantic_configured": bool(index.dense), "sources": len(registry.list("source", limit=-1))}

    @app.get("/api/examples")
    def get_examples():
        return [item.model_dump(exclude={"expected"}, mode="json") for item in examples]

    @app.get("/api/workflow", include_in_schema=False)
    def graph():
        return {"mermaid": workflow.get_graph().draw_mermaid()}

    @app.get("/api/evaluation")
    def benchmark():
        return evaluate()

    @app.post("/api/analyze")
    def analyze(request: AnalysisRequest):
        catalog = [Source.model_validate(row["payload"]) for row in registry.list("source", limit=-1)]
        return workflow.invoke({"request": request, "sources": catalog})["report"]

    @app.get("/api/registry/{kind}")
    def list_records(kind: Literal["source", "finding"], q: str = Query(default="", max_length=200)):
        return registry.list(kind, q)

    @app.get("/api/registry/{kind}/{record_id}")
    def history(kind: Literal["source", "finding"], record_id: str):
        data = registry.history(kind, record_id)
        if not data["versions"]:
            raise HTTPException(404, "Registry record not found.")
        return data

    @app.post("/api/sources", status_code=201)
    def add_source(contribution: Contribution, use_groq: bool = False):
        data = contribution.model_dump(mode="json")
        identity = {"url": data["url"], "locator": data["locator"].casefold()}
        source_id = "TK-LOCAL-" + digest(identity)[:20].upper()
        concepts = [[alias.strip()[:100] for alias in line.split(",")[:8] if alias.strip()]
                    for line in data.pop("search_concepts").splitlines()[:8] if line.strip()]
        if use_groq:
            extraction = groq.ask("source extraction agent", "Extract up to 5 concept groups from the passage, "
                                  "with the primary material, practice or technique first. Put variants or translations "
                                  "of each concept in the same group. Preserve the source language. Do not infer undisclosed uses.",
                                  {"passage": data["passage"], "language": data["language"]}, SourceExtraction, 650)
            concepts = [[alias[:100] for alias in group[:8] if alias.strip()] for group in extraction.concepts[:8] if group]
        concepts = [group for group in concepts if group]
        source = Source(id=source_id, passage_type="contributed", concepts=concepts, **data)
        return registry.append("source", source.id, source.model_dump(mode="json"))

    return app
