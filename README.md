# IKS Prior Art Lab

RV College of Engineering · Indian Knowledge System (HS271TA) · Semester VII

This prototype implements the approved project **Agentic AI for Safeguarding Traditional Knowledge**. It compares a patent claim with public records of Indian traditional knowledge, shows which claim elements overlap, and records supported findings for human review. The project covers Unit V’s safeguarding topic and includes examples from Unit IV’s Ayurveda, yoga, and water management topics.

## Run on Windows

From the project directory in PowerShell, with Python 3.12 or 3.13 installed:

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m uvicorn iks.app:create_app --factory --host 127.0.0.1 --port 8000
```

Open [the screening app](http://127.0.0.1:8000). If the workspace already has `.venv` with the dependencies installed, start with the last command. On macOS or Linux, replace `& .\.venv\Scripts\python.exe` with `.venv/bin/python`.

### Enable Groq

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `GROQ_API_KEY` in `.env`, then restart the server. The app selects **Groq** when a key is configured. You can switch to **Offline demo** at any time. The default model is `openai/gpt-oss-20b`, which Groq lists on its free tier. A report typically uses three Groq calls. The planner can run one additional comparison and verification cycle. Account-level limits apply. [API keys](https://console.groq.com/keys) · [Model details](https://console.groq.com/docs/model/openai/gpt-oss-20b) · [Rate limits](https://console.groq.com/docs/rate-limits)

Use public patent claims and public source passages. Groq mode sends the claim and selected passages to Groq. Offline demo mode uses local rules. The app stores saved reports and source versions in `.runtime/registry.sqlite3`. `.env` and `.runtime/` are ignored by Git.

### Optional local semantic search

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements-semantic.txt
```

