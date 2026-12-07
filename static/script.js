let charts = [];
let rawData = [];

/* ================= NAVIGATION ================= */
function setActiveView(viewId, buttonId, titleText) {
  const views = ["dataPathView", "clockPathView", "recordsView"];
  const buttons = ["btn-data", "btn-clock", "btn-records"];

  views.forEach(id => {
    const el = document.getElementById(id);
    if (el) el.classList.toggle("hidden", id !== viewId);
  });

  buttons.forEach(id => {
    const btn = document.getElementById(id);
    if (btn) btn.classList.toggle("active", id === buttonId);
  });

  const titleEl = document.getElementById("viewTitle");
  if (titleEl) titleEl.textContent = titleText;

  resizeCharts();
}

function showDataPath() {
  setActiveView("dataPathView", "btn-data", "Data Path Analysis");
}

function showClockPath() {
  setActiveView("clockPathView", "btn-clock", "Clock Path Analysis");
}

function showRecordsView() {
  setActiveView("recordsView", "btn-records", "Violation Records");
}

/* ================= UTILITIES ================= */
const toNum = value => {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
};

const avg = arr => {
  const valid = arr.map(toNum).filter(v => v !== null);
  return valid.length ? valid.reduce((a, b) => a + b, 0) / valid.length : 0;
};

const fmtNum = (val, decimals = 3) => {
  const n = toNum(val);
  return n === null ? "—" : n.toFixed(decimals);
};

function destroyCharts() {
  charts.forEach(c => c.destroy());
  charts = [];
}

function resizeCharts() {
  setTimeout(() => charts.forEach(c => c.resize()), 120);
}

function setStatus(state, message) {
  const badge = document.getElementById("statusBadge");
  const errorBanner = document.getElementById("errorBanner");
  const errorMsg = document.getElementById("errorMessage");

  if (badge) {
    badge.className = "status-badge";
    if (state === "live") {
      badge.classList.add("status-live");
      badge.textContent = "Live";
    } else if (state === "error") {
      badge.classList.add("status-error");
      badge.textContent = "Error";
    } else {
      badge.classList.add("status-loading");
      badge.textContent = "Loading…";
    }
  }

  if (errorBanner && errorMsg) {
    if (state === "error") {
      errorMsg.textContent = message || "Unable to load timing data.";
      errorBanner.classList.remove("hidden");
    } else {
      errorBanner.classList.add("hidden");
    }
  }
}

/* ================= CHART OPTIONS ================= */
function tooltipConfig() {
  return {
    enabled: true,
    backgroundColor: "#0f172a",
    titleColor: "#f8fafc",
    bodyColor: "#e2e8f0",
    borderColor: "#334155",
    borderWidth: 1,
    padding: 10
  };
}

function baseOptions(xLabel, yLabel) {
  return {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { labels: { color: "#1e293b" } },
      tooltip: tooltipConfig()
    },
    scales: {
      x: {
        title: { display: true, text: xLabel, color: "#334155" },
        ticks: { color: "#475569", autoSkip: true, maxRotation: 45 },
        grid: { display: false }
      },
      y: {
        title: { display: true, text: yLabel, color: "#334155" },
        ticks: { color: "#475569" },
        grid: { color: "#e2e8f0" },
        beginAtZero: true
      }
    }
  };
}

/* ================= FILTERING & KPIs ================= */
function getFilteredRows() {
  const onlyCritical = document.getElementById("requiresChangeToggle")?.checked;
  const searchQuery = (document.getElementById("pathSearchInput")?.value || "")
    .trim()
    .toLowerCase();

  return rawData.filter(r => {
    if (r.path_id === null || r.path_id === undefined) return false;
    if (onlyCritical && Number(r.requires_change) !== 1) return false;
    if (searchQuery && !String(r.path_id).toLowerCase().includes(searchQuery)) {
      return false;
    }
    return true;
  });
}

