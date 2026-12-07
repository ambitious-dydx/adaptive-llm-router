const $ = (selector) => document.querySelector(selector);
let models = [];

const escapeHTML = (value) =>
  String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");

async function api(path, options = {}) {
  const { headers: extraHeaders = {}, ...rest } = options;
  const headers = { "content-type": "application/json", ...extraHeaders };
  const apiKey = $("#api-key")?.value.trim();
  if (apiKey) headers["x-api-key"] = apiKey;
  const response = await fetch(path, { headers, ...rest });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!response.ok) {
    const detail = data && data.detail ? data.detail : data;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail, null, 2));
  }
  return data;
}

function setStatus(online) {
  const el = $("#api-status");
  el.classList.toggle("offline", !online);
  el.innerHTML = `<span class="dot"></span> ${online ? "API online" : "API offline"}`;
}

async function checkHealth() {
  try {
    await api("/healthz");
    setStatus(true);
  } catch {
    setStatus(false);
  }
}

function renderCapabilities() {
  const all = [...new Set(models.flatMap((m) => m.capabilities))].sort();
  $("#capabilities").innerHTML = all
    .map(
      (cap) =>
        `<label><input type="checkbox" value="${escapeHTML(cap)}"> ${escapeHTML(cap)}</label>`,
    )
    .join("");
}

async function loadModels() {
  models = await api("/v1/models");
  $("#models").innerHTML = models
    .map(
      (m) => `
      <div class="model">
        <div>
          <div class="model-name">${escapeHTML(m.name)}</div>
          <div class="model-provider">${escapeHTML(m.provider)} · ${escapeHTML(m.model_id)}</div>
        </div>
        <div class="model-provider">q ${Number(m.quality_score).toFixed(2)}</div>
        <div class="model-stats">
          <span>$${Number(m.input_cost_per_1k).toFixed(4)}/1k in</span>
          <span>$${Number(m.output_cost_per_1k).toFixed(4)}/1k out</span>
          <span>${Number(m.p95_latency_ms).toFixed(0)}ms p95</span>
          <span>${Number(m.max_context).toLocaleString()} ctx</span>
        </div>
        <div class="model-caps">
          ${m.capabilities.map((c) => `<span class="cap">${escapeHTML(c)}</span>`).join("")}
        </div>
      </div>`,
    )
    .join("");
  renderCapabilities();
}

async function loadMetrics() {
  const metrics = await api("/v1/metrics");
  const entries = Object.entries(metrics);
  if (!entries.length) {
    $("#metrics").innerHTML = '<p class="empty">No requests recorded yet.</p>';
    return;
  }
  $("#metrics").innerHTML = `
    <div class="table-wrap">
      <table class="metric-table">
        <thead><tr><th>Model</th><th>Req</th><th>OK</th><th>Err</th><th>P95</th><th>Cost</th></tr></thead>
        <tbody>
          ${entries
            .map(
              ([name, s]) => `
              <tr>
                <td>${escapeHTML(name)}</td>
                <td class="num">${s.requests}</td>
                <td class="num">${(s.success_rate * 100).toFixed(0)}%</td>
                <td class="num">${(s.error_rate * 100).toFixed(0)}%</td>
                <td class="num">${Number(s.p95_latency_ms).toFixed(0)}</td>
                <td class="num">$${Number(s.total_cost_usd).toFixed(4)}</td>
              </tr>`,
            )
            .join("")}
        </tbody>
      </table>
    </div>`;
}

async function loadCanary() {
  const c = await api("/v1/canary");
  const badgeClass =
    c.status === "promote" ? "ok" : c.status === "rollback" ? "fail" : "warn";
  $("#canary").innerHTML = `
    <div class="canary-status">
      <strong>${escapeHTML(c.status)}</strong>
      <span class="badge ${badgeClass}">${escapeHTML(c.status)}</span>
    </div>
    <ul class="reasons">${(c.reasons || []).map((r) => `<li>${escapeHTML(r)}</li>`).join("")}</ul>`;
}

