(function () {
  document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!form || !form.querySelector) {
      return;
    }
    var button = form.querySelector('[data-confirm]');
    if (!button) {
      return;
    }
    var message = button.getAttribute('data-confirm') || '确定删除？';
    if (!window.confirm(message)) {
      event.preventDefault();
    }
  });
})();
