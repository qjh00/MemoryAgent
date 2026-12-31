(function () {
  "use strict";

  var form = document.querySelector("form[data-biography-select]");
  if (!form) {
    return;
  }

  var boxes = Array.prototype.slice.call(
    form.querySelectorAll('input[type="checkbox"][name="archive_ids"]')
  );
  var status = form.querySelector("[data-biography-count]");
  var error = form.querySelector("[data-biography-error]");
  var MIN_ARCHIVES = 2;
  var MAX_ARCHIVES = 50;

  function selectedCount() {
    return boxes.filter(function (box) {
      return box.checked;
    }).length;
  }

  function render() {
    var count = selectedCount();
    var valid = count >= MIN_ARCHIVES && count <= MAX_ARCHIVES;
    if (status) {
      status.textContent =
        "已选 " + count + " 条；生成传记需要 " + MIN_ARCHIVES + "～" + MAX_ARCHIVES + " 条档案。";
      status.classList.toggle("is-valid", valid);
      status.classList.toggle("is-invalid", count > 0 && !valid);
    }
    if (error) {
      error.hidden = valid;
    }
    return valid;
  }

  boxes.forEach(function (box) {
    box.addEventListener("change", render);
  });

  form.addEventListener("submit", function (event) {
    if (!render()) {
      event.preventDefault();
      if (error) {
        error.hidden = false;
        error.focus && error.focus();
      }
    }
  });

  render();
})();
