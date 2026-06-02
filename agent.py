"""
agent.py — LLM-powered agent for query interpretation and visualization planning.

Uses OpenAI GPT-4o to:
1. Parse the user's natural language query into structured intent
2. Select the most appropriate visualization type
3. Decide which ClinicalTrials.gov fields/aggregations to use

Design principle: The LLM only does classification and planning — it never
fabricates data values. All actual numbers come from the ClinicalTrials.gov API.
This avoids hallucination on factual content.
"""

from __future__ import annotations
import json
import os
from typing import Any, Optional
from openai import AsyncOpenAI

client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))

# ── Intent schema the LLM must return ─────────────────────────────────────────

INTENT_SCHEMA = {
    "type": "object",
    "required": ["query_type", "viz_type", "aggregation", "entities", "interpretation"],
    "properties": {
        "query_type": {
            "type": "string",
            "enum": ["time_trend", "distribution", "comparison", "geographic", "network", "summary"],
            "description": "High-level category of the question"
        },
        "viz_type": {
            "type": "string",
            "enum": ["bar_chart", "grouped_bar_chart", "time_series", "scatter_plot", "histogram", "network_graph"],
            "description": "Most appropriate visualization type"
        },
        "aggregation": {
            "type": "string",
            "enum": ["by_phase", "by_year", "by_country", "by_sponsor", "by_intervention_type",
                     "by_status", "by_condition", "sponsor_drug_network", "drug_drug_network",
                     "enrollment_scatter", "by_study_type"],
            "description": "How to aggregate/group the trial data"
        },
        "entities": {
            "type": "object",
            "properties": {
                "drug_name": {"type": ["string", "null"]},
                "condition": {"type": ["string", "null"]},
                "sponsor": {"type": ["string", "null"]},
                "country": {"type": ["string", "null"]},
                "start_year": {"type": ["integer", "null"]},
                "end_year": {"type": ["integer", "null"]},
                "phases": {"type": ["array", "null"], "items": {"type": "string"}},
                "compare_items": {
                    "type": ["array", "null"],
                    "items": {"type": "string"},
                    "description": "For comparison queries: list of items being compared"
                }
            }
        },
        "title": {
            "type": "string",
            "description": "A concise, human-readable chart title"
        },
        "interpretation": {
            "type": "string",
            "description": "One sentence explaining how the query was interpreted"
        },
        "notes": {
            "type": ["string", "null"],
            "description": "Any assumptions made or caveats about this interpretation"
        }
    }
}

SYSTEM_PROMPT = """You are a clinical trial data analyst. Your job is to interpret natural language questions 
about clinical trials and produce a structured plan for retrieving and visualizing data from ClinicalTrials.gov.

Rules:
- You ONLY return valid JSON matching the schema. No prose, no markdown.
- You NEVER invent data values. You only plan what to retrieve and how to display it.
- Choose the visualization type that best answers the question:
  * time_trend questions → time_series
  * distribution questions (phases, types, status) → bar_chart or histogram  
  * comparison between two drugs/conditions → grouped_bar_chart
  * geographic questions → bar_chart (sorted by count)
  * network/relationship questions → network_graph
  * enrollment vs. something → scatter_plot
- Extract any named entities (drugs, conditions, sponsors, years) from the query AND from any 
  structured fields provided (drug_name, condition, etc.). Structured fields override query extraction.
- For comparison queries, populate compare_items with the items being compared.
- Always produce a clear, specific chart title.
"""


async def parse_query(
    query: str,
    drug_name: Optional[str] = None,
    condition: Optional[str] = None,
    sponsor: Optional[str] = None,
    country: Optional[str] = None,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    trial_phase: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Send the user query to GPT-4o and get back a structured intent plan.
    Returns the parsed JSON dict.
    """
    # Build a context block with any structured fields already provided
    structured_context = {}
    if drug_name:
        structured_context["drug_name"] = drug_name
    if condition:
        structured_context["condition"] = condition
    if sponsor:
        structured_context["sponsor"] = sponsor
    if country:
        structured_context["country"] = country
    if start_year:
        structured_context["start_year"] = start_year
    if end_year:
        structured_context["end_year"] = end_year
    if trial_phase:
        structured_context["trial_phase"] = trial_phase

    user_message = f'Query: "{query}"'
    if structured_context:
        user_message += f"\nStructured fields already provided: {json.dumps(structured_context)}"

    response = await client.chat.completions.create(
        model="gpt-4o",
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message}
        ]
    )

    raw = response.choices[0].message.content
    intent = json.loads(raw)

    # Merge structured fields: explicit params always win over LLM extraction
    entities = intent.get("entities", {})
    if drug_name:
        entities["drug_name"] = drug_name
    if condition:
        entities["condition"] = condition
    if sponsor:
        entities["sponsor"] = sponsor
    if country:
        entities["country"] = country
    if start_year:
        entities["start_year"] = start_year
    if end_year:
        entities["end_year"] = end_year
    if trial_phase:
        entities["phases"] = trial_phase
    intent["entities"] = entities

    return intent
