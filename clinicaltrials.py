"""
clinicaltrials.py — Client for the ClinicalTrials.gov v2 Data API.

Docs: https://clinicaltrials.gov/data-api/api
Base: https://clinicaltrials.gov/api/v2/studies
"""

from __future__ import annotations
import httpx
from typing import Any, Optional

BASE_URL = "https://clinicaltrials.gov/api/v2/studies"

# Fields we always fetch — covers all viz types without over-fetching
DEFAULT_FIELDS = [
    "NCTId",
    "BriefTitle",
    "OverallStatus",
    "Phase",
    "StartDate",
    "CompletionDate",
    "Condition",
    "InterventionName",
    "InterventionType",
    "LeadSponsorName",
    "SponsorClass",
    "LocationCountry",
    "EnrollmentCount",
    "StudyType",
    "PrimaryOutcomeMeasure",
]


def _build_query_expr(
    drug_name: Optional[str],
    condition: Optional[str],
    sponsor: Optional[str],
) -> str:
    """Build the AREA[] query expression for ClinicalTrials.gov v2 API."""
    parts = []
    if drug_name:
        parts.append(f"AREA[InterventionName]{drug_name}")
    if condition:
        parts.append(f"AREA[ConditionSearch]{condition}")
    if sponsor:
        parts.append(f"AREA[LeadSponsorName]{sponsor}")
    return " AND ".join(parts) if parts else ""


def _build_filter_expr(
    trial_phase: Optional[list[str]],
    country: Optional[str],
    start_year: Optional[int],
    end_year: Optional[int],
) -> dict[str, str]:
    """Build filter params for the API."""
    filters: dict[str, str] = {}

    if trial_phase:
        # API expects comma-separated phase values
        phase_map = {
            "PHASE1": "PHASE1", "PHASE2": "PHASE2",
            "PHASE3": "PHASE3", "PHASE4": "PHASE4",
            "EARLY_PHASE1": "EARLY_PHASE1", "NA": "NA",
            # also accept human-readable
            "Phase 1": "PHASE1", "Phase 2": "PHASE2",
            "Phase 3": "PHASE3", "Phase 4": "PHASE4",
        }
        mapped = [phase_map.get(p, p) for p in trial_phase]
        filters["filter.advanced"] = f"AREA[Phase]{','.join(mapped)}"

    if country:
        filters["filter.geo"] = f"distance(0,0,20000)"  # wide net; filter in Python
        # We'll post-filter by country in Python — the API geo filter needs lat/lon

    if start_year or end_year:
        sy = f"{start_year}-01-01" if start_year else "1900-01-01"
        ey = f"{end_year}-12-31" if end_year else "2099-12-31"
        filters["filter.advanced"] = (
            filters.get("filter.advanced", "") +
            f" AND AREA[StartDate]RANGE[{sy},{ey}]"
        ).strip(" AND ")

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
    query_expr = _build_query_expr(drug_name, condition, sponsor)
    filter_params = _build_filter_expr(trial_phase, country, start_year, end_year)

    params: dict[str, Any] = {
        "format": "json",
        "pageSize": min(max_results, 1000),
        "fields": ",".join(DEFAULT_FIELDS),
    }

    if query_expr:
        params["query.term"] = query_expr

    # Merge filter params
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
                # Post-filter by country if specified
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

    # Interventions
    interventions = interventions_mod.get("interventions", [])
    intervention_names = [i.get("name", "") for i in interventions]
    intervention_types = list({i.get("type", "") for i in interventions})

    # Phases
    phases = design_mod.get("phases", [])

    # Countries
    locations = locations_mod.get("locations", [])
    countries = list({loc.get("country", "") for loc in locations if loc.get("country")})

    # Start date
    start_date_struct = status_mod.get("startDateStruct", {})
    start_date = start_date_struct.get("date", "")
    start_year = int(start_date[:4]) if start_date and len(start_date) >= 4 else None

    # Primary outcome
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
    """Return a clean human-readable phase label."""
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
