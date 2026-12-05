"use strict";
// NO DEMO DATA. All values come from /api/live (real serial/RS485 readings only).
const ids = ["dc_charging", "dc_discharging", "ac_load"];
const colors = { dc_charging: "#188e78", dc_discharging: "#df922c", ac_load: "#5276db" };
const $ = (id) => document.getElementById(id);
let historyData = {};
let fetching = false;

function displayNumber(value, key) {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  if (key === "energy_kwh") return Number(value).toLocaleString(undefined,{minimumFractionDigits:2, maximumFractionDigits:3});
  if (key === "power_kw") return Number(value).toLocaleString(undefined,{minimumFractionDigits:3, maximumFractionDigits:3});
  return Number(value).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
}
function timeOnly(value) {
  if (!value) return "—";
  const t = new Date(value);
  return Number.isNaN(t.getTime()) ? "—" : t.toLocaleTimeString();
}
function updateMeter(key, meter) {
  const panel = $("panel-" + key), status = $("state-" + key), err = $("error-" + key);
  $("id-" + key).textContent = "• Slave ID " + meter.slave_id;
  const state = meter.status;
  status.textContent = state.toUpperCase();
  status.className = "meter-state " + (state === "online" ? "online" : state === "error" ? "error" : "");
  panel.dataset.status = state;
  const values = state === "online" ? meter.values || {} : {};
  ["voltage_v", "current_a", "power_kw", "energy_kwh"].forEach(k => {
    $(key + "-" + k).textContent = displayNumber(values[k], k);
  });
  if (state === "online") {
    err.className = "meter-error good";
    err.textContent = "Live meter reading • Updated " + timeOnly(meter.last_good_iso);
  } else if (state === "disabled") {
    err.className = "meter-error";
    err.textContent = "This meter is disabled in config.json";
  } else {
    err.className = "meter-error";
    err.textContent = meter.error || "Waiting for the first real Modbus response";
  }
}
function updateView(response) {
  $("port-value").textContent = response.serial_port || "—";
  $("baud-value").textContent = String(response.baudrate || "—");
  $("poll-rate").textContent = `Every ${response.poll_interval_seconds}s + read time`;
  $("last-poll").textContent = timeOnly(response.last_poll_iso);
  $("local-time").textContent = new Date().toLocaleString();
  let online = 0, enabled = 0;
  ids.forEach(id => {
    const meter = response.meters?.[id];
    if (!meter) return;
    updateMeter(id, meter);
    if (meter.enabled) enabled++;
    if (meter.status === "online") online++;
  });
  $("meters-online").textContent = `${online} / ${enabled}`;
  const pill = $("overall-status"), message = $("connection-message");
  const text = pill.querySelector("span:last-child");
  if (response.serial_error) {
    pill.className = "live-pill error";
    text.textContent = "Serial connection error";
    message.className = "connection-message error";
    message.textContent = response.serial_error;
  } else if (online === 0) {
    pill.className = "live-pill error";
    text.textContent = "No responding meters";
    message.className = "connection-message error";
    const details = ids.map(id => response.meters?.[id]).filter(Boolean).filter(m => m.enabled && m.error).map(m => `${m.label}: ${m.error}`);
    message.textContent = details.length ? details.join(" | ") : "Waiting for real Modbus responses. No demo readings are displayed.";
  } else if (online < enabled) {
    pill.className = "live-pill partial";
    text.textContent = "Partially connected";
    message.className = "connection-message";
    message.textContent = `${online} meter(s) responding. Check error details on the offline meter panels.`;
  } else {
    pill.className = "live-pill";
    text.textContent = "All meters live";
    message.className = "connection-message";
    message.textContent = "All enabled energy meters are responding with live values from the RS485 bus.";
  }
}
async function fetchJson(path) {
  const response = await fetch(path, {cache:"no-store"});
  if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
  return response.json();
}
async function refreshLive() {
  if (fetching) return;
  fetching = true;
  try { updateView(await fetchJson("/api/live")); }
  catch (e) {
    const pill = $("overall-status"); pill.className = "live-pill error";
    pill.querySelector("span:last-child").textContent = "Local server unavailable";
    $("connection-message").className = "connection-message error";
    $("connection-message").textContent = "Cannot reach the local dashboard server: " + e.message;
  } finally { fetching = false; }
}
async function refreshHistory() {
  try { const resp = await fetchJson("/api/history"); historyData = resp.history || {}; renderCharts(); }
  catch (e) { console.warn("Graph refresh unavailable:", e); }
}
function drawChart(canvas, meterId, field) {
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(310, rect.width), h = 245, dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0,0,w,h);
  const points = (historyData[meterId] || []).filter(p => Number.isFinite(p[field]) && Number.isFinite(p.at));
  if (!points.length) {
    ctx.textAlign = "center"; ctx.fillStyle = "#98a9bb"; ctx.font = "12px Segoe UI, Arial";
    ctx.fillText("Waiting for live meter history", w/2, h/2);
    return;
  }
  const left=54,right=14,top=13,bottom=29, iw=w-left-right, ih=h-top-bottom;
  const fixedGenerationVoltage = canvas.id === "generation-voltage-chart";
  let minY, maxY;
  if (fixedGenerationVoltage) {
    // Fixed display scale only; raw live readings and CSV history remain unchanged.
    minY = 5.0;
    maxY = 5.5;
  } else {
    minY=Math.min(0,...points.map(p=>p[field]));
    maxY=Math.max(0,...points.map(p=>p[field]));
    if(maxY===minY){minY-=1;maxY+=1;}
    const spread=maxY-minY; minY-=spread*0.08; maxY+=spread*0.1;
  }
  let minX=Math.min(...points.map(p=>p.at)),maxX=Math.max(...points.map(p=>p.at));
  if(maxX-minX<5) {minX-=5;maxX+=5;}
  const X=t=>left+(t-minX)/(maxX-minX)*iw;
  const Y=v=>top+(maxY-v)/(maxY-minY)*ih;
  ctx.font="10px Segoe UI, Arial";ctx.textAlign="right";
  const yTickCount = fixedGenerationVoltage ? 5 : 4;
  for(let i=0;i<=yTickCount;i++) {
    const val=minY+(maxY-minY)*i/yTickCount,y=Y(val);
    ctx.strokeStyle="#edf1f6";ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(w-right,y);ctx.stroke();
    ctx.fillStyle="#97a7b8";ctx.fillText(val.toFixed(fixedGenerationVoltage ? 1 : (Math.abs(val)<10?2:1)),left-8,y+3);
  }
  ctx.fillStyle="#97a7b8";ctx.font="10px Segoe UI, Arial";ctx.textAlign="center";
  [0,.5,1].forEach(t=>{
    const timestamp=new Date((minX+(maxX-minX)*t)*1000);
    ctx.fillText(timestamp.toLocaleTimeString([], {hour:"2-digit",minute:"2-digit",second:"2-digit"}),X(minX+(maxX-minX)*t),h-5);
  });
  ctx.strokeStyle=colors[meterId];ctx.lineWidth=2.3;ctx.lineJoin="round";ctx.lineCap="round";
  ctx.beginPath();points.forEach((p,i)=>{if(i===0)ctx.moveTo(X(p.at),Y(p[field]));else ctx.lineTo(X(p.at),Y(p[field]));});
  ctx.stroke();
  const last=points[points.length-1];ctx.beginPath();ctx.arc(X(last.at),Y(last[field]),3.7,0,Math.PI*2);ctx.fillStyle=colors[meterId];ctx.fill();
}
function renderCharts(){
  drawChart($("generation-voltage-chart"),"dc_charging","voltage_v");
  drawChart($("ac-consumption-chart"),"ac_load","power_kw");
  drawChart($("ac-energy-chart"),"ac_load","energy_kwh");
  drawChart($("battery-current-chart"),"dc_discharging","current_a");
}
$("ports-button").addEventListener("click", async () => {
  try {
    const response=await fetchJson("/api/ports");
    const ports=response.ports.map(p=>`${p.device} — ${p.description}`).join("\n");
    alert("Detected Windows serial ports:\n\n"+(ports||"No serial ports detected."));
  } catch(e) {alert("COM port lookup failed: "+e.message);}
});
$("export-button").addEventListener("click", async () => {
  try {
    const resp=await fetch("/api/export",{cache:"no-store"});
    if(!resp.ok){const j=await resp.json();alert(j.error || "No CSV data yet");return;}
    const blob=await resp.blob(),url=URL.createObjectURL(blob),link=document.createElement("a");
    link.href=url;link.download="multispan_meter_readings.csv";document.body.appendChild(link);link.click();link.remove();
    URL.revokeObjectURL(url);
  } catch(e){alert("Could not download CSV: "+e.message);}
});
let resizeTimeout;
window.addEventListener("resize",()=>{clearTimeout(resizeTimeout);resizeTimeout=setTimeout(renderCharts,120)});
refreshLive();refreshHistory();
setInterval(refreshLive,1600);setInterval(refreshHistory,4200);
