(function () {
  "use strict";

  var activePanels = new Set();

  function setText(panel, selector, value) {
    var node = panel.querySelector(selector);
    if (!node) {
      return;
    }
    node.textContent = value || "";
    node.hidden = !value;
  }

  function isSafeInternalUrl(url) {
    return typeof url === "string" &&
      url.charAt(0) === "/" &&
      url.charAt(1) !== "/" &&
      url.indexOf("\n") === -1 &&
      url.indexOf("\r") === -1;
  }

  function renderResultLinks(panel, urls) {
    var container = panel.querySelector("[data-job-result-links]");
    if (!container || !Array.isArray(urls)) {
      return;
    }
    container.replaceChildren();
    urls.forEach(function (url) {
      if (!isSafeInternalUrl(url)) {
        return;
      }
      var link = document.createElement("a");
      link.className = "button-link secondary";
      link.href = url;
      link.textContent = url.indexOf("/reviews/") === 0
        ? "查看事实/档案确认"
        : "查看任务详情";
      container.appendChild(link);
    });
  }

  function stopPolling(panel) {
    if (panel._jobPollTimer) {
      window.clearInterval(panel._jobPollTimer);
      panel._jobPollTimer = null;
    }
    activePanels.delete(panel);
  }

  function applyPayload(panel, payload) {
    panel.dataset.terminal = payload.terminal === true ? "true" : "false";
    setText(panel, "[data-job-status-label]", payload.status_label);
    setText(panel, "[data-job-status-code]", payload.status);
    setText(panel, "[data-job-guidance]", payload.guidance);
    setText(panel, "[data-job-worker-hint]", payload.worker_hint);
    renderResultLinks(panel, payload.result_urls);

    if (payload.terminal === true) {
      stopPolling(panel);
    }
  }

  function pollOnce(panel) {
    if (document.hidden || panel.dataset.terminal === "true") {
      return Promise.resolve();
    }

    return window.fetch(panel.dataset.statusUrl, {
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        "Accept": "application/json"
      }
    }).then(function (response) {
      if (!response.ok) {
        return null;
      }
      return response.json();
    }).then(function (payload) {
      if (payload) {
        applyPayload(panel, payload);
      }
    }).catch(function () {
      // 单次网络抖动不清空页面，也不展示原始异常；下一节拍继续尝试。
    });
  }

  function startPolling(panel) {
    if (!panel || panel.dataset.jobPoll !== "true") {
      return;
    }
    if (panel.dataset.terminal === "true") {
      return;
    }

    var intervalMs = Number.parseInt(panel.dataset.pollInterval, 10) || 4000;
    activePanels.add(panel);
    pollOnce(panel);
    panel._jobPollTimer = window.setInterval(function () {
      pollOnce(panel);
    }, intervalMs);
  }

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      return;
    }
    activePanels.forEach(function (panel) {
      pollOnce(panel);
    });
  });

  document.querySelectorAll('[data-job-poll="true"]').forEach(startPolling);
})();
