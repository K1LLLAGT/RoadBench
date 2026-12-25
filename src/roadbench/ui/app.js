"use strict";

const HISTORY = 240;
const HOLD_MS = 2000;
const $ = (id) => document.getElementById(id);

const store = {
  get(k) { try { return sessionStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { sessionStorage.setItem(k, v); } catch { /* preview only */ } },
};
if (location.hash.length > 1) {
  store.set("key", location.hash.slice(1));
  history.replaceState(null, "", "/");
}

let state = null;     // last /api/state
let codeText = {};
let screen = "connect";
let voltage = null;
let picked = 0x0c;
let link = "simulated";
let latest = {};
let traces = new Map();
let stamps = [];
let busy = false;
let lost = false;

/* Build elements with text only, never HTML strings. */
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (v === true) el.setAttribute(k, "");
    else if (v !== false && v != null) el.setAttribute(k, v);
  }
  el.append(...kids.flat().filter((x) => x != null));
  return el;
}
function s(tag, props = {}, text) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) el.setAttribute(k, v);
  if (text != null) el.textContent = text;
  return el;
}

async function api(path, body) {
  const options = { headers: { "X-Key": store.get("key") || "" } };
  if (body) Object.assign(options, { method: "POST", body: JSON.stringify(body) });
  let reply;
  try {
    reply = await fetch(path, options);
  } catch {
    throw new Error("roadbench has stopped. Start it again.");
  }
  const data = await reply.json();
  if (!reply.ok) throw new Error(sentence(data.error));
  return data;
}
const sentence = (t) => t.charAt(0).toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? "" : ".");