async function loadRecent() {
  const rows = await api("/v1/requests");
  if (!rows.length) {
    $("#recent").innerHTML = '<p class="empty">No attempts recorded yet.</p>';
    return;
  }
  $("#recent").innerHTML = `
    <div class="table-wrap">
      <table class="recent-table">
        <thead><tr><th>Time</th><th>Model</th><th>Status</th><th>Latency</th><th>Cost</th><th>Error</th></tr></thead>
        <tbody>
          ${rows
            .slice(0, 12)
            .map(
              (r) => `
              <tr>
                <td>${new Date(r.ts * 1000).toLocaleTimeString()}</td>
                <td>${escapeHTML(r.model)}</td>
                <td><span class="badge ${r.success ? "ok" : "fail"}">${r.success ? "ok" : "fail"}</span></td>
                <td class="num">${Number(r.latency_ms).toFixed(0)}ms</td>
                <td class="num">$${Number(r.cost_usd).toFixed(5)}</td>
                <td>${escapeHTML(r.error_type || "—")}</td>
              </tr>`,
            )
            .join("")}
        </tbody>
      </table>
    </div>`;
}

function renderRouteResult(data) {
  $("#route-error").hidden = true;
  $("#route-result").hidden = false;
  $("#result-model").textContent = data.model;
  $("#result-meta").textContent =
    `${data.strategy} · ${Number(data.latency_ms).toFixed(0)}ms · ` +
    `$${Number(data.cost_usd).toFixed(5)} · ${data.request_id}`;
  $("#result-attempts").innerHTML = data.attempts
    .map(
      (a, i) => `
      <div class="attempt">
        <span class="attempt-idx">0${i + 1}</span>
        <span class="attempt-name">${escapeHTML(a.model)}${a.error_type ? ` · ${escapeHTML(a.error_type)}` : ""}</span>
        <span class="attempt-status ${a.success ? "ok" : "fail"}">${a.success ? "ok" : "fail"}</span>
      </div>`,
    )
    .join("");
  $("#result-text").textContent = data.text;
}

async function routeRequest(event) {
  event.preventDefault();
  const maxCost = $("#max-cost").value;
  const latency = $("#latency").value;
  const required = [...document.querySelectorAll("#capabilities input:checked")].map(
    (i) => i.value,
  );
  const payload = {
    prompt: $("#prompt").value,
    task: {
      quality: $("#quality").value,
      max_output_tokens: Number($("#max-output").value || 128),
      require_json: $("#require-json").checked,
      required_capabilities: required,
    },
  };
  if (maxCost) payload.task.max_cost_usd = Number(maxCost);
  if (latency) payload.task.latency_slo_ms = Number(latency);

  try {
    const data = await api("/v1/route", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    renderRouteResult(data);
    await Promise.all([loadMetrics(), loadRecent(), loadCanary()]);
  } catch (error) {
    $("#route-result").hidden = true;
    const box = $("#route-error");
    box.hidden = false;
    box.textContent = error.message;
  }
}

async function init() {
  $("#api-key").value = sessionStorage.getItem("router-api-key") || "";
  $("#api-key").addEventListener("input", (event) => {
    const value = event.currentTarget.value.trim();
    if (value) sessionStorage.setItem("router-api-key", value);
    else sessionStorage.removeItem("router-api-key");
  });
  await checkHealth();
  await Promise.all([loadModels(), loadMetrics(), loadCanary(), loadRecent()]);
  $("#route-form").addEventListener("submit", routeRequest);
  $("#refresh-metrics").addEventListener("click", loadMetrics);
  $("#refresh-recent").addEventListener("click", loadRecent);
  setInterval(() => {
    loadMetrics();
    loadCanary();
    loadRecent();
  }, 15000);
}

init().catch((error) => {
  setStatus(false);
  console.error(error);
});
