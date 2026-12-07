import logging
import os
import re
import time
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field

try:
    from databricks import sql as databricks_sql
except ImportError:  # pragma: no cover - handled gracefully when connector is absent
    databricks_sql = None  # type: ignore[assignment]

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

DEFAULT_TABLE = "retail_cat.sales.v_gold_timing_dashboard"
TABLE_NAME_PATTERN = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){2}$"
)
DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://localhost:10000",
    "http://127.0.0.1:10000",
]


def configure_logging() -> logging.Logger:
    """Configure application logging using LOG_LEVEL from environment."""
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    return logging.getLogger("databricks_timing_dashboard")


logger = configure_logging()


def _normalize_host(raw_host: Optional[str]) -> str:
    """Strip scheme and trailing slashes from a Databricks workspace hostname."""
    if not raw_host:
        return ""
    cleaned = raw_host.strip()
    for prefix in ("https://", "http://"):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix) :]
    return cleaned.rstrip("/")


def _parse_allowed_origins(raw_origins: Optional[str]) -> list[str]:
    """Parse comma-separated CORS origins with safe localhost defaults."""
    if not raw_origins or not raw_origins.strip():
        return list(DEFAULT_ALLOWED_ORIGINS)
    origins = [item.strip() for item in raw_origins.split(",") if item.strip()]
    return origins or list(DEFAULT_ALLOWED_ORIGINS)


def _validate_table_name(raw_table: Optional[str]) -> str:
    """Validate 3-part Unity Catalog identifier (catalog.schema.object)."""
    candidate = (raw_table or DEFAULT_TABLE).strip()
    if not TABLE_NAME_PATTERN.match(candidate):
        raise ValueError(
            "DATABRICKS_CATALOG_TABLE must be a valid 3-part identifier "
            "(catalog.schema.table_or_view)."
        )
    return candidate