let noticeTimer;
function notice(text) {
  $("notice").textContent = text;
  $("notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { $("notice").hidden = true; }, 6000);
}

/* Run one user action at a time and report its failure in plain words. */
async function act(work, done) {
  if (busy) return;
  busy = true;
  document.body.setAttribute("aria-busy", "true");
  try {
    await work();
    if (done) notice(done);
  } catch (e) {
    notice(e.message);
  } finally {
    busy = false;
    document.body.removeAttribute("aria-busy");
    render();
  }
}

/* Status bar and navigation */
const SCREENS = [["connect", "Connect"], ["codes", "Codes"], ["live", "Live data"],
  ["car", "Vehicle"], ["saved", "Saved"]];

function volts() {
  if (voltage == null) return "Car battery not measured";
  return `Car ${voltage.toFixed(1)} V`;
}
/* The handheld's own battery */
const unitLow = () => !state.power.plugged_in && state.power.percent <= 20;
const unit = () => `Unit ${state.power.percent}%${state.power.plugged_in ? ", charging" : ""}`;
function renderStatus() {
  const low = voltage != null && voltage < state.low_voltage;
  const night = document.documentElement.dataset.theme === "night";
  $("status").replaceChildren(
    h("span", { class: "car" }, state.connected ? state.vehicle : "Not connected"),
    state.connected && state.simulated ? h("span", { class: "sim" }, "Simulated car") : "",
    h("span", { class: "push" }),
    state.connected ? h("span", { id: "volts", class: low ? "lamp-on" : "calm" }, volts()) : "",
    state.connected ? h("span", { class: lost ? "lamp-on" : "calm" },
      lost ? "No answer" : "Connected") : "",
    h("span", { class: "calm" }, state.can_clear && !state.simulated ? "Clearing allowed" : "Writes locked"),
    state.power ? h("span", { id: "unit", class: unitLow() ? "lamp-on" : "calm" }, unit()) : "",
    h("button", { onclick: () => { setTheme(night ? "day" : "night"); render(); } },
      night ? "Day" : "Night"),
  );
}
function setTheme(name) {
  document.documentElement.dataset.theme = name;
  store.set("theme", name);
}
function renderNav() {
  $("nav").replaceChildren(...SCREENS.map(([id, label]) => h("button", {
    "aria-current": screen === id && "page",
    disabled: !state.connected && ["codes", "live", "car"].includes(id),
    onclick: () => go(id),
  }, label)));
}
function go(id) {
  screen = id;
  $("notice").hidden = true;
  render();
  $("screen").scrollTop = 0;
  $("screen").focus({ preventScroll: true });
}

/* Connect: the vehicle's OBD connector, with the pins in use filled in */
/* Data pins of each kind of car network */
function dataPins() {
  const name = state.report?.protocol || "CAN";
  return name.includes("PWM") ? [2, 10] : name.includes("VPW") ? [2]
    : name.startsWith("ISO") ? [7] : [6, 14];
}
function connector() {
  const on = state.connected;
  const svg = s("svg", { viewBox: "0 0 560 210", class: "connector", role: "img" });
  svg.append(s("title", {}, on
    ? `OBD connector. In use: 4 and 5 ground, ${dataPins().join(" and ")} data, 16 battery`
    : "OBD connector with 16 pins, nothing connected"));
  svg.append(s("path", { class: "shell",
    d: "M34 8H526Q544 8 541 26L516 184Q513 202 495 202H65Q47 202 44 184L19 26Q16 8 34 8Z" }));
  for (let pin = 1; pin <= 16; pin++) {
    const top = pin <= 8;
    const x = (top ? 66 : 84) + ((pin - 1) % 8) * (top ? 61 : 56);
    const y = top ? 36 : 120;
    const kind = !on ? "" : pin === 16 ? " power" : [4, 5, ...dataPins()].includes(pin) ? " used" : "";
    svg.append(s("rect", { x: x - 17, y, width: 34, height: 54, rx: 4, class: `pin${kind}` }));
    svg.append(s("text", { x, y: y + 33,
      class: kind === " used" ? "on" : kind ? "power-text" : "" }, pin));
  }
  return svg;
}
function choice(label, id, entries) {
  return h("label", {}, label, h("select", { id },
    entries.map(([value, text]) => h("option", { value }, text))));
}
const TESTS = { none: "Everything works", slow: "Slow module", silent: "Ignition off",
  unplugged: "Cable unplugged", "lost-frame": "Damaged messages",
  "low-voltage": "Weak battery", driving: "Car is moving" };

function connectScreen() {
  const side = state.connected
    ? [h("button", { class: "key main", onclick: () => go("codes") }, "Show codes"),
      h("button", { class: "key", onclick: () => act(rescan, "Scanned again") }, "Scan again"),
      h("button", { class: "key", onclick: () => act(disconnect) }, "Disconnect")]
    : [h("label", {}, "Connection", h("select", { id: "link",
        onchange: (e) => { link = e.target.value; render(); } },
      [["simulated", "Simulated car"], ["cable", "OBD cable"], ["can", "CAN board"]].map(([v, t]) =>
        h("option", { value: v, selected: v === link }, t)))),
      ...(link !== "simulated" ? [] : [
        choice("Car", "vehicle", Object.entries(state.vehicles)),
        choice("Test condition", "fault", state.faults.map((f) => [f, TESTS[f] || f]))]),
      h("button", { class: "key main", onclick: () => act(connect) }, "Connect"),
      state.device ? h("button", { class: "key", onclick: () => act(() =>
        api("/api/poweroff", {}), "Powering off") }, "Power off") : null];
  return h("div", { class: "split" },
    h("div", { class: "stack" },
      h("h1", {}, state.connected ? state.vehicle : "Connect to a car"),
      connector(),
      state.connected
        ? h("div", { class: "legend" },
          h("span", {}, h("b", {}, "Network"), state.report.protocol || "Main CAN bus"),
          h("span", {}, h("b", {}, "Pin 16"), volts()),
          h("span", {}, h("b", {}, "Pins 4 and 5"), "Ground"))
        : link !== "simulated"
          ? state.problems[link]
            ? h("div", { class: "alarm" }, h("h2", {}, "Not ready"),
              h("p", {}, state.problems[link]))
            : h("p", {}, "Plug the cable into the car, turn the ignition on and leave the "
              + "engine off. The car is recognised by its VIN. Nothing is changed on the car.")
          : h("p", {}, "A simulated car answers with made-up readings, for trying the screens.")),
    h("div", { class: "stack" }, side));
}
async function connect() {
  const body = link !== "simulated" ? { link }
    : { link, vehicle: $("vehicle").value, fault: $("fault").value };
  resetLive();
  state = await api("/api/connect", body);
  voltage = state.report.voltage;
}
async function disconnect() {
  state = await api("/api/disconnect", {});
  resetLive();
  voltage = null;
  screen = "connect";
}
async function rescan() {
  state = await api("/api/scan", {});
  voltage = state.report.voltage;
}

/* Codes */
const moduleName = (address, ecu) => ecu.name ? ecu.name.replace(/^SIM-/, "")
  : `Module ${address}`;

function codesScreen() {
  const ecus = Object.entries(state.report.ecus);
  const rows = [];
  const silent = [];
  for (const [address, ecu] of ecus) {
    const name = moduleName(address, ecu);
    if (ecu.stored === null || ecu.pending === null) silent.push(name);
    for (const kind of ["stored", "pending", "permanent"]) {
      for (const code of ecu[kind] || []) {
        rows.push(h("li", {}, h("strong", {}, code),
          h("span", {}, codeText[code] || "Specific to this maker; look it up in the service manual",
            h("small", {}, name)),
          h("span", { class: `state ${kind}` }, sentence(kind).slice(0, -1))));
      }
    }
  }
  const main = ecus.find(([, e]) => e.readiness && e.readiness.monitors) || [null, {}];
  const ready = main[1].readiness;
  const light = ecus.some(([, e]) => e.readiness && e.readiness.warning_light);
  const count = rows.length;
  return h("div", { class: "split" },
    h("div", { class: "stack" },
      h("h1", {}, count ? `${silent.length ? "At least " : ""}${count} trouble code${count === 1 ? "" : "s"}`
        : silent.length ? "Codes not read" : "No trouble codes"),
      silent.length ? h("div", { class: "alarm" },
        h("h2", {}, `No reply from ${silent.join(" and ")}`),
        h("p", {}, "It may still have codes. Check the cable and ignition, then scan again.")) : null,
      count ? h("ul", { class: "codes" }, rows) : null),
    h("div", { class: "stack" },
      h("p", { class: light ? "lamp-on" : "calm" }, `Warning light is ${light ? "on" : "off"}`),
      ready ? h("div", {}, h("h2", {}, "Emissions self-tests"),
        h("ul", { class: "checks" }, Object.entries(ready.monitors).map(([name, done]) =>
          h("li", { class: done ? "calm" : "todo" }, h("span", {}, name),
            h("span", {}, done ? "Done" : "Not done"))))) : null,
      h("button", { class: "key", onclick: () => act(rescan, "Scanned again") }, "Scan again"),
      h("button", { class: "key", onclick: () => act(() => api("/api/save", {}), "Report saved") },
        "Save report"),
      count && !silent.length && state.can_clear ? h("button", { class: "key danger", onclick: () => act(askClear) },
        "Clear codes") : null));
}

async function askClear() {
  const { confirm } = await api("/api/clear/prepare", {});
  const dialog = $("dialog");
  let timer;
  const hold = h("button", { class: "key danger hold" }, "Hold to clear codes", h("i"));
  const down = (e) => {
    if (timer || (e.type === "keydown" && !["Enter", " "].includes(e.key))) return;
    e.preventDefault();
    hold.classList.add("down");
    timer = setTimeout(() => {
      dialog.close();
      act(async () => {
        state = await api("/api/clear", { confirm });
        voltage = state.report.voltage;
      }, "Codes cleared. The earlier report is in Saved.");
    }, HOLD_MS);
  };
  const up = () => { clearTimeout(timer); timer = null; hold.classList.remove("down"); };
  hold.addEventListener("pointerdown", down);
  hold.addEventListener("keydown", down);
  for (const e of ["pointerup", "pointerleave", "pointercancel", "keyup", "blur"]) {
    hold.addEventListener(e, up);
  }
  dialog.onclose = up;
  dialog.replaceChildren(h("div", { class: "stack" },
    h("h1", {}, "Clear all codes?"),
    h("p", {}, "This also resets the emissions self-tests. The car may fail an inspection until "
      + "it has been driven enough to finish them. If the fault is still there, the codes come back."),
    h("p", {}, "A report is saved first."),
    h("div", { class: "spread" },
      h("button", { class: "key main", onclick: () => dialog.close() }, "Keep codes"), hold)));
  dialog.showModal();
}

/* Live data */
function resetLive() { traces = new Map(); stamps = []; latest = {}; lost = false; }
const digits = (v) => Math.abs(v) >= 100 ? 0 : 1;
const show = (v) => v == null ? "--" : v.toFixed(digits(v));

function liveScreen() {
  if (!state.pids.some((p) => p.pid === picked)) picked = state.pids[0]?.pid;
  const item = state.pids.find((p) => p.pid === picked);
  if (!item) return h("h1", {}, "This car offers no live data");
  return h("div", { class: "live" },
    h("div", { class: "rows" }, state.pids.map((p) => h("button", {
      "data-pid": p.pid, "aria-pressed": String(p.pid === picked),
      onclick: () => {
        picked = p.pid;
        const at = document.querySelector(".rows").scrollTop;
        render();
        document.querySelector(".rows").scrollTop = at;
      },
    }, h("span", {}, p.name), h("b", {})))),
    h("div", { class: "trace" },
      h("h2", {}, item.name),
      h("div", { class: "big", id: "big" }),
      h("canvas", { id: "plot", role: "img", "aria-label": `Graph of ${item.name}` }),
      h("div", { class: "spread" }, h("span", { id: "rate" }),
        h("button", { class: `key ${state.recording ? "danger" : ""}`, onclick: () => act(record,
          state.recording ? "Recording saved" : "Recording started") },
        state.recording ? "Stop recording" : "Record"))));
}
async function record() {
  state.recording = (await api("/api/record", { on: !state.recording })).recording;
}
function paintLive() {
  for (const b of document.querySelectorAll(".rows button")) {
    const p = state.pids.find((x) => x.pid === Number(b.dataset.pid));
    b.querySelector("b").textContent = `${show(latest[p.pid])} ${p.unit}`;
  }
  const item = state.pids.find((p) => p.pid === picked);
  const big = $("big");
  if (!item || !big) return;
  big.replaceChildren(`${show(latest[picked])} `, h("span", {}, item.unit));
  const n = stamps.length;
  const rate = n > 1 ? (n - 1) * 1000 / (stamps[n - 1] - stamps[0]) : 0;
  $("rate").textContent = lost ? "No answer from the car" : n > 1
    ? `${rate.toFixed(1)} readings a second` : "Reading";
  plot($("plot"), traces.get(picked) || []);
}
function plot(canvas, points) {
  const scale = devicePixelRatio || 1;
  const w = canvas.clientWidth, height = canvas.clientHeight;
  if (canvas.width !== Math.round(w * scale) || canvas.height !== Math.round(height * scale)) {
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(height * scale);
  }
  const g = canvas.getContext("2d");
  const css = getComputedStyle(document.documentElement);
  g.setTransform(scale, 0, 0, scale, 0, 0);
  g.clearRect(0, 0, w, height);
  if (points.length < 2) return;
  let low = Math.min(...points), high = Math.max(...points);
  const room = Math.max((high - low) * 0.15, Math.abs(high) * 0.02, 0.5);
  low -= room; high += room;
  const y = (v) => height - 12 - (v - low) / (high - low) * (height - 24);
  g.font = "500 17px Barlow, sans-serif";
  g.fillStyle = css.getPropertyValue("--muted");
  g.strokeStyle = css.getPropertyValue("--rule");
  for (const v of [low + room, high - room]) {
    g.beginPath(); g.moveTo(76, y(v)); g.lineTo(w - 12, y(v)); g.stroke();
    g.fillText(show(v), 12, y(v) + 6);
  }
  g.strokeStyle = css.getPropertyValue("--petrol");
  g.lineWidth = 3;
  g.beginPath();
  points.forEach((v, i) => g.lineTo(76 + i * (w - 88) / (HISTORY - 1), y(v)));
  g.stroke();
}

/* Vehicle and saved files */
function carScreen() {
  const r = state.report;
  return h("div", { class: "stack" },
    h("h1", {}, r.vin || "This car did not report a VIN"),
    r.vin ? h("p", { class: r.vin_check_digit_ok ? "calm" : "todo" }, r.vin_check_digit_ok
      ? "The VIN passes its check digit."
      : "The VIN fails the North American check digit. Compare it with the car.") : null,
    h("p", {}, [state.vehicle, r.adapter, r.protocol].filter(Boolean).join(", ")),
    h("table", {}, h("thead", {}, h("tr", {}, ["Module", "Address", "Stored", "Pending", "First fault", "Software"]
      .map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", {}, Object.entries(r.ecus).map(([address, e]) => h("tr", {},
      h("td", {}, moduleName(address, e)), h("td", {}, address),
      h("td", { class: e.stored === null ? "lamp-on" : "" }, e.stored?.length ?? "No reply"),
      h("td", { class: e.pending === null ? "lamp-on" : "" }, e.pending?.length ?? "No reply"),
      h("td", {}, e.freeze_code || "None"),
      h("td", {}, e.calibrations.join(", ") || "Not reported"))))),
    h("p", {}, "Generic OBD covers emissions-related modules. Brakes, airbags and body modules "
      + "need maker-specific support, which is planned for later."));
}
function savedScreen() {
  const body = h("div", {}, h("p", {}, "Loading"));
  api("/api/saved").then(({ files }) => body.replaceChildren(files.length
    ? h("table", {}, h("thead", {}, h("tr", {}, ["File", "Kind", "Saved", "Size"]
      .map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", {}, files.map((f) => h("tr", {}, h("td", {}, f.name),
      h("td", {}, f.name.startsWith("live") ? "Recording" : "Report"),
      h("td", {}, new Date(f.saved * 1000).toLocaleString([], { dateStyle: "medium",
        timeStyle: "short" })),
      h("td", {}, `${Math.max(1, Math.round(f.bytes / 1024))} KB`)))))
    : h("p", {}, "Nothing saved yet. Save a report from Codes, or record from Live data.")),
  (e) => body.replaceChildren(h("p", {}, e.message)));
  return h("div", { class: "stack" }, h("h1", {}, "Saved files"),
    h("p", {}, "Files are in the reports and recordings folders. VINs are masked."), body);
}

