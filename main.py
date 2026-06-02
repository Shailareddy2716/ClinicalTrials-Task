"""
main.py — FastAPI application entry point.

Endpoints:
  POST /query        → Main query-to-visualization endpoint
  GET  /health       → Health check
  GET  /schema       → Returns documented request/response JSON schemas
"""

from __future__ import annotations
import os
import time
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from schemas import QueryRequest, QueryResponse, ResponseMeta, ErrorResponse
from agent import parse_query
from clinicaltrials import fetch_trials
from visualizations import build_visualization

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.getenv("OPENAI_API_KEY"):
        logger.warning("OPENAI_API_KEY not set — agent calls will fail")
    logger.info("ClinicalTrials Query-to-Visualization API started")
    yield
    logger.info("Shutting down")


app = FastAPI(
    title="ClinicalTrials Query-to-Visualization API",
    description=(
        "An AI-enabled backend that converts natural language questions about clinical trials "
        "into structured visualization specifications, backed by real ClinicalTrials.gov data."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Middleware: request timing ─────────────────────────────────────────────────

@app.middleware("http")
async def add_timing(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    elapsed = round(time.time() - start, 3)
    response.headers["X-Response-Time"] = f"{elapsed}s"
    return response


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.get("/health", tags=["Meta"])
async def health():
    return {"status": "ok", "service": "clinicaltrials-viz-agent"}


@app.get("/schema", tags=["Meta"])
async def schema():
    """Returns the full documented request and response JSON schemas."""
    return {
        "request_schema": QueryRequest.model_json_schema(),
        "response_schema": QueryResponse.model_json_schema(),
    }


@app.post(
    "/query",
    response_model=QueryResponse,
    responses={400: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    tags=["Agent"],
    summary="Convert a natural language clinical trial question into a visualization spec",
)
async def query_endpoint(request: QueryRequest) -> QueryResponse:
    """
    Main endpoint. Pipeline:
    1. LLM parses the query into structured intent (viz type, entities, aggregation)
    2. ClinicalTrials.gov API is called with extracted filters
    3. Raw trials are transformed into the chosen visualization spec
    4. Deep citations (nct_id + excerpt) are attached to every data point
    """

    logger.info(f"Query: {request.query!r} | drug={request.drug_name} condition={request.condition}")

    # ── Step 1: Parse intent ───────────────────────────────────────────────────
    try:
        intent = await parse_query(
            query=request.query,
            drug_name=request.drug_name,
            condition=request.condition,
            sponsor=request.sponsor,
            country=request.country,
            start_year=request.start_year,
            end_year=request.end_year,
            trial_phase=request.trial_phase,
        )
        logger.info(f"Intent: viz_type={intent.get('viz_type')} aggregation={intent.get('aggregation')}")
    except Exception as e:
        logger.error(f"Agent parse failed: {e}")
        raise HTTPException(status_code=500, detail=f"Query interpretation failed: {str(e)}")

    # ── Step 2: Extract entities & fetch trials ────────────────────────────────
    entities = intent.get("entities", {})

    # Explicit request params override LLM-extracted entities
    drug = request.drug_name or entities.get("drug_name")
    condition = request.condition or entities.get("condition")
    sponsor = request.sponsor or entities.get("sponsor")
    country = request.country or entities.get("country")
    start_year = request.start_year or entities.get("start_year")
    end_year = request.end_year or entities.get("end_year")
    phases = request.trial_phase or entities.get("phases")

    # For comparison queries, we may need to fetch two sets and merge
    compare_items = entities.get("compare_items", [])
    if compare_items and len(compare_items) >= 2 and not drug and not condition:
        # Try to detect if compare items are drugs or conditions and fetch both
        trials_a = await fetch_trials(
            drug_name=compare_items[0], max_results=request.max_results // 2
        )
        trials_b = await fetch_trials(
            drug_name=compare_items[1], max_results=request.max_results // 2
        )
        trials = trials_a + trials_b
    else:
        try:
            trials = await fetch_trials(
                drug_name=drug,
                condition=condition,
                sponsor=sponsor,
                trial_phase=phases,
                country=country,
                start_year=start_year,
                end_year=end_year,
                max_results=request.max_results,
            )
        except Exception as e:
            logger.error(f"ClinicalTrials.gov fetch failed: {e}")
            raise HTTPException(status_code=502, detail=f"ClinicalTrials.gov API error: {str(e)}")

    if not trials:
        raise HTTPException(
            status_code=404,
            detail="No trials found for the given query. Try broadening your search terms."
        )

    logger.info(f"Fetched {len(trials)} trials")

    # ── Step 3: Build visualization ────────────────────────────────────────────
    try:
        viz = build_visualization(trials, intent)
    except Exception as e:
        logger.error(f"Visualization build failed: {e}")
        raise HTTPException(status_code=500, detail=f"Visualization construction failed: {str(e)}")

    # ── Step 4: Build metadata ─────────────────────────────────────────────────
    filters_applied = {k: v for k, v in {
        "drug_name": drug,
        "condition": condition,
        "sponsor": sponsor,
        "country": country,
        "start_year": start_year,
        "end_year": end_year,
        "trial_phase": phases,
    }.items() if v}

    meta = ResponseMeta(
        query_interpretation=intent.get("interpretation", ""),
        filters_applied=filters_applied,
        total_trials_fetched=len(trials),
        notes=intent.get("notes"),
    )

    return QueryResponse(visualization=viz, meta=meta)


# ── Exception handlers ─────────────────────────────────────────────────────────

@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.detail},
    )


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "detail": str(exc)},
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
