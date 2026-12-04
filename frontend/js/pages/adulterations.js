/* 蜂巢脾蜜检 · 掺假筛查 */
(function () {
  const api = "/api/adulterations";
  const title = "掺假筛查";
  async function refresh() {
    const rows = await WX.get(api);
    WX.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "screen_no", "shift_no", "flag", "status", "note"]);
    const sum = await WX.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    const ledger = await WX.get(api + "/clear-ledger");
    const ledgerBox = document.getElementById("ledger-box");
    if (ledgerBox) {
      ledgerBox.innerHTML = ledger.items && ledger.items.length
        ? "<p class=\"muted\">已清账册共 " + ledger.total + " 条</p><ul>" +
          ledger.items.map(e => `<li><span class="chip ok">已清</span> ${e.shift_no} · ${e.screen_no} · ${e.actor}</li>`).join("") + "</ul>"
        : "<p class=\"muted\">已清账册暂无捺印</p>";
    }
  }
  function bind() {
    WX.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => WX.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await WX.post(api, body);
        WX.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) {
        WX.flash(ex, true);
      }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const shift = document.getElementById("cross-shift").value.trim();
        const out = await WX.get("/api/gate/snapshot?shift_no=" + encodeURIComponent(shift));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        const readyBox = document.getElementById("readiness-box");
        if (readyBox) WX.renderReadiness(readyBox, out.readiness);
        // 掺假详情对清档：筛查结论与已清账册是否一致
        const detail = await WX.get(api + "/detail?shift_no=" + encodeURIComponent(shift));
        const detailBox = document.getElementById("detail-box");
        if (detailBox) {
          detailBox.innerHTML = `<p><span class="chip ${detail.consistent ? "ok" : "warn"}">` +
            (detail.consistent ? "详情与清档一致" : "详情与清档分裂") + `</span> ` +
            `筛查=${detail.screen ? detail.screen.status : "无"} · 账册=${detail.cleared ? "已捺" : "未捺"}</p>` +
            `<p class="muted">${detail.note}</p>`;
        }
      } catch (ex) {
        WX.flash(ex, true);
      }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try {
        await WX.boot(title);
        await refresh();
      } catch (e) {
        WX.flash(e, true);
      }
    }, 50);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