const VIEWS = { connect: connectScreen, codes: codesScreen, live: liveScreen, car: carScreen,
  saved: savedScreen };
function render() {
  if (!state) return;
  if (!state.connected && ["codes", "live", "car"].includes(screen)) screen = "connect";
  renderStatus();
  renderNav();
  $("screen").replaceChildren(VIEWS[screen]());
  if (screen === "live") paintLive();
}

/* While moving, hide everything except the recording state. */
function lockWhileMoving(speed) {
  const box = $("moving");
  if (speed == null) return;  // keep the last known state if speed is missing
  const moving = speed > state.moving_kmh;
  if (moving === !box.hidden) return;
  box.hidden = !moving;
  if (!moving) return;
  $("dialog").close();
  box.replaceChildren(h("div", {}, state.recording ? "Recording" : "Car is moving"),
    h("button", { class: "key", onclick: () => act(async () => {
      await disconnect();
      box.hidden = true;
    }) }, "Disconnect"));
  box.querySelector("button").focus();
}

/* Notice a cable being plugged in, and keep the unit's battery level current. */
async function refreshCable() {
  try {
    const fresh = await api("/api/state");
    if (state.connected || busy) return;
    const changed = fresh.problems[link] !== state.problems[link];
    state = fresh;
    if (changed && screen === "connect") render(); else renderStatus();
  } catch { /* the next action reports it */ }
}

