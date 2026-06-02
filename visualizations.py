"""
visualizations.py — Data transformers that convert raw trial lists into
structured visualization specifications.

Each builder receives the list of normalized trial dicts (from clinicaltrials.py)
and the parsed intent (from agent.py), and returns a VisualizationSpec.

Deep citations: every data point includes a `citations` list with nct_id + excerpt,
so the frontend can trace each bar/point/node back to the underlying trial records.
"""

from __future__ import annotations
from collections import defaultdict
from typing import Any
from schemas import VisualizationSpec, Encoding, Citation


# ── Helpers ────────────────────────────────────────────────────────────────────

def _citation(trial: dict, field: str, value: Any) -> dict:
    return {
        "nct_id": trial["nct_id"],
        "excerpt": str(value),
        "field": field,
    }


# ── Bar Chart: count trials grouped by a single dimension ─────────────────────

def build_bar_chart(trials: list[dict], intent: dict) -> VisualizationSpec:
    aggregation = intent.get("aggregation", "by_phase")
    title = intent.get("title", "Trial Distribution")

    agg_map = {
        "by_phase": ("phase_label", "Phase"),
        "by_status": ("status", "Status"),
        "by_sponsor": ("sponsor_class", "Sponsor Class"),
        "by_study_type": ("study_type", "Study Type"),
        "by_country": (None, "Country"),      # special: multi-value field
        "by_intervention_type": (None, "Intervention Type"),  # special
        "by_condition": (None, "Condition"),   # special
    }

    field_key, label = agg_map.get(aggregation, ("phase_label", "Phase"))

    counts: dict[str, list[dict]] = defaultdict(list)

    if aggregation == "by_country":
        for t in trials:
            for c in t.get("countries", []):
                if c:
                    counts[c].append(t)
    elif aggregation == "by_intervention_type":
        for t in trials:
            for it in t.get("intervention_types", []):
                if it:
                    counts[it].append(t)
    elif aggregation == "by_condition":
        for t in trials:
            for cond in t.get("conditions", []):
                if cond:
                    counts[cond].append(t)
    else:
        for t in trials:
            val = t.get(field_key, "Unknown") or "Unknown"
            counts[val].append(t)

    # Sort descending by count, cap at top 20
    sorted_counts = sorted(counts.items(), key=lambda x: len(x[1]), reverse=True)[:20]

    data = []
    for group_val, group_trials in sorted_counts:
        citations = [_citation(t, field_key or aggregation, group_val) for t in group_trials[:5]]
        data.append({
            label.lower().replace(" ", "_"): group_val,
            "trial_count": len(group_trials),
            "citations": citations,
        })

    return VisualizationSpec(
        type="bar_chart",
        title=title,
        encoding=Encoding(
            x={"field": label.lower().replace(" ", "_"), "type": "nominal"},
            y={"field": "trial_count", "type": "quantitative", "label": "Number of Trials"},
        ),
        data=data,
    )


# ── Grouped Bar Chart: compare two items across a dimension ───────────────────

def build_grouped_bar_chart(trials: list[dict], intent: dict) -> VisualizationSpec:
    title = intent.get("title", "Comparison")
    compare_items = intent.get("entities", {}).get("compare_items", [])
    aggregation = intent.get("aggregation", "by_phase")

    if not compare_items or len(compare_items) < 2:
        # Fall back to bar chart if we can't split
        return build_bar_chart(trials, intent)

    item_a, item_b = compare_items[0], compare_items[1]

    def get_group_field(t: dict) -> str:
        if aggregation == "by_phase":
            return t.get("phase_label", "N/A") or "N/A"
        elif aggregation == "by_status":
            return t.get("status", "Unknown") or "Unknown"
        return t.get("phase_label", "N/A") or "N/A"

    def assign_series(t: dict) -> str | None:
        names = [n.lower() for n in t.get("intervention_names", [])]
        conditions = [c.lower() for c in t.get("conditions", [])]
        all_text = names + conditions
        if any(item_a.lower() in txt for txt in all_text):
            return item_a
        if any(item_b.lower() in txt for txt in all_text):
            return item_b
        return None

    # bucket[group_field][series] = list of trials
    buckets: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for t in trials:
        series = assign_series(t)
        if series:
            buckets[get_group_field(t)][series].append(t)

    all_groups = sorted(buckets.keys())
    data = []
    for group in all_groups:
        for series in [item_a, item_b]:
            group_trials = buckets[group][series]
            citations = [_citation(t, "intervention_names", series) for t in group_trials[:3]]
            data.append({
                "group": group,
                "series": series,
                "trial_count": len(group_trials),
                "citations": citations,
            })

    return VisualizationSpec(
        type="grouped_bar_chart",
        title=title,
        encoding=Encoding(
            x={"field": "group", "type": "nominal"},
            y={"field": "trial_count", "type": "quantitative", "label": "Number of Trials"},
            series={"field": "series", "type": "nominal", "label": "Item"},
        ),
        data=data,
    )


