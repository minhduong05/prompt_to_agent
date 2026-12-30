"use strict";

const $ = id => document.getElementById(id);
const all = selector => document.querySelectorAll(selector);
const icons = {
  spark: "M10 3Q10 12 2 13Q10 13 10 22Q11 13 19 13Q11 12 10 3ZM19 2V8M16 5H22",
  grid: "M3 3H10V10H3ZM14 3H21V10H14ZM3 14H10V21H3ZM14 14H21V21H14Z",
  stack: "M2 7L12 2L22 7L12 12ZM2 12L12 17L22 12M2 17L12 22L22 17",
  book: "M12 6Q7 3 2 5V20Q7 18 12 21Q17 18 22 20V5Q17 3 12 6V21",
  plus: "M5 12H19M12 5V19",
  sheet: "M6 2H14L19 7V22H5V2ZM14 2V7H19M8 11H16M8 15H16M8 19H16M11 11V19",
  chat: "M21 14Q21 18 17 18H10L4 22V17Q2 16 2 13V8Q2 4 6 4H17Q21 4 21 8ZM7 9H16M7 13H13",
  mail: "M2 6Q2 4 4 4H20Q22 4 22 6V18Q22 20 20 20H4Q2 20 2 18ZM2 6L12 13L22 6",
  shield: "M12 2L21 6V11Q21 18 12 22Q3 18 3 11V6ZM12 8V12M12 16V16.2",
  cube: "M12 2L21 7V17L12 22L3 17V7ZM3 7L12 12L21 7M12 12V22",
  play: "M6 3L21 12L6 21Z",
  send: "M12 20V4M5 11L12 4L19 11",
};
for (const i of all("[data-i]")) {
  i.setAttribute("aria-hidden", "true");
  i.innerHTML = '<svg viewBox="0 0 24 24"><path d="' + icons[i.dataset.i] + '"/></svg>';
}
const samples = {
  crm: "Tạo agent đọc doanh thu từ CRM và xuất dữ liệu ra file Excel, số tiền dùng VND.",
  qa: "Tạo trợ lý VietinBank hỏi đáp, trả lời bằng tiếng Việt có dấu.",
  mail: "Tạo agent gửi email bằng hộp thư nội bộ. Hỏi địa chỉ, tiêu đề và nội dung khi chạy.",
  zalo: "Tạo agent bắt buộc gửi báo cáo qua Zalo OA. Không được thay bằng email.",
};
const labels = { ready: "Sẵn sàng", needs_clarification: "Cần làm rõ", unsupported: "Chưa hỗ trợ" };
const select = $("turn-picker");
const input = $("message");
const intro = $("intro");
const dialog = $("agent");
const toast = $("toast");
// crypto.randomUUID chỉ khả dụng trong secure context, DEV có thể dùng HTTP nội bộ.
const newId = () => crypto.randomUUID?.() ??
  Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2,"0")).join("");
const visible = value => /[\p{L}\p{N}\p{P}\p{S}]/u.test(value);
const session = (() => {
  const id = newId();
  try {
    const saved = localStorage.getItem("pta-studio");
    if (saved) return saved;
    localStorage.setItem("pta-studio", id);
  } catch { /* Bộ nhớ tạm cho tab này. */ }
  return id;
})();
let turns, conversation, view, busy = false, agentBusy = false, current, catalog, toastTimer;
let resourceType = "tools";
let retryTurn;
const node = (tag, text, cls) => {
  const e = document.createElement(tag);
  if (text != null) e.textContent = text;
  if (cls) e.className = cls;
  return e;
};
const chips = list => {
  const group = node("div", null, "chips");
  for (const name of list) group.append(node("span", name));
  return group;
};

function notify(message) {
  clearTimeout(toastTimer);
  (dialog.open ? dialog : document.body).append(toast);
  toast.textContent = message;
  toast.hidden = false;
  toastTimer = setTimeout(() => { toast.hidden = true; }, 3800);
}

