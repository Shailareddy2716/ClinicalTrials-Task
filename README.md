# ClinicalTrials Query-to-Visualization Agent

An AI-enabled backend that converts natural language questions about clinical trials into **structured visualization specifications**, backed by real [ClinicalTrials.gov](https://clinicaltrials.gov) data.

---

## Quick Start

### 1. Install dependencies

```bash
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
# Edit .env and set your OPENAI_API_KEY
```

### 3. Run the server

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### 4. Try it

```bash
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"query": "How has the number of Pembrolizumab trials changed per year since 2015?", "drug_name": "Pembrolizumab", "start_year": 2015}'
```

Interactive docs: http://localhost:8000/docs

---

## API Reference

### `POST /query`

**Request body:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `query` | string | ✅ | Natural language question about clinical trials |
| `drug_name` | string | ❌ | Drug/intervention name (e.g. "Pembrolizumab") |
| `condition` | string | ❌ | Disease or condition (e.g. "lung cancer") |
| `trial_phase` | string[] | ❌ | Phases: `EARLY_PHASE1`, `PHASE1`, `PHASE2`, `PHASE3`, `PHASE4`, `NA` |
| `sponsor` | string | ❌ | Sponsor organization name |
| `country` | string | ❌ | Country name or 2-letter code |
| `start_year` | integer | ❌ | Filter trials starting from this year (1990–2030) |
| `end_year` | integer | ❌ | Filter trials up to this year (1990–2030) |
| `max_results` | integer | ❌ | Max trials to fetch (default: 100, max: 1000) |

**Response body:**

```json
{
  "visualization": {
    "type": "bar_chart | grouped_bar_chart | time_series | scatter_plot | histogram | network_graph",
    "title": "Human-readable chart title",
    "encoding": {
      "x": {"field": "...", "type": "nominal|temporal|quantitative", "label": "..."},
      "y": {"field": "...", "type": "quantitative", "label": "..."},
      "series": {"field": "...", "type": "nominal"},
      "nodes": {"field": "id", "label_field": "label", "type_field": "type"},
      "edges": {"source": "source", "target": "target", "weight": "weight"}
    },
    "data": [
      {
        "<dimension_field>": "...",
        "trial_count": 42,
        "citations": [
          {
            "nct_id": "NCT01234567",
            "excerpt": "exact value from API field",
            "field": "api_field_name"
          }
        ]
      }
    ]
  },
  "meta": {
    "query_interpretation": "One sentence explaining how the query was interpreted",
    "filters_applied": {"drug_name": "...", "condition": "..."},
    "total_trials_fetched": 200,
    "source": "clinicaltrials.gov",
    "notes": "Any assumptions or caveats"
  }
}
```

**Visualization type reference:**

| Type | Used when | X axis | Y axis | Extra |
|------|-----------|--------|--------|-------|
| `time_series` | "per year", "over time", "trend" | year | trial_count | — |
| `bar_chart` | distributions, rankings, counts | category | trial_count | — |
| `grouped_bar_chart` | "compare X vs Y" | category | trial_count | series = item |
| `scatter_plot` | enrollment vs. time, 2D continuous | year | enrollment | series = phase |
| `histogram` | enrollment distribution, size distribution | bin range | count | — |
| `network_graph` | "network of", "relationship between" | — | — | nodes[], edges[] |

### `GET /health`

Returns `{"status": "ok"}`.

### `GET /schema`

Returns the full JSON Schema for request and response objects.

---

## Architecture

```
POST /query
     │
     ▼
[1] agent.parse_query()          ← GPT-4o classifies intent, extracts entities
     │  returns: viz_type, aggregation, entities, interpretation
     │
     ▼
[2] clinicaltrials.fetch_trials() ← ClinicalTrials.gov v2 API
     │  applies: drug/condition/phase/country/year filters
     │  returns: list of normalized trial dicts
     │
     ▼
[3] visualizations.build_visualization()  ← Pure Python transformer
     │  routes to correct builder by viz_type
     │  aggregates, groups, counts
     │  attaches deep citations to every data point
     │
     ▼
[4] QueryResponse                ← Structured JSON response
```

### Design decisions

**LLM only does planning, never data generation.**
GPT-4o is used exclusively to classify the query type, select a visualization, and extract named entities. It never invents trial counts or statistics. All numbers come from the live ClinicalTrials.gov API. This eliminates hallucination on factual content — the most common failure mode in AI data agents.

**Structured fields override LLM extraction.**
If the caller provides `drug_name="Pembrolizumab"` explicitly, that always wins over what the LLM extracted from the query text. This makes the system deterministic when the caller knows exactly what they want.

**Deep citations on every data point.**
Every bar, time bucket, node, and edge includes a `citations` array with `nct_id` and the exact field value from the API that contributed to it. This provides full source traceability down to the individual trial record.

**Comparison queries fetch two datasets and merge.**
When the LLM identifies a comparison query (e.g. "Drug A vs Drug B"), the system makes two separate API calls and merges the results, correctly assigning series labels. This avoids needing a complex single query.

**Network graph capped at top 50 nodes.**
Large networks become unreadable. Nodes are ranked by edge weight and the top 50 are kept. The weight reflects how many trials connect a sponsor–drug or drug–drug pair.

### Tradeoffs

| Decision | What we chose | What we traded off |
|----------|--------------|-------------------|
| LLM for classification | GPT-4o | Adds ~1–2s latency and API cost per query |
| ClinicalTrials.gov v2 API | Real live data | Max 1000 results per call; no SQL-style aggregation |
| Python-side aggregation | Simple, auditable | Means we fetch more records than strictly needed |
| Pydantic schemas | Type safety, auto-docs | Slightly more boilerplate |

---

## Example Runs

See the `examples/` folder for 5 real example queries with full JSON outputs:

| File | Query type | Visualization |
|------|-----------|---------------|
| `example_1_time_series.json` | Time trend | Time series — Pembrolizumab trials per year |
| `example_2_bar_chart.json` | Distribution | Bar chart — Lung cancer trials by phase |
| `example_3_grouped_bar_chart.json` | Comparison | Grouped bar — Pembrolizumab vs Nivolumab |
| `example_4_bar_chart_geo.json` | Geographic | Bar chart — Diabetes trials by country |
| `example_5_network_graph.json` | Network | Network graph — Breast cancer sponsor–drug network |

To regenerate examples with live data:
```bash
python generate_examples.py
```

---

## Limitations & Future Improvements

**Current limitations:**
- Max 1000 trials per query (ClinicalTrials.gov API page limit)
- Network graphs are capped at 50 nodes for readability
- No caching — every request hits the live API
- Geographic filtering is done post-fetch (API doesn't support country filtering natively in v2)
- Comparison queries require two API calls

**With more time I would add:**
- Redis caching with TTL (most queries are repeated for popular drugs)
- Streaming responses for large queries
- A `/batch` endpoint for multiple queries in one call
- Rate limiting and API key authentication
- Async parallel fetching for comparison queries
- Better handling of multi-condition queries ("lung cancer AND breast cancer")
- A lightweight React frontend to render the visualization specs

---

## Tools Used

- **Claude (Anthropic)** — Architecture design, code generation, and iteration
- **OpenAI GPT-4o** — Runtime query classification and entity extraction
- **ClinicalTrials.gov v2 API** — Authoritative data source
- **FastAPI + Pydantic** — API framework and schema validation
- **httpx** — Async HTTP client for ClinicalTrials.gov calls

**What was deliberately designed:**
- The clean separation between LLM planning and data fetching (anti-hallucination pattern)
- The deep citation schema attached to every data point
- The aggregation routing logic in `visualizations.py`
- The entity merging strategy (structured params override LLM extraction)

**What was generated and adapted:**
- Boilerplate FastAPI middleware and exception handlers
- Pydantic model definitions
- ClinicalTrials.gov field normalization logic
