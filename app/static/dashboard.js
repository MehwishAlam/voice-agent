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
const TONES = { registered: "success", updated: "information", incomplete: "warning", in_progress: "success" };
const UNKNOWN = "Unknown caller";
const MAX_CALL_MS = 25 * 60 * 1000; // Calls are capped at 20 minutes, so older "live" ones ended.

const state = { query: "", patients: [], calls: [], loaded: false, seen: {}, drawn: "" };

// --- Helpers -------------------------------------------------------------------------------

// Everything callers say is untrusted, so text is only ever added as text, never as HTML.
function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((c) => c != null));
  return node;
}

// A Vivid component, for example vwc("badge", { text: "Registered" }).
function vwc(name, attributes, ...children) {
  const node = el(`vwc-${name}`, "", ...children);
  for (const [key, value] of Object.entries(attributes)) if (value != null) node.setAttribute(key, value);
  return node;
}

function button(label, icon, onClick, className = "") {
  const node = vwc("button", { label, icon, appearance: "outlined", shape: "pill" });
  node.className = className;
  node.addEventListener("click", onClick);
  return node;
}

function avatar(name, size) {
  const initials = name.split(/\s+/).map((word) => word[0]).join("").slice(0, 2).toUpperCase();
  const known = /^\p{L}/u.test(name) && name !== UNKNOWN;
  return vwc("avatar", { appearance: "subtle", connotation: "cta", shape: "pill", size, ...(known ? { initials } : { icon: "user-line" }) });
}

const badge = (status) => vwc("badge", { text: STATES[status], connotation: TONES[status], appearance: "subtle", shape: "pill" });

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
const callTitle = (call) => nameOf(patientOf(call) ?? call.draft) || phone(call.caller_number) || UNKNOWN;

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

function row(link, title, detail, aside, status) {
  const node = el("button", "row", avatar(title),
    el("span", "who", el("strong", "", title), el("small", "", detail)),
    el("span", "aside", el("small", "", aside), status ? badge(status) : null));
  node.type = "button";
  node.addEventListener("click", () => { location.hash = link; });
  node.dataset.link = link;
  if (location.hash.slice(1) === link) node.setAttribute("aria-current", "true");
  return node;
}

const callRow = (c) => row(callLink(c), callTitle(c), c.caller_number ? phone(c.caller_number) : "Browser call", shortDate(c.started_at), callState(c));
const patientRow = (p) => row(patientLink(p), nameOf(p), `Born ${p.date_of_birth}, ${p.city}, ${p.state}`, shortDate(p.created_at));

function liveCard(call) {
  const given = REQUIRED.filter((f) => call.draft[f]).length;
  const collecting = !call.updating_patient_id && !call.patient_id;
  const node = row(callLink(call), callTitle(call), collecting ? `${given} of ${REQUIRED.length} required details` : "Talking to Clara", "", "in_progress");
  node.classList.add("live");
  if (collecting) node.append(progress(given));
  return node;
}

const progress = (given) => vwc("progress", { min: 0, max: REQUIRED.length, value: given, connotation: "success", shape: "rounded", "aria-label": "Required details collected" });

function drawList() {
  const focused = document.activeElement?.dataset?.link;
  $("live").replaceChildren(...state.calls.filter((c) => callState(c) === "in_progress").map(liveCard));

  const words = state.query.toLowerCase();
  const digits = words.replace(/\D/g, "");
  const matches = (...values) => !words || values.some((v) => v?.toLowerCase().includes(words))
    || (digits.length > 2 && !/[a-z]/.test(words) && values.some((v) => v?.replace(/\D/g, "").includes(digits)));
  const fill = (id, rows, nothing) => {
    if (!rows.length && state.loaded) rows = [el("p", "empty", words ? `Nothing matches “${state.query}”.` : nothing)];
    $(id).replaceChildren(...rows);
  };
  fill("patient-list", state.patients.filter((p) => matches(nameOf(p), p.phone_number, p.date_of_birth, p.city)).map(patientRow),
    "No patients yet. They appear here once a caller confirms their details.");
  fill("call-list", state.calls.filter((c) => callState(c) !== "in_progress" && matches(callTitle(c), c.caller_number)).map(callRow), "No calls yet.");

  if (state.loaded) {
    $("patients").setAttribute("label", `Patients (${state.patients.length})`);
    $("calls").setAttribute("label", `Calls (${state.calls.length})`);
  }
  if (focused) document.querySelector(`.index [data-link="${CSS.escape(focused)}"]`)?.focus();
}

// --- Registration sheet --------------------------------------------------------------------

const panel = (title, ...children) => el("section", "panel", el("h3", "", title), ...children);

function heading(name, status, detail) {
  return el("div", "heading", avatar(name, "expanded"),
    el("div", "", el("div", "title", el("h2", "", name), status ? badge(status) : null), el("p", "soft", detail)));
}

const note = (connotation, icon, headline, ...body) => vwc("note", { connotation, icon, headline }, ...body);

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
    return [panel(title, list)];
  });
}

