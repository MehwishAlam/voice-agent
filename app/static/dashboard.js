// Front desk view: the record list, the registration sheet and live call updates.
import { setUpBrowserCalls } from "/static/browser-call.js";

const $ = (id) => document.getElementById(id);

// Each section of the sheet: [field, label, size, required?]
const FORM = [
  ["Patient", [
    ["first_name", "First name", "", true], ["last_name", "Last name", "", true],
    ["date_of_birth", "Date of birth", "", true], ["sex", "Sex", "", true],
  ]],
  ["Contact", [
    ["phone_number", "Phone", "", true], ["email", "Email", ""],
    ["address_line_1", "Street address", "wide", true], ["address_line_2", "Apartment or unit", "third"],
    ["city", "City", "third", true], ["state", "State", "third", true], ["zip_code", "ZIP code", "third", true],
  ]],
  ["Insurance and emergency contact", [
    ["insurance_provider", "Insurance", ""], ["insurance_member_id", "Member ID", ""],
    ["emergency_contact_name", "Emergency contact", ""], ["emergency_contact_phone", "Emergency phone", ""],
    ["preferred_language", "Preferred language", ""],
  ]],
];
const REQUIRED = FORM.flatMap(([, fields]) => fields).filter((f) => f[3]).map((f) => f[0]);
const STATES = {
  registered: "Registered", updated: "Record updated", incomplete: "Needs follow-up", in_progress: "On the line",
};
const MAX_CALL_MS = 25 * 60 * 1000; // Calls are capped at 20 minutes, so older "live" ones ended.

const state = { tab: "patients", query: "", patients: [], calls: [], loaded: false, seen: {}, drawn: "" };

// --- Helpers -------------------------------------------------------------------------------

// Everything callers say is untrusted, so text is only ever added as text, never as HTML.
function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((c) => c != null));
  return node;
}

