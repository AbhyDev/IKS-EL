import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from iks.app import create_app
from iks.corpus import SearchIndex, load_catalog
from iks.providers import EpoSearch, GroqModel


class ProjectTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.examples = {case.id: case for case in load_catalog()[1]}

    def request(self, name, **fields):
        case = self.examples[name]
        return {"claim": case.claim, "patent_id": case.patent_id, **fields}

    def app(self, **providers):
        return TestClient(create_app(self.root, index=SearchIndex(), **providers))

    def test_historical_match_is_versioned_and_tampering_is_detected(self):
        app = self.app()
        first = app.post("/api/analyze", json=self.request("neem")).json()
        self.assertEqual(first["findings"][0]["evidence"]["chronology"], "no_claim_date")
        self.assertEqual(first["findings"][0]["evidence"]["source"]["id"], "TK-NEEM")
        second = app.post("/api/analyze", json=self.request("neem", priority_date="1989-12-26")).json()
        self.assertEqual(second["findings"][0]["evidence"]["chronology"], "on_or_after_date")
        self.assertEqual(second["registry"]["version"], 2)
        records = app.get("/api/registry/finding", params={"q": "EMULSIFYING"}).json()
        self.assertEqual(len(records), 1)
        endpoint = "/api/registry/finding/" + first["registry"]["record_id"]
        self.assertTrue(app.get(endpoint).json()["integrity_ok"])
        with closing(sqlite3.connect(self.root / "registry.sqlite3")) as db, db:
            db.execute("UPDATE versions SET payload=? WHERE kind='finding' AND version=1", ("{}",))
        self.assertFalse(app.get(endpoint).json()["integrity_ok"])

    def test_control_claim_retries_once_and_creates_no_finding(self):
        app = self.app()
        report = app.post("/api/analyze", json=self.request("turmeric-control")).json()
        self.assertEqual(report["status"], "no_overlap")
        self.assertEqual(sum(event["agent"] == "Planner" for event in report["trace"]), 2)
        self.assertEqual(app.get("/api/registry/finding").json(), [])

    def test_contributed_source_can_be_retrieved_in_offline_demo(self):
        app = self.app()
        payload = {"title": "Traditional rounded roof", "publisher": "Example public archive", "language": "English",
                   "url": "https://example.org/roof", "locator": "Page 8", "passage": "The builders made a terracotta roof with curved tiles.",
                   "search_concepts": "roof, roofing\ncurved tiles, rounded tiles", "published_on": "1980-01-01"}
        one = app.post("/api/sources", json=payload)
        self.assertEqual(one.status_code, 201, one.text)
        again = app.post("/api/sources", json=payload).json()
        self.assertEqual(again["version"], 1)
        report = app.post("/api/analyze", json={"claim": "A roof made from terracotta and curved tiles.", "priority_date": "2020-01-01"}).json()
        self.assertEqual(report["findings"][0]["evidence"]["source"]["id"], again["record_id"])
        self.assertEqual(report["findings"][0]["evidence"]["chronology"], "before_date")

    def test_groq_adapter_and_verifier_reject_manufactured_quotes(self):
        calls = []
        def provider(request):
            payload = json.loads(request.content)
            schema = payload["response_format"]["json_schema"]
            self.assertEqual(request.headers["Authorization"], "Bearer fake-test-key")
            self.assertTrue(schema["strict"])
            calls.append(schema["name"])
            if schema["name"] == "Extraction":
                content = {"language": "English", "english_summary": "Turmeric for wound healing.", "subjects": ["turmeric"],
                           "uses": ["wound healing"], "limitations": ["powder"], "search_terms": ["turmeric", "wound healing"]}
            elif schema["name"] == "Comparison":
                content = {"findings": [
                    {"source_id": "TK-TURMERIC", "claim_quote": "wound healing in a patient by administering an effective amount of turmeric powder", "source_quote": "use of turmeric for wound healing",
                     "explanation": "Historical overlap in use.", "missing_elements": ["Powder form"], "strength": "partial"},
                    {"source_id": "TK-TURMERIC", "claim_quote": "turmeric powder", "source_quote": "a manufactured source quote",
                     "explanation": "Made up.", "missing_elements": [], "strength": "partial"},
                ]}
            else:
                content = {"checks": [{"source_id": "TK-TURMERIC", "supported": True, "reason": "The catalog supports the overlapping use."}]}
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})

        model = GroqModel("fake-test-key", "openai/gpt-oss-20b", httpx.Client(transport=httpx.MockTransport(provider)))
        app = self.app(groq=model)
        report = app.post("/api/analyze", json=self.request("turmeric", mode="groq")).json()
        self.assertEqual(calls, ["Extraction", "Comparison", "Verification"])
        self.assertEqual(len(report["findings"]), 1)
        self.assertEqual(len(report["rejected"]), 1)
        self.assertNotEqual(report["rejected"][0]["finding"]["source_quote"], report["findings"][0]["finding"]["source_quote"])

    def test_missing_key_and_rate_limit_are_reported(self):
        no_key = self.app(groq=GroqModel("", "openai/gpt-oss-20b"))
        self.assertEqual(no_key.post("/api/analyze", json=self.request("turmeric", mode="groq")).status_code, 503)
        limiter = httpx.MockTransport(lambda _req: httpx.Response(429, headers={"Retry-After": "15"}))
        model = GroqModel("test", "openai/gpt-oss-20b", httpx.Client(transport=limiter))
        response = self.app(groq=model).post("/api/analyze", json=self.request("turmeric", mode="groq"))
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "15")

    def test_epo_search_uses_oauth_and_parses_publication(self):
        def provider(request):
            if request.url.path.endswith("accesstoken"):
                self.assertIn(b"grant_type=client_credentials", request.content)
                return httpx.Response(200, json={"access_token": "test-token", "expires_in": "1200"})
            self.assertEqual(request.headers["Authorization"], "Bearer test-token")
            self.assertIn('ta all "neem"', request.url.params["q"])
            return httpx.Response(200, text="""<results><exchange-document country="EP" doc-number="0436257" kind="B1">
              <publication-reference><document-id><date>19940914</date></document-id></publication-reference>
              <invention-title lang="en">Plant fungi control</invention-title></exchange-document></results>""")
        epo = EpoSearch("demo-key", "demo-secret", httpx.Client(transport=httpx.MockTransport(provider)))
        app = self.app(epo=epo)
        report = app.post("/api/analyze", json=self.request("neem", search_patents=True)).json()
        self.assertEqual(report["patents"][0]["patent_id"], "EP0436257B1")
        self.assertEqual(report["patents"][0]["publication_date"], "1994-09-14")

    def test_benchmark_measures_all_methods_on_same_cases(self):
        app = self.app()
        benchmark = app.get("/api/evaluation").json()
        self.assertEqual(benchmark["case_count"], 9)
        self.assertEqual(len(benchmark["methods"]), 3)
        self.assertEqual(benchmark["methods"][2]["true_positives"], 6)
        self.assertEqual(benchmark["methods"][2]["false_positives"], 0)