# ── Time Series: trials per year ───────────────────────────────────────────────

def build_time_series(trials: list[dict], intent: dict) -> VisualizationSpec:
    title = intent.get("title", "Trials Over Time")
    entities = intent.get("entities", {})
    start_year = entities.get("start_year") or 2000

    by_year: dict[int, list[dict]] = defaultdict(list)
    for t in trials:
        yr = t.get("start_year")
        if yr and yr >= start_year:
            by_year[yr].append(t)

    if not by_year:
        # No year data — fall back to bar
        return build_bar_chart(trials, intent)

    data = []
    for year in sorted(by_year.keys()):
        year_trials = by_year[year]
        citations = [_citation(t, "start_date", t.get("start_date", "")) for t in year_trials[:5]]
        data.append({
            "year": year,
            "trial_count": len(year_trials),
            "citations": citations,
        })

    return VisualizationSpec(
        type="time_series",
        title=title,
        encoding=Encoding(
            x={"field": "year", "type": "temporal", "label": "Year"},
            y={"field": "trial_count", "type": "quantitative", "label": "Number of Trials"},
        ),
        data=data,
    )


# ── Histogram: distribution of a continuous variable (e.g. enrollment) ────────

def build_histogram(trials: list[dict], intent: dict) -> VisualizationSpec:
    title = intent.get("title", "Enrollment Distribution")

    # Extract enrollment values
    values = [t["enrollment"] for t in trials if t.get("enrollment") and t["enrollment"] > 0]

    if not values:
        return build_bar_chart(trials, intent)

    # Create buckets
    import math
    max_val = max(values)
    num_bins = min(20, max(5, int(math.sqrt(len(values)))))
    bin_size = math.ceil(max_val / num_bins)

    bins: dict[str, list[dict]] = defaultdict(list)
    bin_trials: dict[str, list[dict]] = defaultdict(list)

    for t in trials:
        enroll = t.get("enrollment")
        if not enroll or enroll <= 0:
            continue
        bin_idx = int(enroll / bin_size)
        bin_label = f"{bin_idx * bin_size}–{(bin_idx + 1) * bin_size - 1}"
        bins[bin_label] = bins.get(bin_label, [])
        bins[bin_label].append(enroll)
        bin_trials[bin_label].append(t)

    data = []
    for bin_label in sorted(bins.keys(), key=lambda x: int(x.split("–")[0])):
        trial_list = bin_trials[bin_label]
        citations = [_citation(t, "enrollment", t.get("enrollment")) for t in trial_list[:3]]
        data.append({
            "bin": bin_label,
            "count": len(trial_list),
            "citations": citations,
        })

    return VisualizationSpec(
        type="histogram",
        title=title,
        encoding=Encoding(
            x={"field": "bin", "type": "ordinal", "label": "Enrollment Range"},
            y={"field": "count", "type": "quantitative", "label": "Number of Trials"},
        ),
        data=data,
    )


# ── Scatter Plot: enrollment vs. year (or similar 2D continuous) ──────────────

def build_scatter_plot(trials: list[dict], intent: dict) -> VisualizationSpec:
    title = intent.get("title", "Trial Enrollment vs. Start Year")

    data = []
    for t in trials:
        if not t.get("start_year") or not t.get("enrollment"):
            continue
        data.append({
            "year": t["start_year"],
            "enrollment": t["enrollment"],
            "phase": t.get("phase_label", "N/A"),
            "title": t.get("title", "")[:60],
            "citations": [_citation(t, "enrollment", t.get("enrollment"))],
        })

    if not data:
        return build_bar_chart(trials, intent)

    return VisualizationSpec(
        type="scatter_plot",
        title=title,
        encoding=Encoding(
            x={"field": "year", "type": "temporal", "label": "Start Year"},
            y={"field": "enrollment", "type": "quantitative", "label": "Enrollment Count"},
            series={"field": "phase", "type": "nominal", "label": "Phase"},
            label={"field": "title", "type": "nominal"},
        ),
        data=data,
    )


