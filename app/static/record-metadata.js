(function () {
  var kindSelect = document.querySelector('[data-record-kind]');
  var wrapper = document.querySelector('[data-memory-category]');
  if (!kindSelect || !wrapper) {
    return;
  }
  var categorySelect = wrapper.querySelector('select');
  function sync() {
    var isMemory = kindSelect.value === 'MEMORY';
    wrapper.hidden = !isMemory;
    if (categorySelect) {
      categorySelect.disabled = !isMemory;
    }
  }
  kindSelect.addEventListener('change', sync);
  sync();
})();