class Settings(BaseModel):
    """Application settings loaded from environment variables."""

    databricks_host: str = Field(default="")
    databricks_http_path: str = Field(default="")
    databricks_token: str = Field(default="", repr=False)
    databricks_table: str = Field(default=DEFAULT_TABLE)
    allowed_origins: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWED_ORIGINS))
    query_timeout_seconds: int = Field(default=30, ge=5, le=300)

    @property
    def is_databricks_configured(self) -> bool:
        """Return True when all required Databricks connection variables are present."""
        return bool(
            self.databricks_host
            and self.databricks_http_path
            and self.databricks_token
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load and cache runtime settings from environment variables."""
    return Settings(
        databricks_host=_normalize_host(os.getenv("DATABRICKS_HOST")),
        databricks_http_path=(os.getenv("DATABRICKS_HTTP_PATH") or "").strip(),
        databricks_token=(os.getenv("DATABRICKS_TOKEN") or "").strip(),
        databricks_table=_validate_table_name(os.getenv("DATABRICKS_CATALOG_TABLE")),
        allowed_origins=_parse_allowed_origins(os.getenv("ALLOWED_ORIGINS")),
        query_timeout_seconds=int(os.getenv("DATABRICKS_QUERY_TIMEOUT", "30")),
    )


class TimingRecord(BaseModel):
    """Validated timing violation record returned by /timing-data."""

    model_config = ConfigDict(extra="allow")

    path_id: Optional[Any] = None
    timing_status: Optional[str] = None
    requires_change: int = Field(ge=0, le=1)
    route_impact: Optional[int] = None
    constraint_issue: Optional[int] = None
    data_delay_min: Optional[float] = None
    data_delay_max: Optional[float] = None
    data_delay_avg: Optional[float] = None
    datapath_contri: Optional[float] = None
    clkpath_contri: Optional[float] = None
    data_fanout_max: Optional[float] = None
    data_slew_avg: Optional[float] = None
    arrival_time: Optional[float] = None
    required_time: Optional[float] = None
    data_load_avg: Optional[float] = None
    clk_slew_min: Optional[float] = None
    clk_slew_max: Optional[float] = None
    skew: Optional[float] = None
    ingestion_ts: Optional[str] = None


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: str
    databricks_configured: bool
    connector_available: bool
    table: str


def _serialize_value(value: Any) -> Any:
    """Convert non-JSON-native SQL driver values into JSON-safe primitives."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


@contextmanager
def get_databricks_connection(settings: Settings) -> Iterator[Any]:
    """Open and cleanly close a Databricks SQL Warehouse connection."""
    if databricks_sql is None:
        raise RuntimeError(
            "databricks-sql-connector is not installed in the runtime environment."
        )
    if not settings.is_databricks_configured:
        raise ValueError(
            "Databricks connection settings are incomplete. "
            "Ensure DATABRICKS_HOST, DATABRICKS_HTTP_PATH, and DATABRICKS_TOKEN are set."
        )

    with databricks_sql.connect(
        server_hostname=settings.databricks_host,
        http_path=settings.databricks_http_path,
        access_token=settings.databricks_token,
        _socket_timeout=settings.query_timeout_seconds,
    ) as conn:
        yield conn


def fetch_timing_violations(
    settings: Settings,
    limit: int = 500,
    requires_change_only: bool = False,
) -> list[dict[str, Any]]:
    """Query timing violation records from the configured Databricks Gold view."""
    table_name = _validate_table_name(settings.databricks_table)

    where_clauses = ["timing_status = 'VIOLATION'"]
    if requires_change_only:
        where_clauses.append("(route_impact = 1 OR constraint_issue = 1)")

    query = f"""
        SELECT *,
               (CASE WHEN route_impact = 1 OR constraint_issue = 1 THEN 1 ELSE 0 END) AS requires_change
        FROM {table_name}
        WHERE {" AND ".join(where_clauses)}
        ORDER BY requires_change DESC, ingestion_ts DESC
        LIMIT {int(limit)}
    """

    start_time = time.perf_counter()
    with get_databricks_connection(settings) as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(query)
            columns = [col[0] for col in (cursor.description or [])]
            rows = cursor.fetchall()
        finally:
            cursor.close()

    elapsed_ms = (time.perf_counter() - start_time) * 1000
    logger.info(
        "Fetched %d timing violation records from %s in %.1f ms",
        len(rows),
        table_name,
        elapsed_ms,
    )

    records: list[dict[str, Any]] = []
    for row in rows:
        serialized = {
            col: _serialize_value(val) for col, val in zip(columns, row)
        }
        records.append(serialized)
    return records


def create_app(settings_override: Optional[Settings] = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    runtime_settings = settings_override or get_settings()

    application = FastAPI(
        title="Databricks Timing Dashboard",
        description=(
            "FastAPI serving layer for Azure Databricks Gold timing violation "
            "analytics from retail_cat.sales.v_gold_timing_dashboard."
        ),
        version="1.1.0",
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=runtime_settings.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
    )

    if STATIC_DIR.is_dir():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    templates = (
        Jinja2Templates(directory=str(TEMPLATES_DIR))
        if TEMPLATES_DIR.is_dir()
        else None
    )

    def _resolve_settings() -> Settings:
        return settings_override or get_settings()

    @application.get("/", response_class=HTMLResponse)
    def home(request: Request):
        """Serve the timing analytics dashboard UI."""
        if templates:
            return templates.TemplateResponse(
                request=request,
                name="index.html",
                context={"request": request},
            )
        return HTMLResponse("<h3>API is running</h3>")

    @application.get("/health", response_model=HealthResponse)
    def health_check(settings: Settings = Depends(_resolve_settings)) -> HealthResponse:
        """Report service readiness and configuration status without leaking secrets."""
        return HealthResponse(
            status="ok",
            databricks_configured=settings.is_databricks_configured,
            connector_available=databricks_sql is not None,
            table=settings.databricks_table,
        )

    @application.get("/timing-data", response_model=list[TimingRecord])
    def get_timing_data(
        limit: int = Query(
            default=500,
            ge=1,
            le=2000,
            description="Maximum number of violation rows to return (1-2000).",
        ),
        requires_change_only: bool = Query(
            default=False,
            description="Filter to records where route_impact = 1 or constraint_issue = 1.",
        ),
        settings: Settings = Depends(_resolve_settings),
    ) -> list[TimingRecord]:
        """Return timing violation records ordered by criticality and ingestion timestamp."""
        if not settings.is_databricks_configured:
            logger.warning("Request to /timing-data rejected: Databricks config missing")
            raise HTTPException(
                status_code=503,
                detail=(
                    "Databricks SQL Warehouse connection is not configured. "
                    "Set DATABRICKS_HOST, DATABRICKS_HTTP_PATH, and DATABRICKS_TOKEN."
                ),
            )

        if databricks_sql is None:
            logger.error("databricks-sql-connector package is missing")
            raise HTTPException(
                status_code=503,
                detail="Databricks SQL connector dependency is not available.",
            )

        try:
            raw_rows = fetch_timing_violations(
                settings=settings,
                limit=limit,
                requires_change_only=requires_change_only,
            )
            return [TimingRecord.model_validate(row) for row in raw_rows]
        except ValueError as exc:
            logger.warning("Configuration validation error: %s", exc)
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            logger.exception("Failed to query Databricks SQL Warehouse")
            raise HTTPException(
                status_code=502,
                detail="Failed to retrieve timing data from Databricks SQL Warehouse.",
            ) from exc

    logger.info(
        "Initialized Databricks Timing Dashboard (configured=%s, table=%s)",
        runtime_settings.is_databricks_configured,
        runtime_settings.databricks_table,
    )
    return application


app = create_app()
