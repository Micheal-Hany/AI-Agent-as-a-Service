const { JSDOM } = require("jsdom");
const BASE = `http://127.0.0.1:${process.env.UI_TEST_PORT || 8770}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(fn, what, ms = 8000) { const t = Date.now(); while (Date.now() - t < ms) { try { const v = fn(); if (v) return v; } catch (_) {} await sleep(50); } throw new Error("timeout waiting for: " + what); }

async function openUI(logs) {
  let cookie = "";
  const dom = await JSDOM.fromURL(BASE + "/app/", {
    runScripts: "dangerously", resources: "usable", pretendToBeVisual: true,
    beforeParse(w) {
      w.HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
      w.HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
      w.fetch = async (path, opts = {}) => {
        const headers = { ...(opts.headers || {}) }; if (cookie) headers.cookie = cookie;
        const res = await fetch(new URL(path, BASE), { ...opts, headers });
        const sc = res.headers.getSetCookie ? res.headers.getSetCookie() : [];
        sc.forEach((c) => { const kv = c.split(";")[0]; cookie = kv.endsWith("=") ? "" : kv; if (/max-age=0|expires=thu, 01 jan 1970/i.test(c)) cookie = ""; });
        return res;
      };
      w.addEventListener("error", (e) => logs.push("JS error: " + e.message));
    },
  });
  return dom;
}
const vis = (d, id) => !d.window.document.getElementById(id).hidden;

async function loginAs(d, email, pw) {
  const doc = d.window.document;
  await waitFor(() => vis(d, "login"), "login form visible");
  doc.getElementById("email").value = email; doc.getElementById("password").value = pw;
  doc.getElementById("login-form").dispatchEvent(new d.window.Event("submit", { bubbles: true, cancelable: true }));
}

(async () => {
  const logs = []; let failed = 0;
  const check = (ok, msg) => { console.log((ok ? "PASS " : "FAIL ") + msg); if (!ok) failed++; };

  // ---- servant ----
  let d = await openUI(logs); let doc = d.window.document;
  await loginAs(d, "s1@ui.test", "wrong");
  await waitFor(() => !doc.getElementById("login-error").hidden, "login error shown");
  check(doc.getElementById("login-error").textContent.includes("غلط"), "wrong password shows an Arabic error");
  await loginAs(d, "s1@ui.test", "Servant-Passw0rd-1");
  await waitFor(() => vis(d, "app"), "app visible after login");
  check(doc.getElementById("who").textContent.includes("تالتة بنين"), "header shows the servant's class: " + doc.getElementById("who").textContent);
  check(doc.documentElement.dir === "rtl", "page is RTL");
  check(doc.querySelectorAll("#suggestions button").length === 3 && !doc.getElementById("suggestions").hidden, "suggestions visible on empty chat");

  doc.querySelector("#suggestions button").click();
  await waitFor(() => doc.querySelectorAll(".msg.assistant:not(.pending)").length === 1, "assistant answer rendered");
  const a = doc.querySelector(".msg.assistant");
  check(a.textContent.includes("أحمد سامح"), "assistant text rendered");
  check([...a.querySelectorAll(".chip")].some((c) => c.textContent === "البحث عن طالب"), "tool chip shown with Arabic label");
  check(!a.querySelector("button"), "servant has NO trace/details button");
  check(doc.querySelectorAll(".msg.user").length === 1, "user bubble rendered");
  check(doc.getElementById("suggestions").hidden, "suggestions hidden after first message");
  await waitFor(() => doc.querySelectorAll("#conversations button").length === 1, "conversation listed in sidebar");

  doc.getElementById("new-chat").click();
  await waitFor(() => doc.querySelectorAll(".msg").length === 0, "new chat clears messages");
  doc.querySelector("#conversations button").click();
  await waitFor(() => doc.querySelectorAll(".msg").length === 2, "history reopens with both messages");

  // XSS safety: text must be inserted as text, never as HTML
  doc.getElementById("input").value = "<img src=x onerror=window.__xss=1>";
  doc.getElementById("composer").dispatchEvent(new d.window.Event("submit", { bubbles: true, cancelable: true }));
  await waitFor(() => doc.querySelectorAll(".msg.assistant:not(.pending)").length === 2, "second answer");
  check(!d.window.__xss && doc.querySelectorAll(".msg.user img").length === 0, "HTML in a message is NOT executed (textContent only)");

  doc.getElementById("logout").click();
  await waitFor(() => vis(d, "login") && !vis(d, "app"), "back to login after logout");
  check(true, "logout returns to login");

  // ---- admin ----
  const d2 = await openUI(logs); const doc2 = d2.window.document;
  await loginAs(d2, "admin@ui.test", "Admin-Passw0rd-1");
  await waitFor(() => vis(d2, "app"), "admin app visible");
  check(doc2.getElementById("who").textContent.includes("كل الفصول"), "admin header: all classes");
  doc2.querySelector("#suggestions button").click();
  await waitFor(() => doc2.querySelectorAll(".msg.assistant:not(.pending)").length === 1, "admin answer");
  const btn = [...doc2.querySelectorAll(".msg.assistant button")].find((b) => b.textContent === "التفاصيل");
  check(!!btn, "admin has the details button");
  btn.click();
  await waitFor(() => doc2.getElementById("details-body").textContent.includes("search_students"), "details dialog shows the tool call");
  check(doc2.getElementById("details").hasAttribute("open") && doc2.getElementById("details-body").textContent.includes("allow"), "details dialog lists tool + policy decision");

  check(logs.length === 0, "no JS errors" + (logs.length ? ": " + logs.join(" | ") : ""));
  console.log(failed ? `\n${failed} UI check(s) FAILED` : "\nALL UI CHECKS PASSED");
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error("UI TEST CRASHED:", e.message); process.exit(2); });