async function api(path, method = "GET", body, headers = {}) {
  const result = await fetch(path, {
    method, cache: "no-store",
    headers: {"Content-Type": "application/json", "X-Lab-Session": session, ...headers},
    body: body == null ? undefined : JSON.stringify(body),
  });
  if (result.status === 204) return;
  const data = await result.json();
  if (!result.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Dữ liệu không hợp lệ · HTTP " + result.status);
  return data;
}

function page(id) {
  for (const s of all("main > section")) s.hidden = s.id !== id;
  for (const b of all("[data-page]")) {
    if (b.dataset.page === id) b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  }
  if (id === "library") refreshAgents().catch(e => notify(e.message));
  window.scrollTo(0, 0);
}
function setInput(value) {
  input.value = value;
  $("send").disabled = busy || !value.trim();
  input.focus();
}
function reset() {
  if (busy) return;
  conversation = newId();
  retryTurn = null;
  turns = [];
  view = "preview";
  $("messages").replaceChildren(intro);
  $("conversation-id").textContent = conversation;
  $("revision").textContent = "Phiên mới";
  select.replaceChildren(new Option("Chưa có lượt", ""));
  select.disabled = true;
  input.value = "";
  $("send").disabled = true;
  inspect();
}
function bubble(role, message) {
  const e = node("div", null, "bubble " + role);
  e.append(node("small", role === "user" ? "Bạn" : role === "error" ? "Lỗi" : "Agent Studio"),
           document.createTextNode(message));
  $("messages").append(e);
  $("messages").scrollTop = $("messages").scrollHeight;
  return e;
}

function renderProfile(turn) {
  const target = $("profile");
  target.replaceChildren();
  $("welcome").hidden = Boolean(turn);
  if (!turn) return;
  const data = turn.response;
  if (!data) {
    target.append(node("p", "Đang phân tích yêu cầu…"));
    return;
  }
  if (!data.status) {
    target.append(node("p", typeof data.detail === "string" ? data.detail : "Xem thông tin lỗi trong Response."));
    return;
  }
  const p = data.profile;
  target.append(node("span", labels[data.status], "tag " + (data.status === "ready" ? "ok" : "warn")));
  if (data.assistant_message) target.append(node("p", data.assistant_message.content));
  if (!p) return;
  target.append(node("h3", p.name), node("p", p.description), node("div", "Model", "eyebrow"),
    node("p", p.provider + " / " + p.model), node("div", "Công cụ và skill", "eyebrow"),
    chips([...p.tools, ...(p.skills || [])]));
  if (!p.tools.length && !p.skills?.length) target.append(node("p", "Không gắn tài nguyên ngoài."));
  const details = node("details");
  details.append(node("summary","Hướng dẫn agent"), node("p", data.builder_payload?.instructions ?? p.instructions));
  target.append(details);
  for (const issue of data.creation_feedback.missing_capabilities) {
    target.append(node("p", (issue.required ? "Bắt buộc thiếu " : "Tùy chọn thiếu ") + issue.capability));
  }
}

function active() { return turns[Number(select.value)]; }
function inspect() {
  const turn = active();
  const payload = turn?.response?.builder_payload;
  const value = view === "payload" ? payload : turn?.[view];
  $("trace-id").textContent = turn?.trace ?? "—";
  $("metrics").textContent = turn?.elapsed ? (turn.http ?? "Lỗi") + " · " + turn.elapsed + " s · " + (turn.calls ?? "—") + " LLM" : "";
  $("preview").hidden = view !== "preview";
  $("raw").hidden = view === "preview";
  $("inspection").textContent = value != null ? JSON.stringify(value, null, 2) :
    view === "payload" ? "Chưa có payload Builder." : "Chưa có dữ liệu.";
  $("copy-json").disabled = !value;
  $("copy-curl").disabled = !payload;
  $("build-area").hidden = !catalog || !payload || turn.response.status !== "ready";
  $("create").disabled = busy || agentBusy;
  $("create-label").textContent = turn?.savedId ? "Mở agent đã lưu" : "Tạo agent mẫu";
  for (const b of all("[data-view]")) b.setAttribute("aria-pressed", String(b.dataset.view === view));
  renderProfile(turn);
}

async function sendTurn(event) {
  event.preventDefault();
  if (busy || !visible(input.value)) return;
  busy = true;
  const turn = {request:{conversation_id:conversation, message:input.value.trim()}};
  // Chỉ dùng lại khóa sau lỗi truyền tin. Cùng nội dung ở một lượt mới vẫn cần khóa mới.
  turn.key = retryTurn?.request.message === turn.request.message ? retryTurn.key : newId();
  retryTurn = null;
  const idx = turns.push(turn) - 1;
  if (!idx) select.replaceChildren();
  const opt = new Option("Lượt " + (idx+1) + " · Đang xử lý", String(idx));
  select.add(opt);
  select.disabled = false;
  select.value = String(idx);
  view = "preview";
  intro.remove();
  for (const el of all(".suggest")) el.remove();
  bubble("user", turn.request.message);
  const pending = bubble("assistant","Đang phân tích yêu cầu…");
  $("new-chat").disabled = true;
  setInput("");
  $("activity").textContent = "Đang xử lý…";
  inspect();
  const start = performance.now();
  try {
    const res = await fetch("/v1/agent-profiles", {
      method:"POST", headers:{"Content-Type":"application/json", "Idempotency-Key":turn.key},
      body: JSON.stringify(turn.request),
    });
    turn.http = res.status;
    turn.trace = res.headers.get("X-Trace-ID");
    turn.calls = res.headers.get("X-LLM-Attempts");
    const data = turn.response = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Yêu cầu không hợp lệ. Xem Response.");
    $("revision").textContent = "Bản " + data.revision;
    bubble("assistant", data.assistant_message?.content || data.creation_feedback.user_message);
    opt.textContent = "Lượt " + (idx+1) + " · " + labels[data.status];
    if (data.creation_feedback.missing_information.some(x => x.field.toLowerCase().includes("crm"))) {
      const tip = node("button", "Dùng CRM nội bộ VietinBank ↗", "suggest");
      tip.onclick = () => setInput("Dùng CRM nội bộ VietinBank");
      $("messages").append(tip);
    }
    if (data.builder_payload && catalog) {
      const go = node("button", "Xem cấu hình trong Builder ↗", "suggest");
      go.onclick = () => {
        select.value = String(idx);
        view = "preview";
        inspect();
        $("create").focus();
      };
      $("messages").append(go);
    }
  } catch (e) {
    opt.textContent = "Lượt " + (idx+1) + " · Lỗi";
    turn.response ??= {detail:e.message};
    bubble("error", e.message);
    if (!turn.http || turn.http >= 500 || turn.http === 409 || turn.http === 200) retryTurn = turn;
    if (!input.value) input.value = turn.request.message;
  } finally {
    pending.remove();
    turn.elapsed = ((performance.now()-start)/1000).toFixed(2);
    busy = false;
    $("new-chat").disabled = false;
    $("send").disabled = !visible(input.value);
    $("activity").textContent = "Enter để gửi · Shift + Enter để xuống dòng";
    inspect();
    $("messages").scrollTop = $("messages").scrollHeight;
    if (!$("design").hidden) input.focus();
  }
}

function renderResources() {
  const text = $("search").value.toLocaleLowerCase("vi").trim();
  const cards = $("resources");
  cards.replaceChildren();
  for (const b of all("[data-type]")) b.setAttribute("aria-pressed", String(b.dataset.type === resourceType));
  for (const item of catalog?.[resourceType] || []) {
    if (!JSON.stringify(item).toLocaleLowerCase("vi").includes(text)) continue;
    const card = node("article", null, "card");
    card.append(node("small",item.availability === "available" ? "Có sẵn" : item.availability),
      node("h3", item.name), node("p",item.description), chips(item.capabilities || []));
    cards.append(card);
  }
  if (!cards.childElementCount) cards.append(node("p","Không có tài nguyên phù hợp."));
}

async function refreshAgents() {
  const agents = await api("/api/agents");
  $("agent-count").textContent = agents.length;
  $("agents").replaceChildren();
  for (const agent of agents) {
    const card = node("button", null, "card");
    const p = agent.payload;
    card.append(node("small",p.model + " · Bản " + agent.version), node("h3",p.name),
                node("p",p.description), chips([...p.tools, ...(p.skills || [])]));
    card.onclick = () => openAgent(agent);
    $("agents").append(card);
  }
  if (!agents.length) $("agents").append(node("p","Chưa có agent. Hãy tạo cấu hình trong Chat Lab."));
}

function openAgent(agent) {
  current = agent;
  const p = agent.payload;
  $("dialog-title").textContent = p.name;
  $("version").textContent = "Bản " + agent.version;
  $("bindings").replaceChildren(...chips([p.model, ...p.tools, ...(p.skills || [])]).childNodes);
  for (const id of ["name","description","instructions"]) $(id).value = p[id];
  $("settings").open = false;
  $("trial").value = p.conversation_starters[0];
  $("fault").replaceChildren(new Option("Chạy bình thường", ""));
  for (const name of p.tools) $("fault").add(new Option("Giả lập lỗi " + name, name));
  $("result").replaceChildren();
  if (!dialog.open) dialog.showModal();
}

async function action(work) {
  if (agentBusy) return;
  agentBusy = true;
  const controls = ["create","run","save","delete","close"];
  for (const id of controls) $(id).disabled = true;
  try { await work(); }
  catch (e) { notify(e.message); }
  finally {
    agentBusy = false;
    for (const id of controls) $(id).disabled = false;
    $("create").disabled = busy;
  }
}

$("create").onclick = () => action(async () => {
  const turn = active();
  const data = turn?.response;
  if (!data?.builder_payload || data.status !== "ready") return;
  const agent = turn.savedId ? await api("/api/agents/" + turn.savedId) :
    await api("/api/agents", "POST", data.builder_payload, {"Idempotency-Key":data.request_id});
  turn.savedId = agent.id;
  inspect();
  openAgent(agent);
  await refreshAgents();
});
$("save").onclick = () => action(async () => {
  const payload = {...current.payload};
  for (const id of ["name","description","instructions"]) {
    payload[id] = $(id).value.trim();
    if (!payload[id]) throw new Error("Điền đầy đủ tên, mô tả và hướng dẫn.");
  }
  const agent = await api("/api/agents/" + current.id, "PUT", payload, {"If-Match":String(current.version)});
  openAgent(agent);
  notify("Đã lưu thay đổi.");
  await refreshAgents();
});
$("delete").onclick = () => action(async () => {
  if (!confirm("Xóa agent mẫu này khỏi thư viện?")) return;
  await api("/api/agents/" + current.id, "DELETE", null, {"If-Match":String(current.version)});
  for (const turn of turns) if (turn.savedId === current.id) delete turn.savedId;
  dialog.close();
  inspect();
  await refreshAgents();
});
$("run").onclick = () => action(async () => {
  const target = $("result");
  target.replaceChildren();
  if (!$("trial").value.trim()) throw new Error("Nhập dữ liệu để chạy thử.");
  const data = await api("/api/agents/" + current.id + "/runs", "POST", {
    message:$("trial").value.trim(), fail_tool:$("fault").value || null,
  });
  for (const step of data.steps) {
    target.append(node("span",(step.status === "ok" ? "✓ " : "× ") + step.name, "tag " + step.status),
                  node("p",step.detail));
  }
  target.append(node("p",data.output));
  if (data.xlsx) {
    const link = node("a","Tải Excel mẫu ↓");
    link.href = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + data.xlsx;
    link.download = "doanh-thu-mau.xlsx";
    target.append(link);
  }
  dialog.scrollTop = dialog.scrollHeight;
});
dialog.oncancel = e => { if (agentBusy) e.preventDefault(); };
$("close").onclick = () => dialog.close();
$("new-chat").onclick = () => { reset(); input.focus(); };
$("to-chat").onclick = () => { page("design"); if (!busy) reset(); input.focus(); };
$("explore").onclick = () => page("catalog");
for (const b of all("[data-page]")) b.onclick = () => page(b.dataset.page);
for (const b of all("[data-sample]")) b.onclick = () => setInput(samples[b.dataset.sample]);
for (const b of all("[data-type]")) b.onclick = () => { resourceType = b.dataset.type; renderResources(); };
for (const b of all("[data-view]")) b.onclick = () => { view = b.dataset.view; inspect(); };
$("search").oninput = renderResources;
select.onchange = inspect;
input.oninput = () => { $("send").disabled = busy || !visible(input.value); };
input.onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
};
$("composer").onsubmit = sendTurn;
async function copy(text) {
  try { await navigator.clipboard.writeText(text); notify("Đã sao chép."); }
  catch { notify("Không thể sao chép. Hãy kiểm tra quyền clipboard."); }
}
$("copy-json").onclick = () => copy($("inspection").textContent);
$("copy-curl").onclick = () => {
  const body = JSON.stringify(active().response.builder_payload).replaceAll("'", "'\\''");
  const url = catalog ? location.origin : "http://localhost:3080";
  const auth = catalog ? "'X-Lab-Session: " + session + "'" : '"Authorization: Bearer $TOKEN"';
  copy("curl -s -X POST '" + url + "/api/agents' -H " + auth + " -H 'Content-Type: application/json' -d '" + body + "'");
};