# ── Network Graph: sponsor ↔ drug or drug ↔ drug ─────────────────────────────

def build_network_graph(trials: list[dict], intent: dict) -> VisualizationSpec:
    title = intent.get("title", "Sponsor–Drug Network")
    aggregation = intent.get("aggregation", "sponsor_drug_network")

    nodes: dict[str, dict] = {}
    edges: dict[tuple, dict] = {}

    if aggregation == "drug_drug_network":
        # Edges between drugs that co-occur in the same trial
        for t in trials:
            drugs = [n for n in t.get("intervention_names", []) if n][:5]
            if len(drugs) < 2:
                continue
            for i in range(len(drugs)):
                for j in range(i + 1, len(drugs)):
                    d1, d2 = sorted([drugs[i], drugs[j]])
                    node_id_1 = f"drug:{d1}"
                    node_id_2 = f"drug:{d2}"
                    nodes[node_id_1] = {"id": node_id_1, "label": d1, "type": "drug"}
                    nodes[node_id_2] = {"id": node_id_2, "label": d2, "type": "drug"}
                    edge_key = (node_id_1, node_id_2)
                    if edge_key not in edges:
                        edges[edge_key] = {
                            "source": node_id_1,
                            "target": node_id_2,
                            "weight": 0,
                            "citations": [],
                        }
                    edges[edge_key]["weight"] += 1
                    if len(edges[edge_key]["citations"]) < 3:
                        edges[edge_key]["citations"].append(
                            _citation(t, "intervention_names", f"{d1} + {d2}")
                        )
    else:
        # Default: sponsor ↔ drug network
        for t in trials:
            sponsor = t.get("sponsor_name", "")
            if not sponsor:
                continue
            drugs = [n for n in t.get("intervention_names", []) if n][:3]
            if not drugs:
                continue

            sponsor_id = f"sponsor:{sponsor}"
            nodes[sponsor_id] = {
                "id": sponsor_id,
                "label": sponsor[:40],
                "type": "sponsor",
                "sponsor_class": t.get("sponsor_class", ""),
            }

            for drug in drugs:
                drug_id = f"drug:{drug}"
                nodes[drug_id] = {"id": drug_id, "label": drug[:40], "type": "drug"}
                edge_key = (sponsor_id, drug_id)
                if edge_key not in edges:
                    edges[edge_key] = {
                        "source": sponsor_id,
                        "target": drug_id,
                        "weight": 0,
                        "citations": [],
                    }
                edges[edge_key]["weight"] += 1
                if len(edges[edge_key]["citations"]) < 3:
                    edges[edge_key]["citations"].append(
                        _citation(t, "sponsor_name", sponsor)
                    )

    # Cap to top nodes by degree for readability
    node_degrees: dict[str, int] = defaultdict(int)
    for (src, tgt), e in edges.items():
        node_degrees[src] += e["weight"]
        node_degrees[tgt] += e["weight"]

    top_nodes = set(
        n for n, _ in sorted(node_degrees.items(), key=lambda x: x[1], reverse=True)[:50]
    )
    filtered_edges = [
        e for (src, tgt), e in edges.items()
        if src in top_nodes and tgt in top_nodes
    ]
    filtered_nodes = [v for k, v in nodes.items() if k in top_nodes]

    return VisualizationSpec(
        type="network_graph",
        title=title,
        encoding=Encoding(
            nodes={"field": "id", "label_field": "label", "type_field": "type"},
            edges={"source": "source", "target": "target", "weight": "weight"},
        ),
        data=[{
            "nodes": filtered_nodes,
            "edges": filtered_edges,
        }],
    )


# ── Router ─────────────────────────────────────────────────────────────────────

def build_visualization(trials: list[dict], intent: dict) -> VisualizationSpec:
    """Route to the correct builder based on intent viz_type."""
    viz_type = intent.get("viz_type", "bar_chart")
    builders = {
        "bar_chart": build_bar_chart,
        "grouped_bar_chart": build_grouped_bar_chart,
        "time_series": build_time_series,
        "histogram": build_histogram,
        "scatter_plot": build_scatter_plot,
        "network_graph": build_network_graph,
    }
    builder = builders.get(viz_type, build_bar_chart)
    return builder(trials, intent)
