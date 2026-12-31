(function () {
  function update(form, select) {
    var show = select.value === "BOOK_EXCERPT";
    form.querySelectorAll("[data-book-source]").forEach(function (block) {
      block.hidden = !show;
      block.querySelectorAll("input").forEach(function (input) {
        input.disabled = !show;
      });
    });
  }

  document.querySelectorAll("[data-knowledge-type]").forEach(function (select) {
    var form = select.closest("form");
    if (!form) {
      return;
    }
    update(form, select);
    select.addEventListener("change", function () {
      update(form, select);
    });
  });
})();
