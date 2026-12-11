/* Fakelos — small progressive enhancements. Every page works without it. */
(function () {
  "use strict";

  // Mobile navigation
  var toggle = document.querySelector("[data-nav-toggle]");
  if (toggle) {
    toggle.addEventListener("click", function () { document.body.classList.toggle("nav-open"); });
    document.addEventListener("click", function (event) {
      if (document.body.classList.contains("nav-open") &&
          !event.target.closest(".sidebar") && !event.target.closest("[data-nav-toggle]")) {
        document.body.classList.remove("nav-open");
      }
    });
  }

  // Ask before destructive actions
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.getAttribute("data-confirm"))) { event.preventDefault(); }
    });
  });

  // Upload as soon as a file is chosen; refuse oversized files before sending
  document.querySelectorAll("input[type=file][data-autosubmit]").forEach(function (input) {
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      if (!file) { return; }
      var limit = parseInt(input.getAttribute("data-max-bytes") || "0", 10);
      if (limit && file.size > limit) {
        window.alert("Το αρχείο ξεπερνά τα 10 MB. Επιλέξτε μικρότερο αρχείο.");
        input.value = "";
        return;
      }
      var button = input.closest(".file-pick");
      if (button) { button.classList.add("is-busy"); }
      input.form.submit();
    });
  });

  // Long operations (the automatic check) show a waiting screen
  var overlay = document.querySelector(".busy-overlay");
  document.querySelectorAll("form[data-busy]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented || !overlay) { return; }
      overlay.querySelector("[data-busy-text]").textContent = form.getAttribute("data-busy");
      overlay.classList.add("show");
    });
  });
  window.addEventListener("pageshow", function () { if (overlay) { overlay.classList.remove("show"); } });

  // Prevent double submission
  document.querySelectorAll("form").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented) { return; }
      form.querySelectorAll("button[type=submit]").forEach(function (button) {
        window.setTimeout(function () { button.disabled = true; }, 0);
      });
    });
  });

  // Live mean of the evaluation scores
  var scoreForm = document.querySelector("[data-score-form]");
  if (scoreForm) {
    var output = scoreForm.querySelector("[data-score-mean]");
    var inputs = scoreForm.querySelectorAll("input[data-score]");
    var update = function () {
      var sum = 0, count = 0;
      inputs.forEach(function (input) {
        var value = parseFloat(String(input.value).replace(",", "."));
        if (!isNaN(value)) { sum += value; count += 1; }
      });
      output.textContent = count === inputs.length ? (sum / count).toFixed(2).replace(".", ",") : "—";
    };
    inputs.forEach(function (input) { input.addEventListener("input", update); });
    update();
  }

  // Filters that apply on change
  document.querySelectorAll("[data-submit-on-change]").forEach(function (element) {
    element.addEventListener("change", function () { element.form.submit(); });
  });

  // Character counters
  document.querySelectorAll("textarea[maxlength][data-counter]").forEach(function (area) {
    var target = document.getElementById(area.getAttribute("data-counter"));
    var show = function () { target.textContent = area.value.length + " / " + area.maxLength; };
    area.addEventListener("input", show); show();
  });
})();

document.querySelectorAll("[data-print]").forEach(function (button) {
  button.addEventListener("click", function () { window.print(); });
});