function updateKPIs(rows) {
  const totalEl = document.getElementById("kpiTotal");
  const criticalEl = document.getElementById("kpiCritical");
  const avgDelayEl = document.getElementById("kpiAvgDelay");
  const avgSkewEl = document.getElementById("kpiAvgSkew");

  if (!rows.length) {
    if (totalEl) totalEl.textContent = "0";
    if (criticalEl) criticalEl.textContent = "0";
    if (avgDelayEl) avgDelayEl.textContent = "—";
    if (avgSkewEl) avgSkewEl.textContent = "—";
    return;
  }

  const criticalCount = rows.filter(r => Number(r.requires_change) === 1).length;
  const delayValues = rows.map(r => toNum(r.data_delay_avg)).filter(v => v !== null);
  const skewValues = rows.map(r => toNum(r.skew)).filter(v => v !== null);

  if (totalEl) totalEl.textContent = String(rows.length);
  if (criticalEl) criticalEl.textContent = String(criticalCount);
  if (avgDelayEl) {
    avgDelayEl.textContent = delayValues.length ? avg(delayValues).toFixed(3) : "—";
  }
  if (avgSkewEl) {
    avgSkewEl.textContent = skewValues.length ? avg(skewValues).toFixed(3) : "—";
  }
}

function renderRecordsTable(rows) {
  const tbody = document.getElementById("recordsTableBody");
  if (!tbody) return;

  if (!rows.length) {
    tbody.innerHTML =
      '<tr><td colspan="9" class="table-empty">No violation records match the active filters.</td></tr>';
    return;
  }

  tbody.innerHTML = rows
    .map(r => {
      const isCritical = Number(r.requires_change) === 1;
      const badge = isCritical
        ? '<span class="pill pill-critical">Requires Change</span>'
        : '<span class="pill pill-normal">Monitor</span>';

      return `
        <tr>
          <td><strong>Path ${escapeHtml(String(r.path_id))}</strong></td>
          <td>${badge}</td>
          <td>${r.route_impact ?? "—"}</td>
          <td>${r.constraint_issue ?? "—"}</td>
          <td>${fmtNum(r.data_delay_avg)}</td>
          <td>${fmtNum(r.arrival_time)}</td>
          <td>${fmtNum(r.required_time)}</td>
          <td>${fmtNum(r.skew)}</td>
          <td>${escapeHtml(String(r.ingestion_ts ?? "—"))}</td>
        </tr>
      `;
    })
    .join("");
}

