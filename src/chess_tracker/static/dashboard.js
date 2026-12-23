"use strict";

const chartInstances = new Map();
const accuracyCharts = [
  { key: "phase", canvas: "phase-chart", details: "phase-details", label: "Phase" },
  { key: "opening", canvas: "opening-chart", details: "opening-details", label: "Opening" },
  { key: "time_control", canvas: "time-control-chart", details: "time-control-details", label: "Time control" },
  { key: "time_of_day", canvas: "hour-chart", details: "hour-details", label: "Hour" },
  { key: "day_of_week", canvas: "weekday-chart", details: "weekday-details", label: "Weekday" },
  { key: "colour", canvas: "colour-chart", details: "colour-details", label: "Colour" },
];

const filters = document.querySelector("#filters");
const dashboard = document.querySelector("#dashboard");
const emptyState = document.querySelector("#empty-state");
const errorMessage = document.querySelector("#error-message");
const profileLabel = document.querySelector("#profile-label");

function labelForGroup(group, key) {
  if (key === "hour") return `${String(group.hour).padStart(2, "0")}:00`;
  return group.key;
}

function sampleText(games, moves) {
  const gameLabel = games === 1 ? "game" : "games";
  const moveLabel = moves === 1 ? "move" : "moves";
  return `${games} ${gameLabel} · ${moves} ${moveLabel}`;
}

function showEmptyFor(canvas, message) {
  const oldChart = chartInstances.get(canvas.id);
  if (oldChart) oldChart.destroy();
  chartInstances.delete(canvas.id);
  canvas.hidden = true;
  let messageBox = canvas.parentElement.querySelector(".chart-empty");
  if (!messageBox) {
    messageBox = document.createElement("div");
    messageBox.className = "chart-empty";
    canvas.parentElement.append(messageBox);
  }
  messageBox.textContent = message;
}

function showCanvas(canvas) {
  canvas.hidden = false;
  const messageBox = canvas.parentElement.querySelector(".chart-empty");
  if (messageBox) messageBox.remove();
}

function detailList(target, rows, render) {
  target.replaceChildren();
  for (const row of rows) {
    const item = document.createElement("li");
    render(item, row);
    target.append(item);
  }
}

function renderAccuracyChart(spec, groups) {
  const canvas = document.getElementById(spec.canvas);
  const details = document.getElementById(spec.details);
  if (!groups.length) {
    showEmptyFor(canvas, "No matching games for this view.");
    details.replaceChildren();
    return;
  }
  showCanvas(canvas);
  const key = spec.key === "time_of_day" ? "hour" : "key";
  const labels = groups.map((group) => labelForGroup(group, key));
  const oldChart = chartInstances.get(canvas.id);
  if (oldChart) oldChart.destroy();
  const chart = new Chart(canvas, {
    type: "bar",
    data: {
      labels,
      datasets: [{
        data: groups.map((group) => group.average_accuracy),
        backgroundColor: "#4b8e84",
        borderRadius: 5,
        maxBarThickness: 46,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (context) => {
          const row = groups[context.dataIndex];
          return `${row.average_accuracy.toFixed(2)}% · ${sampleText(row.sample_games, row.sample_moves)}`;
        } } },
      },
      scales: {
        y: { beginAtZero: true, max: 100, ticks: { callback: (value) => `${value}%` } },
        x: { ticks: { autoSkip: true, maxRotation: 35, minRotation: 0 } },
      },
    },
  });
  chartInstances.set(canvas.id, chart);
  detailList(details, groups, (item, group) => {
    const name = document.createElement("strong");
    name.textContent = `${labelForGroup(group, key)}: `;
    item.append(name, `${group.average_accuracy.toFixed(2)}% · ${sampleText(group.sample_games, group.sample_moves)}`);
  });
}

function sourceLabel(value) {
  if (value === "chesscom") return "Source 1";
  if (value === "lichess") return "Source 2";
  return value;
}

function renderRatingTrend(series) {
  const canvas = document.getElementById("rating-chart");
  const details = document.getElementById("rating-details");
  if (!series.length) {
    showEmptyFor(canvas, "No rating history matches these filters.");
    details.replaceChildren();
    return;
  }
  showCanvas(canvas);
  const dates = [...new Set(series.flatMap((group) => group.points.map((point) => point.date)))].sort();
  const datasets = series.map((group, index) => {
    const points = new Map(group.points.map((point) => [point.date, point]));
    return {
      label: `${sourceLabel(group.platform)} · ${group.time_control}`,
      data: dates.map((day) => points.get(day)?.average_rating ?? null),
      borderColor: ["#286a63", "#8c6d31", "#5d6a9a", "#9a5d55", "#3976a1"][index % 5],
      backgroundColor: "transparent",
      tension: 0.2,
      spanGaps: false,
    };
  });
  const oldChart = chartInstances.get(canvas.id);
  if (oldChart) oldChart.destroy();
  const chart = new Chart(canvas, {
    type: "line",
    data: { labels: dates, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "nearest", intersect: false },
      plugins: { tooltip: { callbacks: { afterBody: (items) => {
        const group = series[items[0]?.datasetIndex ?? 0];
        const point = group?.points.find((entry) => entry.date === items[0]?.label);
        return point ? `${point.sample_games} ${point.sample_games === 1 ? "game" : "games"}` : "";
      } } } },
      scales: { y: { title: { display: true, text: "Rating" } } },
    },
  });
  chartInstances.set(canvas.id, chart);
  detailList(details, series, (item, group) => {
    const name = document.createElement("strong");
    name.textContent = `${sourceLabel(group.platform)} · ${group.time_control}: `;
    const count = group.points.reduce((total, point) => total + point.sample_games, 0);
    item.append(name, `${count} ${count === 1 ? "game" : "games"}`);
  });
}

function renderProfile(profile) {
  profileLabel.textContent = profile
    ? `${profile.engine_name} · version ${profile.engine_version} · depth ${profile.depth}`
    : "No completed analysis profile";
}

async function loadDashboard(event) {
  if (event) event.preventDefault();
  errorMessage.hidden = true;
  const query = new URLSearchParams();
  for (const [name, value] of new FormData(filters)) {
    if (typeof value === "string" && value.trim()) query.set(name, value.trim());
  }
  try {
    const response = await fetch(`/api/analytics?${query.toString()}`, { headers: { Accept: "application/json" } });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "The analytics request failed.");
    renderProfile(data.profile);
    const timezoneInput = filters.elements.namedItem("timezone");
    if (timezoneInput && !timezoneInput.value) timezoneInput.value = data.filters.timezone;
    if (data.empty) {
      dashboard.hidden = true;
      emptyState.hidden = false;
      const noProfile = !data.profile;
      document.getElementById("empty-title").textContent = noProfile ? "No analyzed games yet" : "No games match these filters";
      document.getElementById("empty-copy").textContent = noProfile
        ? "Import completed games, then run the analysis worker to see your own results here."
        : "Try a wider date range or clear one of the filters.";
      return;
    }
    emptyState.hidden = true;
    dashboard.hidden = false;
    for (const spec of accuracyCharts) renderAccuracyChart(spec, data.accuracy[spec.key]);
    renderRatingTrend(data.rating_trend);
  } catch (error) {
    dashboard.hidden = true;
    emptyState.hidden = true;
    errorMessage.textContent = error instanceof Error ? error.message : "The analytics request failed.";
    errorMessage.hidden = false;
  }
}

filters.addEventListener("submit", loadDashboard);
document.getElementById("reset-filters").addEventListener("click", () => {
  filters.reset();
  loadDashboard();
});
loadDashboard();