async function start() {
  reset();
  try {
    catalog = await api("/api/lab/catalog");
    $("mode").textContent = catalog.mock ? "LLM giả lập" : "LLM thật";
    $("mode").classList.toggle("live", !catalog.mock);
    $("mode").title = catalog.model;
    $("notice").textContent = catalog.mock ? "Dữ liệu mẫu · Chọn một trong bốn kịch bản để thử, không tốn quota." :
      "Đang dùng " + catalog.model + " · Mỗi lượt gửi có thể tốn quota. Chỉ nhập dữ liệu mẫu.";
    $("catalog-count").textContent = catalog.tools.length + " tool · " + catalog.skills.length + " skill · Skill " + (catalog.native ? "đang bật" : "đang tắt");
    $("catalog-note").textContent = "Catalog giả lập · " + $("catalog-count").textContent;
    $("builder-mode").textContent = "Giả lập";
    renderResources();
    inspect();
    await refreshAgents();
  } catch (e) {
    if (catalog) return notify(e.message);
    $("mode").textContent = "API độc lập";
    $("notice").textContent = "API có thể gọi LLM thật. Chỉ nhập dữ liệu mẫu.";
    $("catalog-count").textContent = "Chạy examples.run_chat_lab để mở Builder giả lập.";
    for (const b of all('[data-page]:not([data-page="design"]), #explore, #agent-count')) b.hidden = true;
    $("builder-mode").textContent = "Chỉ xem";
  }
}
start();