function escapeHtml(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

/* ================= RENDER ================= */
function applyFiltersAndRender() {
  destroyCharts();

  const rows = getFilteredRows();
  updateKPIs(rows);
  renderRecordsTable(rows);

  const dataEmpty = document.getElementById("dataEmptyState");
  if (dataEmpty) dataEmpty.classList.toggle("hidden", rows.length > 0);

  if (!rows.length) {
    const clockEmpty = document.getElementById("clockEmptyState");
    const clockGrid = document.getElementById("clockGrid");
    if (clockEmpty) clockEmpty.classList.remove("hidden");
    if (clockGrid) clockGrid.classList.add("hidden");
    return;
  }

  const labels = rows.map(r => `Path ${r.path_id}`);

  /* ================= DATA PATH ================= */
  charts.push(
    new Chart(document.getElementById("dataDelayChart"), {
      type: "bar",
      data: {
        labels,
        datasets: [
          { label: "Min", data: rows.map(r => toNum(r.data_delay_min)), backgroundColor: "#2563eb" },
          { label: "Max", data: rows.map(r => toNum(r.data_delay_max)), backgroundColor: "#dc2626" },
          { label: "Avg", data: rows.map(r => toNum(r.data_delay_avg)), backgroundColor: "#16a34a" }
        ]
      },
      options: baseOptions("Path", "Delay (ns)")
    })
  );

  charts.push(
    new Chart(document.getElementById("dataPathContribution"), {
      type: "bar",
      data: {
        labels,
        datasets: [
          { label: "Data Path %", data: rows.map(r => toNum(r.datapath_contri)), backgroundColor: "#0ea5e9" },
          { label: "Clock Path %", data: rows.map(r => toNum(r.clkpath_contri)), backgroundColor: "#f97316" }
        ]
      },
      options: baseOptions("Path", "Contribution %")
    })
  );

  charts.push(
    new Chart(document.getElementById("fanoutChart"), {
      type: "bar",
      data: {
        labels,
        datasets: [
          { label: "Fanout", data: rows.map(r => toNum(r.data_fanout_max)), backgroundColor: "#7c3aed" }
        ]
      },
      options: baseOptions("Path", "Fanout")
    })
  );

  charts.push(
    new Chart(document.getElementById("dataSlewChart"), {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "Avg Slew",
            data: rows.map(r => toNum(r.data_slew_avg)),
            borderColor: "#db2777",
            backgroundColor: "rgba(219, 39, 119, 0.1)",
            tension: 0.3,
            pointRadius: 3
          }
        ]
      },
      options: baseOptions("Path", "Slew (ns)")
    })
  );

  charts.push(
    new Chart(document.getElementById("arrivalReqChart"), {
      type: "bar",
      data: {
        labels,
        datasets: [
          { label: "Arrival", data: rows.map(r => toNum(r.arrival_time)), backgroundColor: "#22c55e" },
          { label: "Required", data: rows.map(r => toNum(r.required_time)), backgroundColor: "#64748b" }
        ]
      },
      options: baseOptions("Path", "Time (ns)")
    })
  );

  charts.push(
    new Chart(document.getElementById("dataLoadChart"), {
      type: "bar",
      data: {
        labels,
        datasets: [
          { label: "Load", data: rows.map(r => toNum(r.data_load_avg)), backgroundColor: "#0891b2" }
        ]
      },
      options: baseOptions("Path", "Load (fF)")
    })
  );

  /* ================= CLOCK PATH ================= */
  const clkRows = rows.filter(
    r =>
      toNum(r.clk_slew_min) !== null &&
      toNum(r.clk_slew_max) !== null &&
      toNum(r.skew) !== null
  );

  const clockEmpty = document.getElementById("clockEmptyState");
  const clockGrid = document.getElementById("clockGrid");

  if (!clkRows.length) {
    if (clockEmpty) clockEmpty.classList.remove("hidden");
    if (clockGrid) clockGrid.classList.add("hidden");
    return;
  }

  if (clockEmpty) clockEmpty.classList.add("hidden");
  if (clockGrid) clockGrid.classList.remove("hidden");

  const clkLabels = clkRows.map(r => `Path ${r.path_id}`);

  charts.push(
    new Chart(document.getElementById("clockPathContribution"), {
      type: "doughnut",
      data: {
        labels: ["Clock %", "Data %"],
        datasets: [
          {
            data: [
              avg(clkRows.map(r => r.clkpath_contri)),
              avg(clkRows.map(r => r.datapath_contri))
            ],
            backgroundColor: ["#2563eb", "#94a3b8"]
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: "#1e293b" } },
          tooltip: tooltipConfig()
        }
      }
    })
  );

  charts.push(
    new Chart(document.getElementById("skewChart"), {
      type: "line",
      data: {
        labels: clkLabels,
        datasets: [
          {
            label: "Skew",
            data: clkRows.map(r => toNum(r.skew)),
            borderColor: "#ef4444",
            backgroundColor: "rgba(239, 68, 68, 0.1)",
            tension: 0.3,
            pointRadius: 3
          }
        ]
      },
      options: baseOptions("Path", "Skew (ns)")
    })
  );

  charts.push(
    new Chart(document.getElementById("clockSlewChart"), {
      type: "bar",
      data: {
        labels: clkLabels,
        datasets: [
          { label: "Min", data: clkRows.map(r => toNum(r.clk_slew_min)), backgroundColor: "#0ea5e9" },
          { label: "Max", data: clkRows.map(r => toNum(r.clk_slew_max)), backgroundColor: "#f97316" }
        ]
      },
      options: baseOptions("Path", "Clock Slew (ns)")
    })
  );
}

/* ================= LOAD ================= */
async function loadData() {
  setStatus("loading");
  try {
    const response = await fetch("/timing-data");
    if (!response.ok) {
      let detail = `Server returned HTTP ${response.status}`;
      try {
        const errPayload = await response.json();
        if (errPayload && errPayload.detail) detail = errPayload.detail;
      } catch (_) {
        // Ignore JSON parse errors on non-JSON error responses
      }
      throw new Error(detail);
    }

    const payload = await response.json();
    if (!Array.isArray(payload)) {
      throw new Error("Unexpected response format from /timing-data.");
    }

    rawData = payload;
    applyFiltersAndRender();
    setStatus("live");

    const updatedEl = document.getElementById("lastUpdated");
    if (updatedEl) {
      updatedEl.textContent = `Last sync: ${new Date().toLocaleTimeString()}`;
    }
  } catch (err) {
    console.error("Failed to fetch timing data:", err);
    setStatus("error", err.message || "Failed to retrieve timing data.");
  }
}

window.onload = loadData;
setInterval(loadData, 60000);
