// DOM mô phỏng bằng jsdom, HTTP thật chỉ tới Chat Lab --mock --native trên loopback.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { JSDOM } = require("jsdom");
const { setTimeout: delay } = require("node:timers/promises");

async function main() {
  const port = Number(process.argv[2] || 8766);
  const origin = "http://127.0.0.1:" + port;
  const config = await (await fetch(origin + "/api/lab/catalog")).json();
  assert.equal(config.mock, true, "Chỉ chạy trên server --mock");
  assert.equal(config.native, true, "Cần --native để kiểm tra skill mẫu");
  const dom = new JSDOM(readFileSync("app/chat_lab/index.html","utf8"), {url: origin, runScripts:"outside-only"});
  const w = dom.window;
  const id = key => w.document.getElementById(key);
  const one = selector => w.document.querySelector(selector);
  const count = selector => w.document.querySelectorAll(selector).length;
  const wait = async (condition, label) => {
    for (let i=0; i<250; i++) {
      if (condition()) return;
      await delay(20);
    }
    assert.fail(label + " / " + id("toast").textContent);
  };
  let clipboard, calls = 0;
  const keys = [];
  let dropReply = false;
  w.navigator.clipboard = {writeText: async text => {clipboard = text;}};
  w.scrollTo = () => {};
  w.confirm = () => true;
  w.HTMLDialogElement.prototype.showModal = function() { this.open = true; };
  w.HTMLDialogElement.prototype.close = function() { this.open = false; };
  w.fetch = (path, options) => {
    if (path === "/v1/agent-profiles") {
      calls++;
      keys.push(options.headers["Idempotency-Key"]);
      if (dropReply) {
        dropReply = false;
        return fetch(origin + path, options).then(async res => {
          assert.equal(res.status, 200);
          await res.text();
          throw new Error("Mất phản hồi mô phỏng");
        });
      }
    }
    return fetch(origin + path, options);
  };
  w.eval(readFileSync("app/chat_lab/lab.js","utf8"));
  await wait(() => count("#resources article") === 42, "catalog");
  assert.equal(id("mode").textContent, "LLM giả lập");
  assert.ok(id("send").disabled);
  one('[data-page="catalog"]').click();
  one('[data-type="skills"]').click();
  assert.equal(count("#resources article"),28);
  id("search").value = "email-usage";
  id("search").dispatchEvent(new w.Event("input"));
  assert.equal(count("#resources article"),1);
  one('[data-page="design"]').click();
  const send = async (text) => {
    if (text) {
      id("message").value = text;
      id("message").dispatchEvent(new w.Event("input"));
    }
    const before = calls;
    id("message").dispatchEvent(new w.KeyboardEvent("keydown",{key:"Enter",shiftKey:true}));
    assert.equal(calls,before);
    id("message").dispatchEvent(new w.KeyboardEvent("keydown",{key:"Enter"}));
    id("send").click();
    assert.equal(calls,before+1);
    await wait(() => !id("new-chat").disabled, "gửi");
    assert.equal(count(".bubble.error"),0);
    assert.match(id("metrics").textContent,/^200 .*0 LLM$/);
  };
  const clickAgent = async () => {
    id("create").click();
    await wait(() => id("agent").open && !id("run").disabled,"tạo");
  };
  const closeAndDelete = async () => {
    id("settings").open = true;
    id("delete").click();
    await wait(() => !id("agent").open && !id("create").disabled,"xóa");
  };
  id("sample").click();
  await send();
  assert.ok(id("build-area").hidden);
  one(".suggest").click();
  await send();
  assert.ok(!id("build-area").hidden);
  assert.equal(id("turn-picker").length,2);
  for (const view of ["request","response","payload"]) {
    one('[data-view="' + view + '"]').click();
    id("copy-json").click();
    assert.deepEqual(JSON.parse(clipboard), JSON.parse(id("inspection").textContent));
  }
  assert.deepEqual(JSON.parse(clipboard).tools,["read_crm_revenue","export_excel"]);
  id("copy-curl").click();
  assert.ok(clipboard.includes(origin+"/api/agents"));
  assert.ok(!clipboard.includes("Bearer"));
  id("turn-picker").value = "0";
  id("turn-picker").dispatchEvent(new w.Event("change"));
  assert.ok(id("copy-curl").disabled && id("build-area").hidden);
  id("turn-picker").value = "1";
  id("turn-picker").dispatchEvent(new w.Event("change"));
  await clickAgent();
  assert.equal(id("agent-count").textContent,"1");
  id("run").click();
  await wait(() => one("#result a") && !id("run").disabled,"xlsx");
  assert.ok(one("#result a").href.includes("base64,UEs"));
  id("fault").value="read_crm_revenue";
  id("run").click();
  await wait(() => one("#result .error") && !id("run").disabled,"lỗi giả lập");
  assert.equal(count("#result a"),0);
  id("settings").open = true;
  id("name").value = "CRM <em>demo</em>";
  id("save").click();
  await wait(() => id("version").textContent.endsWith("2") && !id("save").disabled,"sửa");
  id("close").click();
  one('[data-page="library"]').click();
  await wait(() => count("#agents button") === 1, "thư viện");
  assert.equal(count("#agents em"),0);
  one("#agents button").click();
  assert.equal(id("dialog-title").textContent,"CRM <em>demo</em>");
  await closeAndDelete();
  assert.equal(id("agent-count").textContent,"0");
  id("to-chat").click();
  for (const sample of ["qa","mail","zalo"]) {
    id("new-chat").click();
    one('[data-sample="' + sample +'"]').click();
    await send();
    if (sample === "zalo") {
      assert.ok(id("build-area").hidden);
      assert.match(id("profile").textContent,/Chưa hỗ trợ/);
    } else {
      await clickAgent();
      if (sample === "mail") assert.match(id("bindings").textContent,/email-usage/);
      else assert.equal(id("fault").length,1);
      await closeAndDelete();
    }
  }
  console.log("PASS studio DOM / mock HTTP: 4 mẫu, 5 lượt, thư viện, chỉnh sửa, XLSX, lỗi tool, clipboard, lọc skill.");
  assert.equal(new Set(keys).size, 5);
  id("new-chat").click();
  id("message").value = "\u200b\ufeff";
  id("message").dispatchEvent(new w.Event("input"));
  assert.ok(id("send").disabled);
  id("sample-qa").click();
  dropReply = true;
  id("send").click();
  await wait(() => !id("new-chat").disabled && count(".bubble.error") === 1, "mất phản hồi");
  id("send").click();
  await wait(() => !id("new-chat").disabled && id("revision").textContent === "Bản 1", "gửi lại");
  assert.equal(keys.length, 7);
  assert.ok(keys[5] && keys[5] === keys[6]);
  console.log("PASS mất phản hồi và gửi lại đúng lượt, chặn ký tự vô hình.");
  dom.window.close();
}
main().catch(error => { console.error(error); process.exitCode=1; });
