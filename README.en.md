# Process-Anomaly Root-Cause Analysis Agent

[![tests](https://github.com/borrisphc/analysis-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/borrisphc/analysis-agent/actions/workflows/tests.yml)

[Live Demo](https://rjdkvckicopuzm2dfhvnweqroi0qytvp.lambda-url.us-east-1.on.aws/en) | [Docker Hub](https://hub.docker.com/r/borris/analysis-agent) | [中文](README.md)

**Data science builds the checks, the Agent runs them, R&D confirms.**

![Home page: the Agent run on the left, the analysis report on the right](assets/home.en.png)

Built with LangGraph, RAG (FAISS, Cross-Encoder), FastAPI, React, Docker and AWS Lambda. All data is simulated.

## Objective

**Find the root cause of customer returns among 120 parameters, set a control limit, and assess the plant yield loss.**

Every returned unit passed outgoing inspection and cannot be traced to its unit data, so the problem line is compared with good lines.

| Step | By | What happens |
|---|---|---|
| 1. Compare lines | Agent | Compares the problem line with each of two good lines |
| 2. Remove noise and direction flips | Agent | Rules out parameters that vary too much on their own or shift in opposite directions |
| 3. Assess yield loss and trend | Agent | Assesses plant yield loss and trend after the user confirms the candidates |
| 4. Decide | R&D | Judges whether the result fits the physics and the yield loss is worth it |

## Evaluation

**26 of 27 runs correct (96%) against known answers.**

| Retrieval method | Right document delivered | Accuracy |
|---|---|---|
| Naive RAG | 56% (15/27) | 89% (24/27) |
| Rerank RAG | 78% (21/27) | 85% (23/27) |
| **CRAG** | **100% (27/27)** | **96% (26/27)** |

- **Method**: 9 questions across two simulated datasets, 3 runs each. The Agent uses grok-4.20-0309-reasoning; a different model judges the answers blind (LLM-as-a-judge).
- **Reviewer**: raised accuracy from 81% to 96%. The 81% is an estimate: in 5 of 27 runs, the first candidates submitted did not include the root cause, so those runs count as incorrect (22/27).

[Full evaluation report (in Chinese)](eval_reports/final_seeds_01_06.md)

## Architecture and workflow

**Example, "Find root cause": the Reviewer rejects the candidates once, and limits are evaluated only after the user confirms.**

```mermaid
sequenceDiagram
    participant R as Retriever
    participant C as CRAG
    participant A as Analyst
    participant T as Tools
    participant V as Reviewer
    participant W as Writer
    actor U as User
    U->>R: Ask a question
    R->>C: Retrieve knowledge
    C->>A: Deliver knowledge
    A->>T: Call tools
    T-->>A: Return data
    A->>V: Submit candidates
    V--xA: Reject candidates
    A->>V: Submit candidates
    V->>U: Accept candidates
    Note over U: Await confirmation
    U->>A: Reply
    A->>T: Call tools
    T-->>A: Return data
    A->>V: Submit conclusion
    V->>W: Accept conclusion
    W->>U: Deliver answer
```

| Design | Role | Code |
|---|---|---|
| Tool calling | Tools compute the statistics; decisions follow data-science rules | `tools/interface.py` |
| RAG | Searches the knowledge base and gives the matching method to the Analyst | `knowledge/index.py`, `orchestrator/nodes/crag.py` |
| Reviewer | Checks the Analyst's candidates and conclusions against tool output | `orchestrator/nodes/reviewer.py` |
| Guardrails | Code runs the limit evaluation only after the user confirms the candidates | `orchestrator/nodes/tools.py` |
| Human-in-the-loop | The user confirms the direction and adds knowledge beyond the data, such as physics | `orchestrator/graph.py` |
| Serverless deployment | The browser holds the run state; zero idle cost | `orchestrator/checkpoint.py` |

## Project structure

Dependency direction: `domain ← compute ← tools ← orchestrator ← shells`

| Path | Responsibility | Key files |
|---|---|---|
| `domain/` | Domain knowledge: parameters, inspection rules, simulated data, prompts | `synth.py`, `prompts.py` |
| `compute/` | Statistics | `compare.py` |
| `tools/` | The 6 analysis tools the Agent calls | `interface.py` |
| `orchestrator/` | LangGraph workflow and nodes | `graph.py`, `nodes/` |
| `knowledge/` | Knowledge base, vector index, retrieval | `index.py` |
| `analysis/` | Reference solution and acceptance checks for simulated data | `reference.py` |
| `shells/` | FastAPI backend, React frontend, MCP server | `api/main.py`, `web/src/App.tsx` |
| `scripts/` | Evaluation, knowledge-base build, model download | `eval_agent.py` |
| `tests/` | Automated tests | `test_orchestrator.py` |
| `demo_records/` | Full evaluation run records, replayed on the website | `replays.json` |
| `eval_reports/` | Evaluation reports | `final_seeds_01_06.md` |
| `deploy/` | Docker image build | `api/Dockerfile` |

## Getting started

### Docker

```
docker run --rm --memory=6g -p 8099:8080 borris/analysis-agent:latest
```

Open <http://localhost:8099/en>. Replays need no API key; for live analysis, enter a key in Settings.

### From source

Requires Python 3.12 and Node 22.18 or later.

```
python -m pip install -r requirements-dev.txt -c constraints.txt
python -m scripts.fetch_model
npm --prefix shells/web ci
npm --prefix shells/web run build
python -m uvicorn shells.api.main:app --port 8000
```

### Tests

```
python -m pytest -q
```
