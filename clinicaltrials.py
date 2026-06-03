"""
clinicaltrials.py — Client for the ClinicalTrials.gov v2 Data API.

Docs: https://clinicaltrials.gov/data-api/api
Base: https://clinicaltrials.gov/api/v2/studies
"""

from __future__ import annotations
import httpx
from typing import Any, Optional

BASE_URL = "https://clinicaltrials.gov/api/v2/studies"


def _build_query_expr(
    drug_name: Optional[str],
    condition: Optional[str],
    sponsor: Optional[str],
    start_year: Optional[int],
    end_year: Optional[int],
) -> str:
    """Build the query.term expression for ClinicalTrials.gov v2 API."""
    parts = []
    if drug_name:
        parts.append(drug_name)
    if condition:
        parts.append(condition)
    if sponsor:
        parts.append(sponsor)
    if start_year:
        ey = end_year or 2099
        parts.append(f"AREA[StartDate]RANGE[{start_year}-01-01,{ey}-12-31]")
    return " AND ".join(parts) if parts else ""


def _build_filter_expr(
    trial_phase: Optional[list[str]],
) -> dict[str, str]:
    """Build filter params for the API."""
    filters: dict[str, str] = {}

    if trial_phase:
        phase_map = {
            "PHASE1": "PHASE1", "PHASE2": "PHASE2",
            "PHASE3": "PHASE3", "PHASE4": "PHASE4",
            "EARLY_PHASE1": "EARLY_PHASE1", "NA": "NA",
            "Phase 1": "PHASE1", "Phase 2": "PHASE2",
            "Phase 3": "PHASE3", "Phase 4": "PHASE4",
        }
        mapped = [phase_map.get(p, p) for p in trial_phase]
        filters["filter.phase"] = ",".join(mapped)

    return filters


async def fetch_trials(
    drug_name: Optional[str] = None,
    condition: Optional[str] = None,
    sponsor: Optional[str] = None,
    trial_phase: Optional[list[str]] = None,
    country: Optional[str] = None,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    max_results: int = 100,
) -> list[dict[str, Any]]:
    """
    Fetch trials from ClinicalTrials.gov v2 API.
    Returns a flat list of trial dicts with normalized field names.
    """
    query_expr = _build_query_expr(drug_name, condition, sponsor, start_year, end_year)
    filter_params = _build_filter_expr(trial_phase)

    params: dict[str, Any] = {
        "format": "json",
        "pageSize": min(max_results, 100),
    }

    if query_expr:
        params["query.term"] = query_expr

    params.update(filter_params)

    all_trials: list[dict[str, Any]] = []
    next_page_token: Optional[str] = None

    async with httpx.AsyncClient(timeout=30.0) as client:
        while len(all_trials) < max_results:
            if next_page_token:
                params["pageToken"] = next_page_token
            elif "pageToken" in params:
                del params["pageToken"]

            resp = await client.get(BASE_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()

            studies = payload.get("studies", [])
            if not studies:
                break

            for study in studies:
                trial = _normalize(study)
                if country and not _matches_country(trial, country):
                    continue
                all_trials.append(trial)
                if len(all_trials) >= max_results:
                    break

            next_page_token = payload.get("nextPageToken")
            if not next_page_token:
                break

    return all_trials


def _normalize(study: dict[str, Any]) -> dict[str, Any]:
    """Flatten the nested ClinicalTrials.gov v2 response into a clean dict."""
    proto = study.get("protocolSection", {})
    id_mod = proto.get("identificationModule", {})
    status_mod = proto.get("statusModule", {})
    design_mod = proto.get("designModule", {})
    sponsor_mod = proto.get("sponsorCollaboratorsModule", {})
    conditions_mod = proto.get("conditionsModule", {})
    interventions_mod = proto.get("armsInterventionsModule", {})
    locations_mod = proto.get("contactsLocationsModule", {})
    outcomes_mod = proto.get("outcomesModule", {})
    enrollment = design_mod.get("enrollmentInfo", {})

    interventions = interventions_mod.get("interventions", [])
    intervention_names = [i.get("name", "") for i in interventions]
    intervention_types = list({i.get("type", "") for i in interventions})

    phases = design_mod.get("phases", [])

    locations = locations_mod.get("locations", [])
    countries = list({loc.get("country", "") for loc in locations if loc.get("country")})

    start_date_struct = status_mod.get("startDateStruct", {})
    start_date = start_date_struct.get("date", "")
    start_year = int(start_date[:4]) if start_date and len(start_date) >= 4 else None

    primary_outcomes = outcomes_mod.get("primaryOutcomes", [])
    primary_outcome = primary_outcomes[0].get("measure", "") if primary_outcomes else ""

    lead_sponsor = sponsor_mod.get("leadSponsor", {})

    return {
        "nct_id": id_mod.get("nctId", ""),
        "title": id_mod.get("briefTitle", ""),
        "status": status_mod.get("overallStatus", ""),
        "phases": phases,
        "phase_label": _phase_label(phases),
        "start_date": start_date,
        "start_year": start_year,
        "completion_date": status_mod.get("completionDateStruct", {}).get("date", ""),
        "conditions": conditions_mod.get("conditions", []),
        "intervention_names": intervention_names,
        "intervention_types": intervention_types,
        "sponsor_name": lead_sponsor.get("name", ""),
        "sponsor_class": lead_sponsor.get("class", ""),
        "countries": countries,
        "enrollment": enrollment.get("count"),
        "study_type": design_mod.get("studyType", ""),
        "primary_outcome": primary_outcome,
    }


def _phase_label(phases: list[str]) -> str:
    if not phases:
        return "N/A"
    mapping = {
        "EARLY_PHASE1": "Early Phase 1",
        "PHASE1": "Phase 1",
        "PHASE2": "Phase 2",
        "PHASE3": "Phase 3",
        "PHASE4": "Phase 4",
        "NA": "N/A",
    }
    return " / ".join(mapping.get(p, p) for p in phases)


def _matches_country(trial: dict, country: str) -> bool:
    country_lower = country.lower()
    return any(country_lower in c.lower() for c in trial.get("countries", []))
