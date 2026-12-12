(function () {
  "use strict";

  var rows = document.getElementById("ingredient-rows");
  var template = document.getElementById("ingredient-template");
  var sectionTemplate = document.getElementById("section-template");
  var addButton = document.getElementById("add-ingredient");
  var addSectionButton = document.getElementById("add-section");
  if (!rows || !template) return;

  var categoryInput = document.getElementById("category-input");
  var categoryChips = document.getElementById("category-chips");

  function renderCategoryChips() {
    if (!categoryInput || !categoryChips) return;
    var seen = {};
    var chips = [];
    categoryInput.value.split(/[,;]/).forEach(function (part) {
      var name = part.trim().replace(/\s+/g, " ");
      if (!name) return;
      var key = name.toLowerCase();
      if (seen[key]) return;
      seen[key] = true;
      chips.push(name);
    });
    categoryChips.innerHTML = "";
    chips.forEach(function (name) {
      var chip = document.createElement("span");
      chip.className = "category-chip";
      var label = document.createElement("span");
      label.textContent = name;
      var remove = document.createElement("button");
      remove.type = "button";
      remove.className = "category-chip-remove";
      remove.setAttribute("aria-label", "Remove " + name);
      remove.textContent = "\u00d7";
      remove.addEventListener("click", function () {
        var key = name.toLowerCase();
        categoryInput.value = categoryInput.value
          .split(/[,;]/).map(function (value) { return value.trim(); })
          .filter(function (value) { return value && value.toLowerCase() !== key; })
          .join(", ");
        renderCategoryChips();
        categoryInput.focus();
      });
      chip.appendChild(label);
      chip.appendChild(remove);
      categoryChips.appendChild(chip);
    });
  }

  if (categoryInput) {
    categoryInput.addEventListener("input", renderCategoryChips);
    renderCategoryChips();
  }

  function attachAutocomplete(input) {
    var kind = input.getAttribute("data-kind");
    if (!kind) return;
    var wrap = input.parentElement;
    var list = null;
    var items = [];
    var active = -1;
    var timer = null;
    var seq = 0;

    function close() {
      if (list) {
        list.remove();
        list = null;
      }
      items = [];
      active = -1;
    }

    function choose(item) {
      input.value = item.name;
      if (kind === "ingredients") {
        var row = input.closest(".ing-row");
        var canonical = row.querySelector(".ing-canonical");
        if (canonical) canonical.value = item.id;
        markMatched(row, true);
        var unit = row.querySelector(".ing-unit");
        if (unit && !unit.value.trim() && item.default_unit) {
          unit.value = item.default_unit;
        }
      }
      close();
    }

    function highlight(next) {
      if (!list) return;
      var options = list.querySelectorAll(".ac-option");
      if (!options.length) return;
      if (active >= 0 && options[active]) options[active].classList.remove("active");
      active = (next + options.length) % options.length;
      options[active].classList.add("active");
      options[active].scrollIntoView({ block: "nearest" });
    }

    function render(data) {
      close();
      items = data;
      if (!data.length) {
        list = document.createElement("div");
        list.className = "ac-list";
        list.innerHTML = '<div class="ac-empty">No suggestions</div>';
        wrap.appendChild(list);
        return;
      }
      list = document.createElement("div");
      list.className = "ac-list";
      data.forEach(function (item) {
        var option = document.createElement("div");
        option.className = "ac-option";
        var label = document.createElement("span");
        label.textContent = item.name;
        option.appendChild(label);
        if (item.category || item.dimension) {
          var meta = document.createElement("span");
          meta.className = "ac-meta";
          meta.textContent = item.category || item.dimension.replace(/_/g, " ");
          option.appendChild(meta);
        }
        option.addEventListener("pointerdown", function (event) {
          event.preventDefault();
          choose(item);
        });
        list.appendChild(option);
      });
      wrap.appendChild(list);
      active = -1;
    }

    function search() {
      var query = input.value.trim();
      if (!query) {
        close();
        return;
      }
      var mine = ++seq;
      fetch("/api/" + kind + "?q=" + encodeURIComponent(query))
        .then(function (response) { return response.json(); })
        .then(function (data) {
          if (mine !== seq) return;
          render(data.items || []);
        })
        .catch(function () {
          if (mine === seq) close();
        });
    }

    input.addEventListener("input", function () {
      if (kind === "ingredients") {
        var row = input.closest(".ing-row");
        var canonical = row.querySelector(".ing-canonical");
        if (canonical && canonical.value) canonical.value = "";
        markMatched(row, false);
      }
      clearTimeout(timer);
      timer = setTimeout(search, 140);
    });

    input.addEventListener("focus", function () {
      if (input.value.trim()) search();
    });

    input.addEventListener("keydown", function (event) {
      if (!list) return;
      if (event.key === "ArrowDown") {
        event.preventDefault();
        highlight(active + 1);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        highlight(active - 1);
      } else if (event.key === "Enter" && active >= 0) {
        event.preventDefault();
        if (items[active]) choose(items[active]);
      } else if (event.key === "Escape") {
        close();
      }
    });

    input.addEventListener("blur", function () {
      setTimeout(close, 160);
    });
  }

  var dialog = document.getElementById("catalog-dialog");
  var catalogName = document.getElementById("catalog-name");
  var catalogLanguage = document.getElementById("catalog-language");
  var catalogCategory = document.getElementById("catalog-category");
  var catalogUnit = document.getElementById("catalog-unit");
  var catalogAliases = document.getElementById("catalog-aliases");
  var catalogStatus = document.getElementById("catalog-status");
  var catalogSave = document.getElementById("catalog-save");
  var catalogCancel = document.getElementById("catalog-cancel");
  var dialogRow = null;

  function baseName(value) {
    var match = String(value || "").match(/^([^,()]*)([\s\S]*)$/);
    return match ? match[1].trim() : String(value || "").trim();
  }

  function markMatched(row, matched) {
    var button = row.querySelector(".ing-db");
    if (!button) return;
    button.classList.toggle("matched", matched);
    button.disabled = matched;
    button.textContent = matched ? "\u2713" : "+";
    button.title = matched ? "Matched in ingredient database"
      : "Add to ingredient database";
  }

  function closeCatalog() {
    if (dialog && dialog.open) dialog.close();
    dialogRow = null;
    if (catalogStatus) catalogStatus.textContent = "";
  }

  function openCatalog(row) {
    if (!dialog) return;
    var nameInput = row.querySelector(".ing-name");
    var unitInput = row.querySelector(".ing-unit");
    var name = baseName(nameInput ? nameInput.value : "");
    if (!name) return;
    dialogRow = row;
    catalogName.value = name;
    catalogUnit.value = unitInput ? unitInput.value.trim() : "";
    catalogCategory.value = "";
    catalogAliases.value = "";
    catalogStatus.textContent = "";
    catalogLanguage.value = /[áčďéěíňóřšťúůýž]/i.test(name) ? "cs" : "en";
    dialog.showModal();
    catalogName.focus();
    catalogName.select();
  }

  if (catalogCancel) {
    catalogCancel.addEventListener("click", closeCatalog);
  }
  if (catalogSave) {
    catalogSave.addEventListener("click", function () {
      var name = catalogName.value.trim();
      if (!name) {
        catalogStatus.textContent = "Give the ingredient a name.";
        return;
      }
      catalogSave.disabled = true;
      catalogStatus.textContent = "Saving\u2026";
      fetch("/api/ingredients/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name,
          language: catalogLanguage.value,
          category: catalogCategory.value,
          default_unit: catalogUnit.value,
          aliases: catalogAliases.value
        })
      })
        .then(function (response) { return response.json(); })
        .then(function (data) {
          catalogSave.disabled = false;
          if (!data.ok) {
            catalogStatus.textContent = data.error || "Could not save that ingredient.";
            return;
          }
          if (dialogRow) {
            var canonical = dialogRow.querySelector(".ing-canonical");
            if (canonical) canonical.value = data.item.id;
            var nameInput = dialogRow.querySelector(".ing-name");
            if (nameInput) {
              var current = nameInput.value;
              var parts = current.match(/^([^,()]*)([\s\S]*)$/);
              nameInput.value = data.item.name + (parts ? parts[2] : "");
            }
            markMatched(dialogRow, true);
          }
          closeCatalog();
        })
        .catch(function () {
          catalogSave.disabled = false;
          catalogStatus.textContent = "Could not reach the server.";
        });
    });
  }

  function allRows() {
    return Array.prototype.slice.call(
      rows.querySelectorAll(".ing-row"));
  }

  function isSectionRow(row) {
    return !!row && row.classList.contains("section-row");
  }

  function nextRow(row) {
    var node = row ? row.nextElementSibling : null;
    while (node && !(node.classList && node.classList.contains("ing-row"))) {
      node = node.nextElementSibling;
    }
    return node;
  }

  function previousRow(row) {
    var node = row ? row.previousElementSibling : null;
    while (node && !(node.classList && node.classList.contains("ing-row"))) {
      node = node.previousElementSibling;
    }
    return node;
  }

  function sectionBlock(row) {
    var block = [row];
    if (!isSectionRow(row)) return block;
    var node = nextRow(row);
    while (node && !isSectionRow(node)) {
      block.push(node);
      node = nextRow(node);
    }
    return block;
  }

  function insertBlock(block, before) {
    if (!block.length) return;
    if (before && block.indexOf(before) !== -1) return;
    var fragment = document.createDocumentFragment();
    block.forEach(function (element) { fragment.appendChild(element); });
    if (before) rows.insertBefore(fragment, before);
    else rows.appendChild(fragment);
  }

  function moveUp(row) {
    if (isSectionRow(row)) {
      var previous = previousRow(row);
      if (!previous) return;
      var target = previous;
      while (target && !isSectionRow(target)) target = previousRow(target);
      if (!target) target = allRows()[0];
      if (!target || target === row) return;
      insertBlock(sectionBlock(row), target);
    } else {
      var before = previousRow(row);
      if (before) rows.insertBefore(row, before);
    }
    refreshMoves();
  }

  function moveDown(row) {
    if (isSectionRow(row)) {
      var following = nextRow(row);
      while (following && !isSectionRow(following)) following = nextRow(following);
      if (!following) {
        insertBlock(sectionBlock(row), null);
      } else {
        var tail = sectionBlock(following);
        insertBlock(sectionBlock(row), tail[tail.length - 1].nextElementSibling);
      }
    } else {
      var after = nextRow(row);
      if (!after) return;
      rows.insertBefore(row, nextRow(after));
    }
    refreshMoves();
  }

  function refreshMoves() {
    var list = allRows();
    list.forEach(function (row) {
      var up = row.querySelector(".ing-move.up");
      var down = row.querySelector(".ing-move.down");
      var index = list.indexOf(row);
      if (up) up.disabled = index === 0;
      if (down) down.disabled = index === list.length - 1;
    });
  }

  function attachRow(row) {
    row.setAttribute("draggable", "true");
    row.querySelectorAll(".ac-input").forEach(attachAutocomplete);
    var moves = row.querySelectorAll(".ing-move");
    if (moves[0]) moves[0].addEventListener("click", function () { moveUp(row); });
    if (moves[1]) moves[1].addEventListener("click", function () { moveDown(row); });
    var remove = row.querySelector(".ing-remove");
    if (remove) {
      remove.addEventListener("click", function () {
        row.remove();
        refreshMoves();
      });
    }
    var dbButton = row.querySelector(".ing-db");
    if (dbButton) {
      dbButton.addEventListener("click", function () {
        if (!dbButton.disabled) openCatalog(row);
      });
    }
  }

  rows.querySelectorAll(".ing-row").forEach(attachRow);
  refreshMoves();

  var dragRow = null;
  var dropTarget = null;
  var dropBefore = true;

  function clearDropMarkers() {
    rows.querySelectorAll(".drop-above, .drop-below").forEach(function (row) {
      row.classList.remove("drop-above", "drop-below");
    });
  }

  function dragStart(event) {
    var target = event.target;
    if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA"
        || target.tagName === "BUTTON")) return;
    var row = target && target.closest ? target.closest(".ing-row") : null;
    if (!row || !rows.contains(row)) return;
    dragRow = row;
    row.classList.add("dragging");
    event.dataTransfer.effectAllowed = "move";
    try { event.dataTransfer.setData("text/plain", ""); } catch (err) { /* IE */ }
  }

  function dragOver(event) {
    if (!dragRow) return;
    var row = event.target && event.target.closest
      ? event.target.closest(".ing-row") : null;
    if (!row || row === dragRow || sectionBlock(dragRow).indexOf(row) !== -1) {
      return;
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    var rect = row.getBoundingClientRect();
    var before = event.clientY < rect.top + rect.height / 2;
    clearDropMarkers();
    row.classList.add(before ? "drop-above" : "drop-below");
    dropTarget = row;
    dropBefore = before;
  }

  function drop(event) {
    if (!dragRow || !dropTarget) return;
    event.preventDefault();
    var block = sectionBlock(dragRow);
    var before = dropBefore ? dropTarget : nextRow(dropTarget);
    insertBlock(block, before);
    dragRow.classList.remove("dragging");
    clearDropMarkers();
    refreshMoves();
    dragRow = null;
    dropTarget = null;
  }

  function dragEnd() {
    if (dragRow) dragRow.classList.remove("dragging");
    clearDropMarkers();
    dragRow = null;
    dropTarget = null;
  }

  rows.addEventListener("dragstart", dragStart);
  rows.addEventListener("dragover", dragOver);
  rows.addEventListener("drop", drop);
  rows.addEventListener("dragend", dragEnd);
  rows.addEventListener("dragleave", function (event) {
    if (!rows.contains(event.relatedTarget)) clearDropMarkers();
  });

  if (addButton) {
    addButton.addEventListener("click", function () {
      var row = template.content.firstElementChild.cloneNode(true);
      rows.appendChild(row);
      attachRow(row);
      refreshMoves();
      var name = row.querySelector(".ing-name");
      if (name) name.focus();
    });
  }

  if (addSectionButton && sectionTemplate) {
    addSectionButton.addEventListener("click", function () {
      var row = sectionTemplate.content.firstElementChild.cloneNode(true);
      rows.appendChild(row);
      attachRow(row);
      refreshMoves();
      var name = row.querySelector(".ing-name");
      if (name) name.focus();
    });
  }
})();
