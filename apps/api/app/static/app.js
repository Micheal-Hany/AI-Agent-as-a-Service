"use strict";
const $ = (id) => document.getElementById(id);
const TOOL_LABELS = {
  search_students: "البحث عن طالب", get_student_attendance_summary: "ملخص الحضور", get_class_attendance_trend: "حضور الفصل",
  get_most_absent_students: "الأكثر غياباً", get_student_visitations: "سجل الافتقاد", list_classes: "الفصول",
};
const SUGGESTIONS = ["مين الطلبة الأكتر غياب الشهر ده وآخر افتقاد لكل واحد؟", "اعرضلي فصولي", "نسبة حضور طالب معين الشهر ده"];
let me = null, agentId = null, convId = null, sending = false;

function h(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }

async function api(path, opts = {}) {
  const res = await fetch(path, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...opts });
  let data = null; try { data = await res.json(); } catch (_) { /* no body */ }
  if (res.status === 401 && path !== "/v1/auth/login") { showLogin(); throw new Error("unauthorized"); }
  if (!res.ok) {
    const e = new Error(data && typeof data.detail === "string" ? data.detail : "حصلت مشكلة، جرّب تاني");
    e.status = res.status; throw e;
  }
  return data;
}

function showLogin() { $("app").hidden = true; $("login").hidden = false; $("password").value = ""; }
function showApp() { $("login").hidden = true; $("app").hidden = false; }

function renderWho() {
  const scope = me.is_admin || me.all_classes ? "كل الفصول" : (me.classes.join("، ") || "مفيش فصول");
  $("who").textContent = `${me.name} · ${scope}`;
}

function addMessage(role, text, opts = {}) {
  const box = $("messages"), m = h("div", `msg ${role}${opts.pending ? " pending" : ""}${opts.bad ? " bad" : ""}`);
  m.appendChild(h("div", "", text));
  box.appendChild(m); box.scrollTop = box.scrollHeight;
  $("suggestions").hidden = true;
  return m;
}

function decorate(m, r) {
  m.classList.remove("pending");
  if (r.status && r.status !== "done") m.classList.add("bad");
  const meta = h("div", "meta");
  (r.tools_used || []).forEach((t) => meta.appendChild(h("span", "chip", TOOL_LABELS[t] || t)));
  if (me.is_admin && r.execution_id) {
    const b = h("button", "link", "التفاصيل"); b.type = "button"; b.onclick = () => showDetails(r.execution_id); meta.appendChild(b);
  }
  if (meta.childNodes.length) m.appendChild(meta);
}

async function showDetails(id) {
  const body = $("details-body"); body.replaceChildren(h("p", "muted", "…"));
  $("details").showModal();
  try {
    const d = await api(`/v1/executions/${id}`), ex = d.execution;
    body.replaceChildren(h("h3", "", "تفاصيل التنفيذ"),
      h("p", "muted", `الحالة: ${ex.status} · ${ex.duration_ms} ms · tokens: ${ex.prompt_tokens + ex.completion_tokens}` + (ex.error ? ` · ${ex.error}` : "")));
    d.tool_calls.forEach((t) => {
      const row = h("div", "row"); row.appendChild(h("strong", "", `${t.capability} → ${t.policy_decision}${t.policy_reason ? " (" + t.policy_reason + ")" : ""}`));
      row.appendChild(h("code", "", JSON.stringify(t.params))); row.appendChild(h("span", "", `${t.duration_ms ?? "-"} ms · ${JSON.stringify(t.result_summary)}`));
      body.appendChild(row);
    });
  } catch (e) { body.replaceChildren(h("p", "error", e.message)); }
}

async function send(text) {
  text = text.trim(); if (sending || !text) return;
  sending = true; $("send").disabled = true; $("input").value = ""; autosize();
  addMessage("user", text);
  const pending = addMessage("assistant", "بيفكّر…", { pending: true });
  try {
    if (!convId) convId = (await api("/v1/conversations", { method: "POST", body: JSON.stringify({ agent_id: agentId }) })).conversation_id;
    const r = await api(`/v1/conversations/${convId}/messages`, { method: "POST", body: JSON.stringify({ content: text }) });
    pending.firstChild.textContent = r.content; decorate(pending, r); loadConversations();
  } catch (e) {
    if (e.message !== "unauthorized") { pending.classList.remove("pending"); pending.classList.add("bad"); pending.firstChild.textContent = e.message; }
  } finally { sending = false; $("send").disabled = false; $("messages").scrollTop = $("messages").scrollHeight; $("input").focus(); }
}

async function loadConversations() {
  const list = await api("/v1/conversations"), ul = $("conversations"); ul.replaceChildren();
  list.forEach((c) => {
    const li = h("li"), b = h("button", c.id === convId ? "active" : "", c.title); b.type = "button";
    b.onclick = () => openConversation(c.id); li.appendChild(b); ul.appendChild(li);
  });
}

async function openConversation(id) {
  convId = id; $("messages").replaceChildren(); $("sidebar").classList.remove("open");
  const msgs = await api(`/v1/conversations/${id}/messages`);
  msgs.forEach((m) => addMessage(m.role === "user" ? "user" : "assistant", m.content));
  loadConversations();
}

function newChat() {
  convId = null; $("messages").replaceChildren(); $("suggestions").hidden = false; $("sidebar").classList.remove("open"); loadConversations(); $("input").focus();
}

function autosize() { const t = $("input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 160) + "px"; }

async function start() {
  try { me = await api("/v1/auth/me"); } catch (_) { return; }
  if (me.service) { showLogin(); return; }
  const agents = await api("/v1/agents"); const a = agents.find((x) => x.status === "published");
  if (!a) { showApp(); addMessage("assistant", "مفيش مساعد منشور لسه. كلّم المسؤول.", { bad: true }); return; }
  agentId = a.id; renderWho(); showApp(); newChat();
}

$("login-form").addEventListener("submit", async (ev) => {
  ev.preventDefault(); const err = $("login-error"); err.hidden = true;
  try { await api("/v1/auth/login", { method: "POST", body: JSON.stringify({ email: $("email").value, password: $("password").value }) }); await start(); }
  catch (e) { err.textContent = e.message; err.hidden = false; }
});
$("logout").onclick = async () => { try { await api("/v1/auth/logout", { method: "POST" }); } catch (_) { /* ignore */ } me = null; convId = null; showLogin(); };
$("composer").addEventListener("submit", (ev) => { ev.preventDefault(); send($("input").value); });
$("input").addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); send($("input").value); } });
$("input").addEventListener("input", autosize);
$("new-chat").onclick = newChat;
$("menu").onclick = () => $("sidebar").classList.toggle("open");
$("details-close").onclick = () => $("details").close();
SUGGESTIONS.forEach((s) => { const b = h("button", "", s); b.type = "button"; b.onclick = () => send(s); $("suggestions").appendChild(b); });
start().then(() => { if (!me) showLogin(); });
