# Azure Databricks Timing Analytics Dashboard

A FastAPI and Chart.js web application that connects to an **Azure Databricks SQL Warehouse** and visualizes static timing violation telemetry from the Unity Catalog Gold view `retail_cat.sales.v_gold_timing_dashboard`.

---

## Table of Contents

- [Project Overview](#project-overview)
- [Business Problem](#business-problem)
- [Architecture Diagram](#architecture-diagram)
- [Technology Stack](#technology-stack)
- [Project Workflow](#project-workflow)
- [End-to-End Data Engineering Scope & Missing Components](#end-to-end-data-engineering-scope--missing-components)
- [Installation Instructions](#installation-instructions)
- [Environment Variable Configuration](#environment-variable-configuration)
- [How to Run Locally](#how-to-run-locally)
- [API Endpoint Documentation](#api-endpoint-documentation)
- [Running Automated Tests](#running-automated-tests)
- [Screenshots](#screenshots)

---

## Project Overview

This repository implements the **serving and interactive visualization layer** for timing path violation data stored in Azure Databricks. A FastAPI backend queries the Gold-layer view `retail_cat.sales.v_gold_timing_dashboard` over `databricks-sql-connector`, prioritizes records requiring routing or constraint changes (`route_impact = 1` or `constraint_issue = 1`), and serves an interactive Chart.js dashboard with Data Path analysis, Clock Path analysis, KPI summaries, and a searchable Violation Records table.

---

## Business Problem

In semiconductor/VLSI Static Timing Analysis (STA) and high-volume hardware verification workflows, timing violation reports contain hundreds of path-level metrics across data paths (min/max/avg delay, fanout, slew, arrival vs. required time, capacitive load) and clock paths (clock slew, clock skew, clock vs. data contribution).

Reviewing raw tabular logs or static spreadsheets slows down root-cause triage:
- Critical violations that require immediate **routing changes** (`route_impact = 1`) or **constraint updates** (`constraint_issue = 1`) get buried among lower-priority violations.
- Engineers need fast visual separation between **Data Path** bottlenecks and **Clock Path** skew/slew anomalies.
- Downstream stakeholders need near-real-time access to the latest Databricks Gold view without manually running warehouse SQL queries.

This dashboard solves that by querying the curated Databricks Gold view on demand and surfacing prioritized violations in a browser-based analytics workspace with 60-second auto-refresh.

---

## Architecture Diagram

![System Architecture](docs/architecture.svg)

```mermaid
flowchart LR
    subgraph Upstream["Upstream Azure Data Platform (External / Not in Repo)"]
        SRC["Timing Telemetry Files"] -.-> ADF["Azure Data Factory + ADLS Gen2"]
        ADF -.-> LAKE["Databricks Medallion Delta (Bronze → Silver → Gold)"]
        LAKE -.-> WH["Databricks SQL Warehouse"]
    end

    subgraph App["This Repository (Serving & Dashboard)"]
        WH -->|"databricks-sql-connector (TLS)"| API["FastAPI App (main.py)"]
        API -->|"GET / & GET /timing-data"| UI["Dashboard UI (HTML / CSS / JS + Chart.js)"]
    end
```

See [docs/architecture.md](docs/architecture.md) for the full architectural breakdown.

---

## Technology Stack

- **Backend Framework:** Python 3.11, FastAPI (`0.110.0`), Uvicorn (`0.27.1`), Pydantic v2
- **Database Connectivity:** `databricks-sql-connector` (`3.5.0`) connecting to Azure Databricks SQL Warehouse
- **Templating & Config:** Jinja2 (`3.1.4`), `python-dotenv` (`1.0.1`)
- **Frontend:** HTML5, CSS3, Vanilla JavaScript, Chart.js (via CDN)
- **Containerization / PaaS:** Docker (`python:3.11-slim`), `runtime.txt` (`python-3.11.8`)

---

## Project Workflow

1. **Configuration Loading:** `main.py` loads Databricks SQL Warehouse connection parameters and CORS/logging settings from environment variables (`.env` in local development).
2. **Request Handling:**
   - `GET /` serves the dashboard HTML (`templates/index.html`) and static assets (`/static/style.css`, `/static/script.js`).
   - `GET /health` reports service readiness and whether Databricks credentials are configured (without exposing secrets).
   - `GET /timing-data` opens a managed Databricks SQL connection, queries `retail_cat.sales.v_gold_timing_dashboard` with `WHERE timing_status = 'VIOLATION'`, computes `requires_change`, sorts by `requires_change DESC, ingestion_ts DESC`, and returns validated JSON records.
3. **Client Rendering:** `static/script.js` fetches `/timing-data` on page load and every 60 seconds, computes KPI totals, and renders:
   - **Data Path View:** Data Delay (Min/Max/Avg), Path Contribution (%), Fanout, Data Slew, Arrival vs. Required Time, and Data Load.
   - **Clock Path View:** Clock vs. Data Contribution Doughnut, Skew Distribution, and Clock Slew (Min/Max).
   - **Violation Records View:** Searchable table with `Requires Change` priority badges and toggle filtering.

---

## End-to-End Data Engineering Scope & Missing Components

> **Important Note:** If you are evaluating this repository as an end-to-end Azure Data Engineering solution, please note that **only the FastAPI serving layer and frontend dashboard currently exist in this repository**. The upstream Azure Data Platform components are **not implemented in this repo** and must exist separately in your Azure Databricks workspace or be added:

| Component | Status in Repository | What Needs to Be Implemented |
| --- | --- | --- |
| **Azure Data Factory (ADF) Pipelines** | Missing | ADF pipeline JSON/Bicep definitions for ingesting raw timing reports into ADLS Gen2. |
| **Databricks Notebooks (Bronze/Silver/Gold)** | Missing | PySpark / SQL notebooks for Auto Loader ingestion (Bronze), schema cleansing & deduplication (Silver), and aggregation (Gold). |
| **Delta Lake DDL / SQL Scripts** | Missing | SQL scripts defining the Delta tables and `CREATE OR REPLACE VIEW retail_cat.sales.v_gold_timing_dashboard` (note: consider renaming the catalog/schema from `retail_cat.sales` to a timing-specific namespace such as `eda_cat.timing`). |
| **Infrastructure as Code & CI/CD** | Missing | Terraform/Bicep/Databricks Asset Bundles (`databricks.yml`) and GitHub Actions workflows for automated testing and deployment. |

---

## Installation Instructions

### Prerequisites

- Python **3.11** (matching `runtime.txt` and `Dockerfile`)
- Access to an **Azure Databricks SQL Warehouse** containing `retail_cat.sales.v_gold_timing_dashboard` (or a compatible view configured via `DATABRICKS_CATALOG_TABLE`)
- A Databricks Personal Access Token (PAT) or Service Principal OAuth token

### Local Setup

```bash
git clone https://github.com/sainarendrakolli/databricks_project.git
cd databricks_project

python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows (PowerShell):
# .\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

For running tests locally, install development dependencies:

```bash
pip install -r requirements-dev.txt
```

---

## Environment Variable Configuration

Copy `.env.example` to `.env` and fill in your Azure Databricks workspace values. **Never commit `.env` or real tokens to Git.**

```bash
cp .env.example .env
```

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `DATABRICKS_HOST` | Yes | `""` | Databricks workspace hostname without `https://` (e.g., `adb-1234567890123456.7.azuredatabricks.net`). |
| `DATABRICKS_HTTP_PATH` | Yes | `""` | SQL Warehouse HTTP path (e.g., `/sql/1.0/warehouses/xxxxxxxxxxxxxxxx`). |
| `DATABRICKS_TOKEN` | Yes | `""` | Databricks PAT or OAuth token with read access to the Gold view. |
| `DATABRICKS_CATALOG_TABLE` | No | `retail_cat.sales.v_gold_timing_dashboard` | Validated 3-part Unity Catalog identifier (`catalog.schema.object`). |
| `DATABRICKS_QUERY_TIMEOUT` | No | `30` | Socket/query timeout in seconds (`5`–`300`). |
| `ALLOWED_ORIGINS` | No | `http://localhost:8000,...` | Comma-separated list of allowed CORS origins. |
| `LOG_LEVEL` | No | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `PORT` | No | `10000` | Port used when running inside Docker/PaaS containers. |

---

## How to Run Locally

### Option 1: Uvicorn

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Open your browser to:
- Dashboard UI: `http://localhost:8000/`
- Interactive API Docs (Swagger UI): `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/health`

### Option 2: Docker

```bash
docker build -t databricks-timing-dashboard .
docker run --rm -p 10000:10000 --env-file .env databricks-timing-dashboard
```

Open `http://localhost:10000/`.

---

## API Endpoint Documentation

### `GET /`

Serves the interactive Timing Analytics Dashboard (`templates/index.html`).

- **Response:** `200 OK` (`text/html`)

### `GET /health`

Returns service health and configuration readiness without exposing credentials.

- **Response:** `200 OK` (`application/json`)

```json
{
  "status": "ok",
  "databricks_configured": true,
  "connector_available": true,
  "table": "retail_cat.sales.v_gold_timing_dashboard"
}
```

### `GET /timing-data`

Queries `retail_cat.sales.v_gold_timing_dashboard` for records where `timing_status = 'VIOLATION'`, computes `requires_change` (`1` if `route_impact = 1` or `constraint_issue = 1`, else `0`), and orders by `requires_change DESC, ingestion_ts DESC`.

#### Query Parameters

| Parameter | Type | Default | Constraints | Description |
| --- | --- | --- | --- | --- |
| `limit` | integer | `500` | `1 <= limit <= 2000` | Maximum number of violation rows returned. |
| `requires_change_only` | boolean | `false` | `true` / `false` | When `true`, returns only rows where `route_impact = 1` or `constraint_issue = 1`. |

#### Example Request

```bash
curl "http://localhost:8000/timing-data?limit=100&requires_change_only=false"
```

#### Example Response (`200 OK`)

```json
[
  {
    "path_id": 101,
    "timing_status": "VIOLATION",
    "requires_change": 1,
    "route_impact": 1,
    "constraint_issue": 0,
    "data_delay_min": 1.12,
    "data_delay_max": 3.45,
    "data_delay_avg": 2.28,
    "datapath_contri": 72.5,
    "clkpath_contri": 27.5,
    "data_fanout_max": 16,
    "data_slew_avg": 0.14,
    "arrival_time": 4.92,
    "required_time": 4.20,
    "data_load_avg": 38.4,
    "clk_slew_min": 0.05,
    "clk_slew_max": 0.09,
    "skew": 0.18,
    "ingestion_ts": "2026-01-31T10:15:00"
  }
]
```

#### Error Responses

- `422 Unprocessable Entity`: Invalid query parameters (e.g., `limit=0` or `limit=5000`).
- `502 Bad Gateway`: Databricks SQL Warehouse query or connectivity error.
- `503 Service Unavailable`: Missing Databricks environment variables or missing SQL connector package.

---

## Running Automated Tests

All backend tests mock the Databricks SQL Warehouse so they run offline without live credentials:

```bash
# With pytest (when requirements-dev.txt is installed):
pytest -v

# Or using Python's built-in unittest runner (zero extra test dependencies):
python -m unittest discover -s tests -v
```

---

## Screenshots

> Add live screenshots captured from your running dashboard under `docs/screenshots/` once connected to your Databricks SQL Warehouse:
>
> - `docs/screenshots/data-path-view.png` — Data Path Analysis (6 distribution charts + KPI summary)
> - `docs/screenshots/clock-path-view.png` — Clock Path Analysis (Contribution doughnut, Skew, Clock Slew)
> - `docs/screenshots/violation-records.png` — Searchable Violation Records table
