import json
import unittest
from datetime import datetime
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, patch

import anyio

import main


async def _asgi_request(
    app: Any,
    method: str,
    path: str,
    query_string: str = "",
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Execute an HTTP request directly against an ASGI app without needing httpx."""
    raw_headers: list[tuple[bytes, bytes]] = [
        (b"host", b"testserver"),
        *((k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()),
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("latin-1"),
        "query_string": query_string.encode("latin-1"),
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    status_code = 500
    response_headers: dict[str, str] = {}
    body_chunks: list[bytes] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status_code, response_headers
        if message["type"] == "http.response.start":
            status_code = message["status"]
            response_headers = {
                k.decode("latin-1").lower(): v.decode("latin-1")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    return status_code, response_headers, b"".join(body_chunks)


def call_app(
    app: Any,
    method: str,
    path: str,
    query_string: str = "",
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Synchronous wrapper around _asgi_request."""
    return anyio.run(_asgi_request, app, method, path, query_string, headers)


def _configured_settings(**overrides: Any) -> main.Settings:
    defaults = {
        "databricks_host": "adb-1234567890.1.azuredatabricks.net",
        "databricks_http_path": "/sql/1.0/warehouses/test-wh",
        "databricks_token": "dapi-fake-test-token",
        "databricks_table": main.DEFAULT_TABLE,
        "allowed_origins": ["http://localhost:8000"],
        "query_timeout_seconds": 30,
    }
    defaults.update(overrides)
    return main.Settings(**defaults)


class TestConfigurationHelpers(unittest.TestCase):
    def test_normalize_host_strips_scheme_and_trailing_slash(self) -> None:
        self.assertEqual(
            main._normalize_host("https://adb-123.4.azuredatabricks.net/"),
            "adb-123.4.azuredatabricks.net",
        )
        self.assertEqual(
            main._normalize_host("http://adb-123.4.azuredatabricks.net"),
            "adb-123.4.azuredatabricks.net",
        )
        self.assertEqual(main._normalize_host(None), "")

    def test_validate_table_name_accepts_three_part_name(self) -> None:
        self.assertEqual(
            main._validate_table_name("retail_cat.sales.v_gold_timing_dashboard"),
            "retail_cat.sales.v_gold_timing_dashboard",
        )

    def test_validate_table_name_rejects_sql_injection(self) -> None:
        with self.assertRaises(ValueError):
            main._validate_table_name("retail_cat.sales.tbl; DROP TABLE users")
        with self.assertRaises(ValueError):
            main._validate_table_name("only_two.parts")

    def test_settings_repr_hides_token(self) -> None:
        settings = _configured_settings(databricks_token="super-secret-pat-value")
        self.assertNotIn("super-secret-pat-value", repr(settings))


class TestDashboardRoutes(unittest.TestCase):
    def test_home_renders_dashboard_html(self) -> None:
        app = main.create_app(_configured_settings())
        status, headers, body = call_app(app, "GET", "/")
        html = body.decode("utf-8")

        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn("Timing Analytics Dashboard", html)
        self.assertIn("/static/script.js", html)
        self.assertIn("dataDelayChart", html)
        self.assertIn("clockSlewChart", html)

    def test_static_assets_served(self) -> None:
        app = main.create_app(_configured_settings())
        status_css, _, body_css = call_app(app, "GET", "/static/style.css")
        status_js, _, body_js = call_app(app, "GET", "/static/script.js")

        self.assertEqual(status_css, 200)
        self.assertIn("--sidebar-width", body_css.decode("utf-8"))
        self.assertEqual(status_js, 200)
        self.assertIn("/timing-data", body_js.decode("utf-8"))

    def test_health_endpoint_does_not_leak_secrets(self) -> None:
        secret = "dapi_super_secret_token_12345"
        app = main.create_app(_configured_settings(databricks_token=secret))
        status, _, body = call_app(app, "GET", "/health")
        payload = json.loads(body.decode("utf-8"))

        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["databricks_configured"])
        self.assertEqual(payload["table"], main.DEFAULT_TABLE)
        self.assertNotIn(secret, body.decode("utf-8"))

    def test_cors_headers_restricted_to_configured_origins(self) -> None:
        app = main.create_app(
            _configured_settings(allowed_origins=["http://localhost:8000"])
        )
        status, headers, _ = call_app(
            app,
            "GET",
            "/health",
            headers={"Origin": "http://localhost:8000"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "http://localhost:8000")

        _, disallowed_headers, _ = call_app(
            app,
            "GET",
            "/health",
            headers={"Origin": "https://evil.example.com"},
        )
        self.assertIsNone(disallowed_headers.get("access-control-allow-origin"))


class TestTimingDataEndpoint(unittest.TestCase):
    def _mock_connector(
        self,
        columns: list[str],
        rows: list[tuple[Any, ...]],
    ) -> tuple[MagicMock, MagicMock, MagicMock]:
        cursor = MagicMock()
        cursor.description = [(col,) for col in columns]
        cursor.fetchall.return_value = rows

        conn = MagicMock()
        conn.cursor.return_value = cursor
        conn.__enter__.return_value = conn
        conn.__exit__.return_value = False

        connector = MagicMock()
        connector.connect.return_value = conn
        return connector, conn, cursor

    def test_get_timing_data_returns_serialized_records(self) -> None:
        columns = [
            "path_id",
            "timing_status",
            "route_impact",
            "constraint_issue",
            "data_delay_min",
            "data_delay_max",
            "data_delay_avg",
            "datapath_contri",
            "clkpath_contri",
            "data_fanout_max",
            "data_slew_avg",
            "arrival_time",
            "required_time",
            "data_load_avg",
            "clk_slew_min",
            "clk_slew_max",
            "skew",
            "ingestion_ts",
            "requires_change",
        ]
        sample_rows = [
            (
                101,
                "VIOLATION",
                1,
                0,
                Decimal("1.10"),
                Decimal("3.40"),
                Decimal("2.25"),
                70.0,
                30.0,
                16,
                0.14,
                4.9,
                4.2,
                35.5,
                0.05,
                0.09,
                0.18,
                datetime(2026, 1, 31, 10, 15, 0),
                1,
            ),
            (
                102,
                "VIOLATION",
                0,
                0,
                Decimal("0.80"),
                Decimal("1.90"),
                Decimal("1.35"),
                65.0,
                35.0,
                8,
                0.10,
                3.8,
                3.6,
                22.0,
                None,
                None,
                None,
                datetime(2026, 1, 31, 9, 45, 0),
                0,
            ),
        ]
        connector, _, cursor = self._mock_connector(columns, sample_rows)

        app = main.create_app(_configured_settings())
        with patch.object(main, "databricks_sql", connector):
            status, _, body = call_app(app, "GET", "/timing-data")

        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["path_id"], 101)
        self.assertEqual(data[0]["requires_change"], 1)
        self.assertAlmostEqual(data[0]["data_delay_min"], 1.1)
        self.assertEqual(data[0]["ingestion_ts"], "2026-01-31T10:15:00")
        self.assertIsNone(data[1]["skew"])

        executed_sql = cursor.execute.call_args[0][0]
        self.assertIn("FROM retail_cat.sales.v_gold_timing_dashboard", executed_sql)
        self.assertIn("WHERE timing_status = 'VIOLATION'", executed_sql)
        self.assertIn("LIMIT 500", executed_sql)
        cursor.close.assert_called_once()

    def test_get_timing_data_supports_limit_and_requires_change_filter(self) -> None:
        connector, _, cursor = self._mock_connector(
            ["path_id", "requires_change"],
            [(201, 1)],
        )
        app = main.create_app(_configured_settings())
        with patch.object(main, "databricks_sql", connector):
            status, _, body = call_app(
                app,
                "GET",
                "/timing-data",
                query_string="limit=25&requires_change_only=true",
            )

        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(len(data), 1)
        executed_sql = cursor.execute.call_args[0][0]
        self.assertIn("LIMIT 25", executed_sql)
        self.assertIn("(route_impact = 1 OR constraint_issue = 1)", executed_sql)

    def test_get_timing_data_rejects_invalid_limit(self) -> None:
        app = main.create_app(_configured_settings())
        status_zero, _, _ = call_app(app, "GET", "/timing-data", query_string="limit=0")
        status_over, _, _ = call_app(app, "GET", "/timing-data", query_string="limit=5000")

        self.assertEqual(status_zero, 422)
        self.assertEqual(status_over, 422)

    def test_get_timing_data_returns_503_when_unconfigured(self) -> None:
        app = main.create_app(
            _configured_settings(
                databricks_host="",
                databricks_http_path="",
                databricks_token="",
            )
        )
        status, _, body = call_app(app, "GET", "/timing-data")
        payload = json.loads(body.decode("utf-8"))

        self.assertEqual(status, 503)
        self.assertIn("not configured", payload["detail"])

    def test_get_timing_data_returns_502_on_warehouse_failure(self) -> None:
        connector = MagicMock()
        connector.connect.side_effect = RuntimeError("Warehouse unreachable")

        app = main.create_app(_configured_settings())
        with patch.object(main, "databricks_sql", connector):
            status, _, body = call_app(app, "GET", "/timing-data")

        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(status, 502)
        self.assertNotIn("Warehouse unreachable", payload["detail"])


if __name__ == "__main__":
    unittest.main()
