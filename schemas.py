"""
schemas.py — Request/Response schema definitions for the ClinicalTrials Query-to-Visualization API.

INPUT SCHEMA
------------
Field           Type            Required    Description
-----           ----            --------    -----------
query           str             YES         Natural language question about clinical trials
drug_name       str             NO          Drug/intervention name to filter by (e.g. "Pembrolizumab")
condition       str             NO          Disease/condition to filter by (e.g. "lung cancer")
trial_phase     list[str]       NO          Phases to filter by (e.g. ["PHASE1", "PHASE2"])
sponsor         str             NO          Sponsor organization name
country         str             NO          Country code or name (e.g. "US", "United States")
start_year      int             NO          Filter trials starting from this year
end_year        int             NO          Filter trials up to this year
max_results     int             NO          Max trials to fetch (default: 100, max: 1000)

OUTPUT SCHEMA
-------------
visualization.type      str         Visualization type: bar_chart | grouped_bar_chart |
                                    time_series | scatter_plot | histogram | network_graph
visualization.title     str         Human-readable chart title
visualization.encoding  dict        Field-to-channel mapping (x, y, series, nodes, edges, etc.)
visualization.data      list[dict]  Data points; each may include a "citations" list
meta.query_interpretation   str     How the system interpreted the query
meta.filters_applied        dict    Filters sent to ClinicalTrials.gov API
meta.total_trials_fetched   int     Number of raw trial records retrieved
meta.source                 str     Always "clinicaltrials.gov"
meta.notes                  str     Any assumptions or caveats
"""

from __future__ import annotations
from typing import Any, Optional
from pydantic import BaseModel, Field


# ── Input ─────────────────────────────────────────────────────────────────────

class QueryRequest(BaseModel):
    query: str = Field(..., description="Natural language question about clinical trials")
    drug_name: Optional[str] = Field(None, description="Drug or intervention name")
    condition: Optional[str] = Field(None, description="Disease or condition")
    trial_phase: Optional[list[str]] = Field(
        None,
        description="List of phases: EARLY_PHASE1, PHASE1, PHASE2, PHASE3, PHASE4, NA"
    )
    sponsor: Optional[str] = Field(None, description="Sponsor organization name")
    country: Optional[str] = Field(None, description="Country name or 2-letter code")
    start_year: Optional[int] = Field(None, ge=1990, le=2030, description="Trial start year (from)")
    end_year: Optional[int] = Field(None, ge=1990, le=2030, description="Trial start year (to)")
    max_results: Optional[int] = Field(100, ge=1, le=1000, description="Max trials to retrieve")

    model_config = {
        "json_schema_extra": {
            "example": {
                "query": "How has the number of Pembrolizumab trials changed per year since 2015?",
                "drug_name": "Pembrolizumab",
                "start_year": 2015
            }
        }
    }


# ── Citation ───────────────────────────────────────────────────────────────────

class Citation(BaseModel):
    nct_id: str = Field(..., description="ClinicalTrials.gov trial ID (e.g. NCT01234567)")
    excerpt: str = Field(..., description="Exact field value or text from API response supporting this datum")
    field: Optional[str] = Field(None, description="Which API field the excerpt came from")


# ── Visualization ──────────────────────────────────────────────────────────────

class Encoding(BaseModel):
    x: Optional[dict[str, str]] = Field(None, description="X-axis field mapping")
    y: Optional[dict[str, str]] = Field(None, description="Y-axis field mapping")
    series: Optional[dict[str, str]] = Field(None, description="Series/color grouping field")
    nodes: Optional[dict[str, str]] = Field(None, description="Network graph nodes field")
    edges: Optional[dict[str, str]] = Field(None, description="Network graph edges field")
    size: Optional[dict[str, str]] = Field(None, description="Size/bubble encoding field")
    label: Optional[dict[str, str]] = Field(None, description="Label field")

    model_config = {"extra": "allow"}


class VisualizationSpec(BaseModel):
    type: str = Field(
        ...,
        description="One of: bar_chart, grouped_bar_chart, time_series, scatter_plot, histogram, network_graph"
    )
    title: str = Field(..., description="Human-readable chart title")
    encoding: Encoding = Field(..., description="Field-to-visual-channel mapping")
    data: list[dict[str, Any]] = Field(
        ...,
        description="Data points. Each point may contain a 'citations' list for deep traceability."
    )


# ── Meta ───────────────────────────────────────────────────────────────────────

class ResponseMeta(BaseModel):
    query_interpretation: str = Field(..., description="How the agent interpreted the user query")
    filters_applied: dict[str, Any] = Field(..., description="Filters sent to ClinicalTrials.gov")
    total_trials_fetched: int = Field(..., description="Number of raw trial records retrieved")
    source: str = Field(default="clinicaltrials.gov")
    notes: Optional[str] = Field(None, description="Assumptions, caveats, or limitations for this response")


# ── Top-level Response ─────────────────────────────────────────────────────────

class QueryResponse(BaseModel):
    visualization: VisualizationSpec
    meta: ResponseMeta

    model_config = {
        "json_schema_extra": {
            "example": {
                "visualization": {
                    "type": "time_series",
                    "title": "Pembrolizumab Trials Started Per Year (2015–2024)",
                    "encoding": {
                        "x": {"field": "year", "type": "temporal"},
                        "y": {"field": "trial_count", "type": "quantitative"}
                    },
                    "data": [
                        {
                            "year": 2015,
                            "trial_count": 12,
                            "citations": [
                                {
                                    "nct_id": "NCT02142738",
                                    "excerpt": "2015-06-12",
                                    "field": "startDate"
                                }
                            ]
                        }
                    ]
                },
                "meta": {
                    "query_interpretation": "User wants a year-over-year count of trials for Pembrolizumab since 2015",
                    "filters_applied": {"drug_name": "Pembrolizumab", "start_year": 2015},
                    "total_trials_fetched": 87,
                    "source": "clinicaltrials.gov",
                    "notes": "Only trials with a recorded startDate are included in the year buckets."
                }
            }
        }
    }


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