function conversation(call) {
  if (!call.transcript) {
    return [el("p", "soft", isConnected(call) ? "The transcript arrives when the call ends." : "No transcript was received for this call.")];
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

async function patientSheet(patient) {
  const [calls, appointments] = await Promise.all([
    api(`/patients/${patient.patient_id}/calls`), api(`/patients/${patient.patient_id}/appointments`),
  ]);
  const history = calls.map((call, i) => {
    const item = vwc("accordion-item", { heading: `${STATES[callState(call)]}, ${fullDate(call.started_at)}`, "heading-level": 4, appearance: "ghost" },
      call.summary ? el("p", "recap", call.summary) : null, ...conversation(call));
    if (i === 0) item.setAttribute("expanded", "");
    return item;
  });
  return [
    heading(nameOf(patient), null, `Registered ${fullDate(patient.created_at)}`),
    appointments.length ? note("information", "calendar-line", "First appointment", appointments.map((a) => a.starts_at_local).join(", ")) : null,
    ...sheetForm(patient, { key: patient.patient_id }),
    panel("Calls", ...(history.length ? history : [el("p", "soft", "This record was not created by phone.")])),
    el("p", "meta", `Patient ID ${patient.patient_id}`),
  ];
}

function callNote(call, status) {
  const given = REQUIRED.filter((f) => call.draft[f]).length;
  const missing = REQUIRED.length - given;
  if (status === "incomplete") {
    return Object.keys(call.draft).length
      ? note("warning", "warning-line", "Not registered yet", "The call ended before this was saved. Contact the caller to finish the registration.")
      : note("warning", "warning-line", "Nothing to follow up", "The call ended before any details were saved.");
  }
  if (status !== "in_progress") return null;
  if (call.updating_patient_id) return note("success", "call-solid", "Clara is updating an existing record");
  return el("div", "taking", el("strong", "", missing ? "Clara is taking details" : "Waiting for the caller to confirm"),
    el("span", "soft", missing ? `${count(missing, "required detail")} to go` : "All required details are in"), progress(given));
}

function callSheet(call) {
  const status = callState(call);
  const patient = patientOf(call);
  const updating = Boolean(call.updating_patient_id);
  const nodes = [
    heading(callTitle(call), status, `${fullDate(call.started_at)}, ${call.caller_number ? `from ${phone(call.caller_number)}` : "browser call"}`),
    callNote(call, status),
  ];
  if (Object.keys(call.draft).length || (status === "in_progress" && !patient)) nodes.push(...sheetForm(call.draft, { key: call.call_id, open: !updating }));
  if (patient) nodes.push(button(`Open ${patient.first_name}’s record`, "user-line", () => { location.hash = patientLink(patient); }));
  nodes.push(panel("Conversation", call.summary ? el("p", "recap", call.summary) : null, ...conversation(call)));
  return nodes;
}

function figure(value, label, icon) {
  return el("div", "figure", vwc("icon", { name: icon, size: -1 }), el("strong", "", String(value)), el("span", "soft", label));
}

function startSheet() {
  if (!state.loaded) return [];
  const docs = el("a", "", "API documentation");
  docs.href = "/docs";
  if (!state.patients.length && !state.calls.length) {
    return [vwc("empty-state", { headline: "Waiting for the first call", icon: "call-solid", connotation: "cta" },
      "Give Clara some made-up details. The form fills in here as you speak."), el("p", "meta", docs)];
  }
  const today = new Date().toDateString();
  const followUps = state.calls.filter((c) => callState(c) === "incomplete" && Object.keys(c.draft).length);
  return [
    el("h2", "", "Front desk"),
    el("div", "figures",
      figure(state.patients.length, "Patients registered", "group-line"),
      figure(state.calls.filter((c) => new Date(c.started_at).toDateString() === today).length, "Calls today", "call-solid"),
      figure(followUps.length, "Need follow-up", "warning-line")),
    panel("Needs follow-up", ...(followUps.length ? followUps.slice(0, 5).map(callRow) : [el("p", "soft", "Nobody is waiting. Calls that end before saving show up here.")])),
    state.patients.length ? panel("Newest patients", ...[...state.patients].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 5).map(patientRow)) : null,
    el("p", "meta", docs),
  ];
}

async function drawSheet() {
  const { kind, record } = selection();
  const signature = JSON.stringify([location.hash, state.loaded, record, kind === "call" && callState(record ?? {}), !kind && [state.patients, state.calls.map((c) => [c, callState(c)])]]);
  if (signature === state.drawn) return;
  const moved = JSON.parse(state.drawn || "[]")[0] !== location.hash;
  let nodes;
  if (kind === "patient" && record) nodes = await patientSheet(record);
  else if (kind === "call" && record) nodes = callSheet(record);
  else if (kind && state.loaded) nodes = [vwc("empty-state", { headline: "This record is no longer available", icon: "search-line" })];
  else nodes = startSheet();
  if (JSON.parse(signature)[0] !== location.hash) return; // They have moved on while it loaded.

  state.drawn = signature;
  $("desk").classList.toggle("open", Boolean(kind));
  $("sheet").replaceChildren(button("Back", "arrow-left-line", () => { location.hash = ""; }, "back"), ...nodes.filter(Boolean));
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

function unlock() {
  const key = $("key").value;
  if (!key) return;
  sessionStorage.setItem("apiKey", key);
  $("key").value = "";
  notify(null);
  poll();
}
$("gate").addEventListener("submit", (event) => { event.preventDefault(); unlock(); });
$("unlock").addEventListener("click", unlock);
$("key").addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); unlock(); } });
$("search").addEventListener("input", () => { state.query = ($("search").value ?? "").trim(); drawList(); });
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