function button(className, text, onClick) {
  const node = el("button", className, text);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

const phone = (n) => n?.replace(/^\+?1?(\d{3})(\d{3})(\d{4})$/, "($1) $2-$3");
const fullDate = (t) => new Date(t).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const count = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;

function shortDate(value) {
  const date = new Date(value);
  const today = date.toDateString() === new Date().toDateString();
  return today
    ? date.toLocaleTimeString([], { timeStyle: "short" })
    : date.toLocaleDateString([], { month: "short", day: "numeric" });
}

class Locked extends Error {}

async function api(path) {
  const key = sessionStorage.getItem("apiKey");
  const response = await fetch(path, { headers: key ? { "X-API-Key": key } : {} });
  if (response.status === 401) throw new Locked();
  const body = await response.json();
  if (body.error) throw new Error(body.error.message);
  return body.data;
}

const isConnected = (call) => !call.ended_at && Date.now() - new Date(call.started_at) < MAX_CALL_MS;

function callState(call) {
  return call.status === "in_progress" && !isConnected(call) ? "incomplete" : call.status;
}

const nameOf = (record) => [record.first_name, record.last_name].filter(Boolean).join(" ");
const patientOf = (call) => state.patients.find((p) => p.patient_id === call.patient_id);
const callTitle = (call) => nameOf(patientOf(call) ?? call.draft) || phone(call.caller_number) || "Unknown caller";

// The open record lives in the address bar, so links and the back button work.
function selection() {
  const [kind, id] = location.hash.slice(1).split("/");
  if (kind === "patient") return { kind, record: state.patients.find((p) => p.patient_id === id) };
  if (kind === "call") return { kind, record: state.calls.find((c) => c.call_id === decodeURIComponent(id)) };
  return {};
}
const patientLink = (p) => `patient/${p.patient_id}`;
const callLink = (c) => `call/${encodeURIComponent(c.call_id)}`;

// --- Record list ---------------------------------------------------------------------------

function row(link, title, detail, aside, asideClass) {
  const node = button("row", "", () => { location.hash = link; });
  node.dataset.link = link;
  node.append(el("strong", "", title), el("small", "aside", aside), el("small", "", detail));
  if (asideClass) node.lastChild.className = asideClass;
  if (location.hash.slice(1) === link) node.setAttribute("aria-current", "true");
  return node;
}

function drawList() {
  const focused = document.activeElement?.dataset?.link;
  const live = state.calls.filter((c) => callState(c) === "in_progress");
  $("live").replaceChildren(...live.map((call) => {
    const given = REQUIRED.filter((f) => call.draft[f]).length;
    const detail = call.updating_patient_id || call.patient_id ? "On the line now" : `On the line now, ${given} of ${REQUIRED.length} details`;
    const node = row(callLink(call), callTitle(call), detail, shortDate(call.started_at));
    node.querySelector("strong").prepend(el("span", "pulse"));
    return node;
  }));

  const words = state.query.toLowerCase();
  const digits = words.replace(/\D/g, "");
  const matches = (...values) => !words || values.some((v) => v?.toLowerCase().includes(words))
    || (digits.length > 2 && !/[a-z]/.test(words) && values.some((v) => v?.replace(/\D/g, "").includes(digits)));

  const patients = state.patients.filter((p) => matches(nameOf(p), p.phone_number, p.date_of_birth, p.city));
  const calls = state.calls.filter((c) => callState(c) !== "in_progress" && matches(callTitle(c), c.caller_number));
  const rows = state.tab === "patients"
    ? patients.map((p) => row(patientLink(p), nameOf(p), `Born ${p.date_of_birth}, ${p.city}, ${p.state}`, shortDate(p.created_at)))
    : calls.map((c) => row(callLink(c), callTitle(c), STATES[callState(c)], shortDate(c.started_at), `state ${callState(c)}`));
  if (!rows.length && state.loaded) {
    const nothing = state.tab === "patients" ? "No patients yet. They appear here as soon as a caller confirms their details." : "No calls yet.";
    rows.push(el("p", "empty", words ? `Nothing matches “${state.query}”.` : nothing));
  }
  $("list").replaceChildren(...rows);

  $("patient-count").textContent = state.loaded ? state.patients.length : "";
  $("call-count").textContent = state.loaded ? state.calls.length : "";
  $("search").placeholder = state.tab === "patients" ? "Name, phone, birth date or city" : "Name or phone";
  for (const tab of document.querySelectorAll("[data-tab]")) tab.setAttribute("aria-pressed", tab.dataset.tab === state.tab);
  if (focused) document.querySelector(`[data-link="${CSS.escape(focused)}"]`)?.focus();
}

// --- Registration sheet --------------------------------------------------------------------

function sheetForm(record, { key, open = false }) {
  const before = state.seen[key];
  state.seen[key] = { ...record };
  return FORM.flatMap(([title, fields]) => {
    const list = el("dl", "form");
    for (const [name, label, size, required] of fields) {
      const value = name.endsWith("phone") || name === "phone_number" ? phone(record[name]) : record[name];
      const cell = el("div", size, el("dt", "", label), el("dd", "", value ?? (open && required ? "" : "Not given")));
      if (value == null) cell.classList.add("blank");
      if (value == null && open && required) cell.classList.add("needed");
      if (value != null && before && before[name] !== record[name]) cell.classList.add("fresh");
      list.append(cell);
    }
    return [el("h3", "", title), list];
  });
}

function conversation(call) {
  if (!call.transcript) {
    return [el("p", "lede", isConnected(call) ? "The transcript arrives when the call ends." : "No transcript was received for this call.")];
  }
  const turns = [];
  for (const line of call.transcript.split("\n")) {
    const [, speaker, text] = line.match(/^(AI|User): ?(.*)$/) ?? [];
    if (speaker) turns.push([speaker, text]);
    else if (turns.length) turns.at(-1)[1] += `\n${line}`;
    else turns.push(["AI", line]);
  }
  return [el("ol", "talk", ...turns.map(([speaker, text]) =>
    el("li", speaker === "User" ? "caller" : "", el("b", "", speaker === "User" ? "Caller" : "Clara"), text)))];
}

function appointmentText(appointments) {
  const upcoming = appointments.map((a) => a.starts_at_local);
  return upcoming.length ? el("p", "banner", `First appointment: ${upcoming.join(", ")}`) : null;
}

async function patientSheet(patient) {
  const [calls, appointments] = await Promise.all([
    api(`/patients/${patient.patient_id}/calls`), api(`/patients/${patient.patient_id}/appointments`),
  ]);
  const history = calls.map((call, i) => {
    const details = el("details", "call", el("summary", "", `${STATES[callState(call)]} by phone, ${fullDate(call.started_at)}`));
    details.open = i === 0;
    if (call.summary) details.append(el("p", "recap", call.summary));
    details.append(...conversation(call));
    return details;
  });
  return [
    el("h2", "", nameOf(patient)),
    el("p", "lede", `Registered ${fullDate(patient.created_at)}`),
    appointmentText(appointments),
    ...sheetForm(patient, { key: patient.patient_id }),
    el("h3", "", "Calls"),
    ...(history.length ? history : [el("p", "lede", "This record was not created by phone.")]),
    el("p", "meta", `Patient ID ${patient.patient_id}`),
  ];
}

function callSheet(call) {
  const status = callState(call);
  const patient = patientOf(call);
  const hasDraft = Object.keys(call.draft).length > 0;
  const updating = Boolean(call.updating_patient_id);
  const missing = REQUIRED.filter((f) => !call.draft[f]).length;
  const banner = {
    in_progress: updating ? "Clara is updating an existing record."
      : missing ? `Clara is taking details. ${count(missing, "required detail")} to go.` : "All required details are in. Waiting for the caller to confirm.",
    incomplete: hasDraft ? "The call ended before this was saved. Call back to finish the registration." : "The call ended before any details were given.",
  }[status];
  const nodes = [
    el("h2", "", callTitle(call)),
    el("p", "lede", `${STATES[status]}, ${fullDate(call.started_at)}${call.caller_number ? `, from ${phone(call.caller_number)}` : ""}`),
  ];
  if (banner) nodes.push(el("p", `banner ${status}`, banner));
  if (hasDraft || (status === "in_progress" && !patient)) nodes.push(...sheetForm(call.draft, { key: call.call_id, open: !updating }));
  if (patient) {
    const open = button("plain", `Open ${patient.first_name}’s record`, () => { location.hash = patientLink(patient); });
    open.style.marginTop = "20px";
    nodes.push(open);
  }
  nodes.push(el("h3", "", "Conversation"));
  if (call.summary) nodes.push(el("p", "recap", call.summary));
  return [...nodes, ...conversation(call)];
}

function startSheet() {
  const start = el("div", "start");
  if (state.loaded && !state.patients.length) {
    start.append(el("h2", "", "Waiting for the first call"),
      el("p", "", "Call the clinic’s number and give Clara some made-up details. The form fills in here as you speak."));
  } else if (state.loaded) {
    start.append(el("h2", "", "Choose a patient or a call"), el("p", "", "When someone calls, their form fills in here as they speak."));
  }
  const docs = el("a", "", "View the API documentation");
  docs.href = "/docs";
  if (state.loaded) start.append(docs);
  return [start];
}

async function drawSheet() {
  const { kind, record } = selection();
  const signature = JSON.stringify([location.hash, state.loaded, record, kind === "call" && callState(record ?? {})]);
  if (signature === state.drawn) return;
  const moved = JSON.parse(state.drawn || "[]")[0] !== location.hash;
  let nodes;
  if (kind === "patient" && record) nodes = await patientSheet(record);
  else if (kind === "call" && record) nodes = callSheet(record);
  else if (kind && state.loaded) nodes = [el("h2", "", "This record is no longer available")];
  else nodes = startSheet();
  if (JSON.parse(signature)[0] !== location.hash) return; // They have moved on while it loaded.

  state.drawn = signature;
  $("desk").classList.toggle("open", Boolean(kind));
  $("sheet").replaceChildren(button("back", "Back to list", () => { location.hash = ""; }), ...nodes.filter(Boolean));
  if (moved) {
    $("sheet").scrollTop = 0;
    if (kind) $("sheet").focus({ preventScroll: true });
  }
}

// --- Data ----------------------------------------------------------------------------------

const OFFLINE = "Can’t reach the server. Trying again.";

function notify(message) {
  $("notice").textContent = message ?? "";
  $("notice").hidden = !message;
}

function lock(locked) {
  $("gate").hidden = !locked;
  $("desk").hidden = locked;
  if (locked) $("key").focus();
}

async function refresh() {
  const [patients, calls] = await Promise.all([api("/patients?limit=500"), api("/calls?limit=200")]);
  const wasLive = new Set(state.calls.map((c) => c.call_id));
  const changed = JSON.stringify([patients, calls]) !== JSON.stringify([state.patients, state.calls]);
  Object.assign(state, { patients, calls });
  // Bring a new call up by itself, but never pull someone away from what they are reading.
  const arrival = calls.find((c) => callState(c) === "in_progress" && !wasLive.has(c.call_id));
  if (arrival && !location.hash) location.hash = callLink(arrival);
  if (changed || !state.loaded) {
    state.loaded = true;
    drawList();
  }
  await drawSheet();
}

let nextPoll = null;

async function poll() {
  clearTimeout(nextPoll);
  nextPoll = null;
  let delay = 5000;
  if (!document.hidden || !state.loaded) {
    try {
      await refresh();
      lock(false);
      if ($("notice").textContent === OFFLINE) notify(null); // Leave other messages up.
      if (state.calls.some((c) => callState(c) === "in_progress")) delay = 1500;
    } catch (error) {
      if (error instanceof Locked) {
        if (sessionStorage.getItem("apiKey")) notify("That API key was not accepted.");
        sessionStorage.removeItem("apiKey");
        lock(true);
        return; // Submitting the key starts polling again.
      }
      console.error(error);
      notify(OFFLINE);
    }
  }
  nextPoll = setTimeout(poll, delay);
}

$("gate").addEventListener("submit", (event) => {
  event.preventDefault();
  sessionStorage.setItem("apiKey", $("key").value);
  $("key").value = "";
  notify(null);
  poll();
});
for (const tab of document.querySelectorAll("[data-tab]")) {
  tab.addEventListener("click", () => { state.tab = tab.dataset.tab; drawList(); });
}
$("search").addEventListener("input", (event) => { state.query = event.target.value.trim(); drawList(); });
// Catch up at once when someone returns to the tab. nextPoll is null while a poll is running.
document.addEventListener("visibilitychange", () => { if (!document.hidden && nextPoll) poll(); });
window.addEventListener("hashchange", () => {
  drawList();
  drawSheet().catch((error) => { console.error(error); notify("Couldn’t open that record. Try again."); });
});

api("/dashboard-config").then((config) => {
  document.title = `Front desk, ${config.clinic_name}`;
  $("clinic").textContent = config.clinic_name;
  if (config.phone_number) {
    const link = el("a", "", phone(config.phone_number));
    link.href = `tel:${config.phone_number}`;
    $("number").append(el("span", "", "Register by phone "), link);
    $("line").hidden = false;
  }
  setUpBrowserCalls(config, notify);
}).catch(console.error);
drawList();
poll();