async function poll() {
  let wait = 1000;
  if (state && !state.connected && (link !== "simulated" || state.power) && !busy) await refreshCable();
  if (state?.connected && !busy) {
    const all = screen === "live" || state.recording;
    if (screen === "live") wait = 120;
    const from = state;
    try {
      const pids = all ? state.pids.map((p) => p.pid).join(",") : "";
      const r = await api(`/api/live?pids=${pids}`);
      if (state?.connected && state.vehicle === from.vehicle) {
        const wasLost = lost;
        lost = false;
        voltage = r.voltage;
        if (JSON.stringify(r.power) !== JSON.stringify(state.power)) {
          state.power = r.power;
          renderStatus();
        }
        lockWhileMoving(r.values[0x0d]);
        if (all) {
          latest = r.values;
          stamps = [...stamps, performance.now()].slice(-20);
          for (const [pid, v] of Object.entries(r.values)) {
            const list = traces.get(Number(pid)) || [];
            list.push(v);
            traces.set(Number(pid), list.slice(-HISTORY));
          }
          if (screen === "live" && $("big")) paintLive();
        }
        if (wasLost) renderStatus();
        else if ($("volts")) $("volts").textContent = volts();
      }
    } catch {
      if (state?.connected && !lost) { lost = true; latest = {}; renderStatus(); }
      if (screen === "live" && $("big")) paintLive();
      wait = 1000;
    }
  }
  setTimeout(poll, wait);
}

(async () => {
  setTheme(store.get("theme") || "day");
  try {
    [state, codeText] = await Promise.all([api("/api/state"),
      fetch("codes.json").then((r) => r.json())]);
    voltage = state.report?.voltage ?? null;
    render();
    poll();
  } catch (e) {
    $("screen").replaceChildren(h("h1", {}, "Cannot start"), h("p", {}, e.message));
  }
})();