Set `IKS_DENSE_SEARCH=1` in `.env` and restart. The first search downloads the multilingual MiniLM model into `.runtime/models`. Later searches combine local multilingual embeddings with lexical and concept scoring. The screening report displays the strategy used, including a notice if the model is unavailable. The default retrieval path uses a curated English, Hindi, Tamil, and Sanskrit-term vocabulary. Groq can also translate and expand the search terms from the claim. [FastEmbed supported models](https://qdrant.github.io/fastembed/examples/Supported_Models/)

### Optional EPO patent search

Register an OPS app, put its consumer key and secret in `.env`, and restart. Select **Search EPO patents** in the form to retrieve related publication titles, numbers, and dates. The source comparison still uses passages from the local traditional-knowledge corpus. The demo includes linked patent records for the three historical cases. [EPO Open Patent Services](https://www.epo.org/en/searching-for-patents/data/web-services/ops)

## Classroom demo

1. Load **Turmeric wound care** and run screening. Open the linked document from the report, then expand **Agent activity** to see how the finding was checked.
2. Load **Neem and plant fungi**. Open **Claim elements needing more evidence** to see the extraction solvent and emulsifying surfactant highlighted. Compare the patent priority date with the later EPO decision, which discusses an earlier reference.
3. Open **Evidence registry** and select **Version history**. Repeat a saved screening of the same claim to see the next version, its UTC timestamp, and hash. Download a report or registry version as JSON.
4. Under **More sample claims**, try the Tamil example and the turmeric packaging control. The control shares an ingredient with the historical case and has a different use.
5. Open **Evaluation** and run the benchmark. It runs nine bundled cases and reports precision, recall, citation accuracy, and prediction counts.

Add public source passages from **Source library**, with a URL and page or section for attribution. For offline screening, put the primary subject on the first line of **Search concepts** and a use or feature on each following line. Separate aliases with commas. In Groq mode the app can extract these concept groups from the passage. The passage is labelled as a contribution. Re-submit the same URL and locator to add an updated version. Publication dates describe the linked document, while the historical context field can describe the earlier practice.

## LangGraph workflow

```mermaid
flowchart LR
    Start --> Planner
    Planner --> Extraction
    Extraction --> Retrieval
    Retrieval --> Comparison
    Comparison --> Verification
    Verification -->|Accepted or retry used| Report
    Verification -->|No accepted finding, retry available| Planner
    Planner -->|Broadened search| Retrieval
    Report --> Registry
```

- **Planner** routes the initial pass and can broaden retrieval once if no finding passes verification.
- **Extraction** turns a claim into a structured record of subject, use, limitations, and search terms. The source intake can also structure new traditional-knowledge passages.
- **Retrieval** ranks the corpus using the structured search terms and records publication chronology. Optional EPO results appear as related patent records.
- **Comparison** proposes claim-to-source matches, exact supporting text spans, and limitations requiring further evidence.
- **Verification** checks source IDs and exact passage text in Python, then independently assesses the proposed overlap with Groq in live mode.
- **Report and registry** show the evidence and steps for review. Saved source and finding records use an append-only version history in SQLite. SHA-256 links each version to the previous one and detects changes to the stored chain during review. The hashes are local and have no external timestamp or signature.

The source catalog uses public summaries and teaching examples. Historical summaries point to prior material and have their own publication dates. The workflow flags potential overlap for expert review. See the [CSIR overview of the TKDL and patent-office access arrangements](https://www.csir.res.in/en/csir-success-stories/indias-traditional-knowledge-and-role-csirs-tkdl).

## Reproduce the evaluation

```powershell
& .\.venv\Scripts\python.exe -m iks.evaluation --output evaluation-output.json
& .\.venv\Scripts\python.exe -m iks.evaluation --mode groq --case turmeric --output evaluation-output-groq.json
& .\.venv\Scripts\python.exe -m iks.evaluation --mode groq --pause 30 --output evaluation-output-groq.json
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The evaluation uses an explicitly labelled, bundled corpus and the same completed cases for each method. It compares top-hit keyword search, single-pass retrieval and comparison, and the LangGraph workflow. In offline demo mode the single-pass comparison uses a heuristic. `--mode groq` uses the same live model for the single-pass and agentic comparisons. `--pause` spaces out cases to help stay within the free-tier quota. Cases interrupted by provider errors are reported in the output and omitted from all method totals.

Precision and recall are micro-averaged over predicted claim–source pairs. Citation accuracy is the fraction of emitted citations that use the expected source ID and match both the claim text and stored passage. The nine-case set is small and has curated retrieval vocabulary. Its scores measure prototype behaviour on those cases. The JSON output includes expected and predicted IDs for each case so the team can reproduce the counts.

## Project files

| Path | Purpose |
| --- | --- |
| `iks/workflow.py` | LangGraph state, routing, and report generation |
| `iks/agents.py` · `iks/providers.py` | Agent prompts, citation verification, Groq and EPO integrations |
| `iks/corpus.py` · `data/` | Retrieval, bibliography, and labelled cases |
| `iks/registry.py` | Versioned local storage and hash-chain checks |
| `iks/app.py` · `static/` | FastAPI and the browser interface |
| `iks/evaluation.py` · `tests/` | Benchmark and regression checks |

The running server exposes [interactive API documentation](http://127.0.0.1:8000/docs) and the [generated LangGraph diagram definition](http://127.0.0.1:8000/api/workflow).

### Historical case records

- Turmeric US5401504A. [Original patent](https://patents.google.com/patent/US5401504A/en) · [WIPO case study](https://www.wipo.int/export/sites/www/tk/en/docs/use-of-turmeric-in-wound-healing-e.pdf) · [India’s WTO statement](https://e-trips.wto.org/En/CouncilMinuteNotifications/Intervention/12509)
- Neem EP0436257B1. [Original patent](https://patents.google.com/patent/EP0436257B1/en) · [EPO Board of Appeal decision](https://www.epo.org/boards-of-appeal/decisions/pdf/t010416eu1.pdf)
- Basmati US5663484A. [Original patent](https://patents.google.com/patent/US5663484A/en) · [Re-examination certificate](https://patents.google.com/patent/US5663484C1/en) · [APEDA profile](https://apeda.gov.in/BasmatiRice)
