# System Architecture & Azure Data Engineering Assessment

## 1. Visual Architecture Overview

![System Architecture Diagram](./architecture.svg)

```mermaid
flowchart LR
    subgraph EXT["Upstream Azure Data Platform (External — Not in Repository)"]
        direction LR
        SRC["Timing Reports / EDA Exports"]
        ADF["Azure Data Factory + ADLS Gen2"]
        BRONZE["Bronze Delta Table"]
        SILVER["Silver Delta Table"]
        GOLD["Gold View: retail_cat.sales.v_gold_timing_dashboard"]
        SQLWH["Azure Databricks SQL Warehouse"]

        SRC -.-> ADF -.-> BRONZE -.-> SILVER -.-> GOLD -.-> SQLWH
    end

    subgraph REPO["Implemented in This Repository (Serving & UI Layer)"]
        direction LR
        API["FastAPI Backend (main.py)"]
        UI["HTML/CSS/JS + Chart.js Dashboard"]
        USER["Engineering Browser"]

        SQLWH -->|databricks-sql-connector| API
        API -->|GET / & GET /timing-data| UI
        UI --> USER
    end
```

## 2. Implemented Components (Present in Repository)

| Layer | File(s) | Responsibility |
| --- | --- | --- |
| API & Serving | `main.py` | Loads env configuration (`Settings`), validates inputs/responses with Pydantic, queries Databricks SQL Warehouse via `databricks-sql-connector`, exposes `/`, `/health`, and `/timing-data`. |
| Presentation | `templates/index.html`, `static/style.css`, `static/script.js` | Renders KPI summary cards, 6 Data Path charts, 3 Clock Path charts, and a searchable Violation Records table with 60-second auto-refresh. |
| Packaging & Deploy | `Dockerfile`, `requirements.txt`, `runtime.txt`, `.dockerignore` | Containerizes the FastAPI app as a non-root user on Python 3.11 with health check and configurable `$PORT`. |
| Quality & Docs | `tests/test_app.py`, `.env.example`, `README.md` | Unit/integration tests (mocked Databricks SQL Warehouse), safe config template, and onboarding docs. |

## 3. End-to-End Azure Data Engineering Gap Analysis

If this repository is intended to showcase an **end-to-end Azure Data Engineering project**, only the **serving/visualization tier** is currently committed. The upstream data platform artifacts are **not present in this repository** and are assumed to exist externally in the target Azure environment:

| Expected Component | Current Status in Repo | Recommended Implementation |
| --- | --- | --- |
| **Azure Data Factory (ADF) Pipelines** | **Missing** | Add `infra/adf/` ARM/Bicep templates or exported ADF JSON pipelines for scheduled/event-driven ingestion from source storage into ADLS Gen2 Raw/Landing containers. |
| **Bronze Ingestion Notebooks** | **Missing** | Add `databricks/notebooks/01_bronze_ingestion.py` using Databricks Auto Loader (`cloudFiles`) or PySpark batch ingestion writing raw timing telemetry to Bronze Delta tables with `ingestion_ts`. |
| **Silver Transformation Notebooks** | **Missing** | Add `databricks/notebooks/02_silver_cleaning.py` to enforce schema, cast numeric metrics (`data_delay_*`, `skew`, `clk_slew_*`), deduplicate `path_id` records, and apply data quality expectations. |
| **Gold Layer & Delta Lake DDL/SQL** | **Missing** | Add `sql/03_gold_timing_view.sql` defining the Gold Delta tables and `CREATE OR REPLACE VIEW retail_cat.sales.v_gold_timing_dashboard` (and consider aligning the Unity Catalog namespace `retail_cat.sales` with the timing-analytics domain, e.g. `eda_cat.timing`). |
| **Databricks Asset Bundles (DAB) / CI-CD** | **Missing** | Add `databricks.yml` and `.github/workflows/` to automate notebook deployment, SQL linting, and `pytest` execution. |
