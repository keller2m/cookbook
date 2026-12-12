(function () {
  "use strict";

  var input = document.getElementById("search-input");
  var box = document.getElementById("search-results");
  if (!input || !box) return;

  var timer = null;
  var seq = 0;
  var active = -1;

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function mark(text, query) {
    var safe = escapeHtml(text);
    if (!query) return safe;
    var needle = escapeHtml(query);
    var index = safe.toLowerCase().indexOf(needle.toLowerCase());
    if (index === -1) return safe;
    return (safe.slice(0, index) +
            "<mark>" + safe.slice(index, index + needle.length) + "</mark>" +
            safe.slice(index + needle.length));
  }

  function hide() {
    box.hidden = true;
    box.innerHTML = "";
    active = -1;
  }

  function items() {
    return Array.prototype.slice.call(box.querySelectorAll("a.sr-item"));
  }

  function highlight(next) {
    var rows = items();
    if (!rows.length) return;
    if (active >= 0 && rows[active]) rows[active].classList.remove("active");
    active = (next + rows.length) % rows.length;
    rows[active].classList.add("active");
    rows[active].scrollIntoView({ block: "nearest" });
  }

  function render(query, results) {
    if (!results.length) {
      box.innerHTML = '<div class="sr-empty">No matches for &ldquo;' +
        escapeHtml(query) + "&rdquo;</div>";
      box.hidden = false;
      active = -1;
      return;
    }
    var html = results.map(function (r) {
      var categories = Array.isArray(r.categories)
        ? r.categories.join(", ") : (r.category || "");
      var meta = [categories, r.servings ? "serves " + r.servings : ""]
        .filter(Boolean).join(" \u00b7 ");
      return '<a class="sr-item" href="/recipe/' + r.id + '">' +
        '<span class="sr-title">' + mark(r.title, query) + "</span>" +
        (meta ? '<span class="sr-meta">' + escapeHtml(meta) + "</span>" : "") +
        (r.snippet ? '<span class="sr-snippet">' + mark(r.snippet, query) + "</span>" : "") +
        "</a>";
    }).join("");
    html += '<a class="sr-all" href="?q=' + encodeURIComponent(query) +
      '">See all results for &ldquo;' + escapeHtml(query) + "&rdquo;</a>";
    box.innerHTML = html;
    box.hidden = false;
    active = -1;
  }

  function search() {
    var query = input.value.trim();
    if (query.length < 2) {
      hide();
      return;
    }
    var mine = ++seq;
    fetch("/api/search?q=" + encodeURIComponent(query))
      .then(function (res) { return res.json(); })
      .then(function (data) {
        if (mine !== seq) return;
        render(query, data.results || []);
      })
      .catch(function () {
        if (mine === seq) hide();
      });
  }

  input.addEventListener("input", function () {
    clearTimeout(timer);
    timer = setTimeout(search, 160);
  });

  input.addEventListener("focus", function () {
    if (input.value.trim().length >= 2 && box.innerHTML) box.hidden = false;
  });

  input.addEventListener("keydown", function (event) {
    if (box.hidden) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      highlight(active + 1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      highlight(active - 1);
    } else if (event.key === "Enter" && active >= 0) {
      var rows = items();
      if (rows[active]) {
        event.preventDefault();
        rows[active].click();
      }
    } else if (event.key === "Escape") {
      hide();
    }
  });

  document.addEventListener("click", function (event) {
    if (!box.contains(event.target) && event.target !== input) hide();
  });
})();
