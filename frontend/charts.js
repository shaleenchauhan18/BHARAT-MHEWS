import { HAZARDS, cssColor } from "./api.js";

const charts = {};

const draw = (id, configuration) => {
  charts[id]?.destroy();
  charts[id] = new Chart(document.getElementById(id), configuration);
};

const baseOptions = () => {
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 13;
  Chart.defaults.color = cssColor("muted");
  return { responsive: true, maintainAspectRatio: false, animation: false };
};

export const drawDominant = (counts) => {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  draw("dominant-chart", {
    type: "bar",
    data: {
      labels: entries.map(([hazard]) => HAZARDS[hazard]),
      datasets: [{ label: "Zones", data: entries.map(([, count]) => count), backgroundColor: cssColor("accent"), borderRadius: 3 }],
    },
    options: {
      ...baseOptions(),
      indexAxis: "y",
      plugins: { legend: { display: false } },
      scales: {
        x: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: cssColor("line") } },
        y: { grid: { display: false } },
      },
    },
  });
};

const tierBands = {
  id: "tierBands",
  beforeDatasetsDraw({ ctx, chartArea, scales }) {
    const bands = [["green", 0, 30], ["yellow", 30, 50], ["orange", 50, 75], ["red", 75, 100]];
    ctx.save();
    ctx.globalAlpha = 0.16;
    for (const [tier, low, high] of bands) {
      const top = scales.y.getPixelForValue(high);
      ctx.fillStyle = cssColor(tier);
      ctx.fillRect(chartArea.left, top, chartArea.width, scales.y.getPixelForValue(low) - top);
    }
    ctx.restore();
  },
};

export const drawTrajectory = (id, forecast, hazard) => {
  const line = (label, data, color, extra = {}) => ({
    label, data, borderColor: color, backgroundColor: color, borderWidth: 2.5, pointRadius: 0, pointHitRadius: 12, tension: 0.25, ...extra,
  });
  const datasets = [line("Composite", forecast.points.map((point) => point.composite), cssColor("ink"))];
  if (hazard) {
    datasets.push(line(HAZARDS[hazard], forecast.points.map((point) => point.scores[hazard]), cssColor("accent"), { borderDash: [6, 4] }));
  }
  draw(id, {
    type: "line",
    data: {
      labels: forecast.points.map((point) =>
        new Date(point.time).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false })),
      datasets,
    },
    options: {
      ...baseOptions(),
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { labels: { boxWidth: 24, boxHeight: 1 } } },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 7, maxRotation: 0 } },
        y: { min: 0, max: 100, ticks: { stepSize: 25 }, grid: { color: cssColor("line") } },
      },
    },
    plugins: [tierBands],
  });
};
