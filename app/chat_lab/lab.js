"use strict";

const byId = (id) => document.getElementById(id);
const composer = byId("composer");
const input = byId("message");
const messages = byId("messages");
const intro = byId("intro");
const turnPicker = byId("turn-picker");
const copyCurl = byId("copy-curl");
const viewButtons = document.querySelectorAll("[data-view]");

let conversationId;
let turns;
let view = "request";
let busy = false;

function showInspection() {
  const turn = turns[Number(turnPicker.value)];
  const payload = turn?.response?.builder_payload;
  const value = view === "payload" ? payload : turn?.[view];
  byId("trace-id").textContent = turn?.traceId ?? "—";
  byId("http").textContent = turn?.http ?? "—";
  byId("elapsed").textContent = turn?.elapsed ?? "—";
  byId("calls").textContent = turn?.calls ?? "—";
  copyCurl.disabled = payload == null;
  copyCurl.textContent = "Copy curl";
  byId("inspection").textContent = value != null
    ? JSON.stringify(value, null, 2)
    : view === "payload" ? "Chưa có payload Builder." : turn ? "Chưa có phản hồi." : "Gửi tin nhắn để xem request.";
  for (const button of viewButtons) {
    button.setAttribute("aria-pressed", String(button.dataset.view === view));
  }
}

function newChat() {
  conversationId = crypto.randomUUID();
  turns = [];
  view = "request";
  byId("conversation-id").textContent = conversationId;
  byId("revision").textContent = "Chưa có lượt";
  byId("activity").textContent = "Sẵn sàng";
  messages.replaceChildren(intro);
  input.value = "";
  turnPicker.replaceChildren(new Option("Chưa có request", ""));
  turnPicker.disabled = true;
  showInspection();
}

function appendMessage(role, content) {
  const bubble = document.createElement("div");
  const speaker = document.createElement("span");
  bubble.className = "bubble " + role;
  speaker.className = "speaker";
  speaker.textContent = role === "user" ? "Bạn" : role === "error" ? "Lỗi" : "Trợ lý";
  bubble.append(speaker, document.createTextNode(content));
  messages.append(bubble);
  messages.scrollTop = messages.scrollHeight;
}

async function sendTurn(event) {
  event.preventDefault();
  const message = input.value.trim();
  if (busy || !message) return;

  const request = { conversation_id: conversationId, message };
  const turn = { request };
  const index = turns.push(turn) - 1;
  const started = performance.now();
  const label = new Option("Lượt " + (index + 1) + " · Đang xử lý", String(index));
  if (!index) turnPicker.replaceChildren();
  turnPicker.add(label);
  turnPicker.disabled = false;
  turnPicker.value = String(index);
  view = "request";
  busy = true;
  input.value = "";
  intro.remove();
  appendMessage("user", message);
  byId("send").disabled = true;
  byId("new-chat").disabled = true;
  byId("activity").textContent = "Đang xử lý…";
  showInspection();

  try {
    const result = await fetch("/v1/agent-profiles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
    turn.http = result.status;
    turn.traceId = result.headers.get("X-Trace-ID");
    turn.calls = result.headers.get("X-LLM-Attempts");
    const raw = await result.text();
    try {
      turn.response = JSON.parse(raw);
    } catch {
      turn.response = { detail: "Máy chủ trả phản hồi không phải JSON." };
    }
    if (!result.ok) {
      const detail = turn.response?.detail;
      throw new Error(typeof detail === "string" ? detail : "Request bị từ chối. Xem JSON phản hồi.");
    }
    const data = turn.response;
    byId("revision").textContent = "Bản " + data.revision;
    appendMessage("assistant", data.assistant_message?.content ?? data.creation_feedback?.user_message ?? "Đã nhận phản hồi.");
    label.textContent = "Lượt " + (index + 1) + " · " + data.status;
    byId("activity").textContent = "Đã nhận phản hồi";
  } catch (error) {
    appendMessage("error", error.message);
    label.textContent = "Lượt " + (index + 1) + " · " + (turn.http ?? "Lỗi kết nối");
    byId("activity").textContent = "Lượt gửi thất bại";
  } finally {
    turn.elapsed = ((performance.now() - started) / 1000).toFixed(2) + " s";
    if (Number(turnPicker.value) === index) view = "response";
    busy = false;
    byId("send").disabled = false;
    byId("new-chat").disabled = false;
    showInspection();
    input.focus();
  }
}

for (const button of viewButtons) {
  button.addEventListener("click", () => {
    view = button.dataset.view;
    showInspection();
  });
}
turnPicker.addEventListener("change", showInspection);
byId("new-chat").addEventListener("click", () => { newChat(); input.focus(); });
byId("sample").addEventListener("click", () => {
  input.value = "Tạo agent đọc doanh thu từ CRM và xuất dữ liệu ra file Excel, số tiền dùng VND.";
  input.focus();
});
byId("sample-qa").addEventListener("click", () => {
  input.value = "Tạo trợ lý VietinBank hỏi đáp, trả lời bằng tiếng Việt có dấu.";
  input.focus();
});
copyCurl.addEventListener("click", async () => {
  const payload = turns[Number(turnPicker.value)]?.response?.builder_payload;
  if (!payload) return;
  const body = JSON.stringify(payload, null, 2).replace(/'/g, "'\\''");
  const command = [
    "curl -s -X POST 'http://localhost:3080/api/agents' \\",
    '-H "Authorization: Bearer $TOKEN" \\',
    "-H 'Content-Type: application/json' \\",
    `-d '${body}'`,
  ].join("\n");
  try {
    await navigator.clipboard.writeText(command);
    copyCurl.textContent = "Đã copy!";
  } catch {
    copyCurl.textContent = "Không copy được";
  }
});
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    composer.requestSubmit();
  }
});
composer.addEventListener("submit", sendTurn);
newChat();
