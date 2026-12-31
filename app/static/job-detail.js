(() => {
  "use strict";

  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-open-details]");
    if (!link) {
      return;
    }
    const target = document.getElementById(link.dataset.openDetails);
    if (target instanceof HTMLDetailsElement) {
      target.open = true;
    }
  });
})();
