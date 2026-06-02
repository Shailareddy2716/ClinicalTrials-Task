"""
generate_examples.py — Run this locally to produce real example JSON outputs.

Usage:
    pip install -r requirements.txt
    cp .env.example .env  # add your OPENAI_API_KEY
    python generate_examples.py
"""

import asyncio
import json
import os
from dotenv import load_dotenv

load_dotenv()

from agent import parse_query
from clinicaltrials import fetch_trials
from visualizations import build_visualization
from schemas import ResponseMeta

EXAMPLES = [
    {
        "id": 1,
        "description": "Time series — Pembrolizumab trials per year since 2015",
        "request": {
            "query": "How has the number of Pembrolizumab trials changed per year since 2015?",
            "drug_name": "Pembrolizumab",
            "start_year": 2015,
        },
    },
    {
        "id": 2,
        "description": "Bar chart — Phase distribution for lung cancer trials",
        "request": {
            "query": "How are lung cancer trials distributed across phases?",
            "condition": "lung cancer",
        },
    },
    {
        "id": 3,
        "description": "Grouped bar chart — Compare phases for Pembrolizumab vs Nivolumab",
        "request": {
            "query": "Compare phases for trials involving Pembrolizumab vs Nivolumab",
        },
    },
    {
        "id": 4,
        "description": "Geographic bar chart — Countries with most recruiting diabetes trials",
        "request": {
            "query": "Which countries have the most recruiting trials for diabetes?",
            "condition": "diabetes",
        },
    },
    {
        "id": 5,
        "description": "Network graph — Sponsor-drug network for breast cancer trials",
        "request": {
            "query": "Show a network of sponsors and drugs for breast cancer trials",
            "condition": "breast cancer",
        },
    },
]


async def generate_example(ex: dict) -> dict:
    req = ex["request"]
    print(f"\n[{ex['id']}] {ex['description']}")
    print(f"    Parsing intent...")

    intent = await parse_query(
        query=req["query"],
        drug_name=req.get("drug_name"),
        condition=req.get("condition"),
        sponsor=req.get("sponsor"),
        country=req.get("country"),
        start_year=req.get("start_year"),
        end_year=req.get("end_year"),
        trial_phase=req.get("trial_phase"),
    )
    print(f"    viz_type={intent.get('viz_type')}  aggregation={intent.get('aggregation')}")

    entities = intent.get("entities", {})
    drug = req.get("drug_name") or entities.get("drug_name")
    condition = req.get("condition") or entities.get("condition")
    compare_items = entities.get("compare_items", [])

    print(f"    Fetching trials...")
    if compare_items and len(compare_items) >= 2 and not drug and not condition:
        trials_a = await fetch_trials(drug_name=compare_items[0], max_results=100)
        trials_b = await fetch_trials(drug_name=compare_items[1], max_results=100)
        trials = trials_a + trials_b
    else:
        trials = await fetch_trials(
            drug_name=drug,
            condition=condition,
            start_year=req.get("start_year"),
            end_year=req.get("end_year"),
            max_results=200,
        )
    print(f"    Fetched {len(trials)} trials")

    viz = build_visualization(trials, intent)
    print(f"    Built {viz.type} with {len(viz.data)} data points")

    filters = {k: v for k, v in {
        "drug_name": drug,
        "condition": condition,
        "start_year": req.get("start_year"),
    }.items() if v}

    return {
        "example_id": ex["id"],
        "description": ex["description"],
        "request": req,
        "response": {
            "visualization": viz.model_dump(),
            "meta": {
                "query_interpretation": intent.get("interpretation", ""),
                "filters_applied": filters,
                "total_trials_fetched": len(trials),
                "source": "clinicaltrials.gov",
                "notes": intent.get("notes"),
            },
        },
    }


async def main():
    os.makedirs("examples", exist_ok=True)

    for ex in EXAMPLES:
        try:
            result = await generate_example(ex)
            path = f"examples/example_{ex['id']}_{result['response']['visualization']['type']}.json"
            with open(path, "w") as f:
                json.dump(result, f, indent=2)
            print(f"    Saved → {path}")
        except Exception as e:
            print(f"    ERROR: {e}")

    print("\n✅ All examples generated in examples/")


if __name__ == "__main__":
    asyncio.run(main())
