(function () {
  "use strict";

  function formatQty(value) {
    if (Math.abs(value - Math.round(value)) < 0.01) {
      return String(Math.round(value));
    }
    var whole = Math.floor(value);
    var frac = value - whole;
    var fractions = [
      [0.125, "\u215b"], [0.25, "\u00bc"], [1 / 3, "\u2153"],
      [0.375, "\u215c"], [0.5, "\u00bd"], [0.625, "\u215d"],
      [2 / 3, "\u2154"], [0.75, "\u00be"], [0.875, "\u215e"]
    ];
    for (var i = 0; i < fractions.length; i++) {
      if (Math.abs(frac - fractions[i][0]) < 0.02) {
        return (whole ? String(whole) : "") + fractions[i][1];
      }
    }
    return String(Math.round(value * 100) / 100);
  }

  function numericQty(value) {
    return String(Math.round(value * 100) / 100);
  }

  var box = document.querySelector(".portions");
  if (box) {
    var base = parseFloat(box.getAttribute("data-base"));
    var input = document.getElementById("portions-input");
    var pill = document.getElementById("servings-pill");
    var reset = document.getElementById("portions-reset");
    var shop = document.getElementById("shopping-servings");
    var printLink = document.getElementById("print-link");
    var chips = Array.prototype.slice.call(
      document.querySelectorAll("a.lang-chip"));
    var baseLabel = pill ? pill.getAttribute("data-label") : "";

    var setUrlServings = function (link, value, isBase) {
      if (!link) return;
      var url = new URL(link.getAttribute("href"), window.location.href);
      if (isBase) {
        url.searchParams.delete("servings");
      } else {
        url.searchParams.set("servings", value);
      }
      link.setAttribute("href", url.toString());
    };

    var formatQtyCs = function (value) {
      return formatQty(value).replace(".", ",");
    };

    var qtyCategory = function (value) {
      if (Math.abs(value - Math.round(value)) > 1e-9) return "gs";
      var number = Math.round(value);
      if (number === 1) return "sg";
      var last = number % 10;
      var teen = number % 100;
      if (last >= 2 && last <= 4 && !(teen >= 12 && teen <= 14)) return "pl";
      return "gp";
    };

    var czechUnit = function (value, el) {
      var key = qtyCategory(value);
      return el.getAttribute("data-u-" + key) ||
        el.getAttribute("data-u-sg") || "";
    };

    var czechName = function (value, el, afterUnit) {
      var pluralOnly = el.getAttribute("data-plural-only") === "1";
      var unitKey = (el.getAttribute("data-unit-key") || "").toLowerCase();
      var key;
      if (afterUnit) {
        if (pluralOnly) {
          key = "gp";
        } else if (unitKey === "ks" || unitKey === "piece" ||
                   unitKey === "kousek") {
          key = value < 2 ? "gs" : (el.getAttribute("data-ks") || "gs");
        } else {
          key = "gs";
        }
      } else {
        key = qtyCategory(value);
      }
      return el.getAttribute("data-n-" + key) ||
        el.getAttribute("data-n-sg") || "";
    };

    var apply = function (force) {
      var raw = input.value.trim();
      var value = parseFloat(raw);
      if (!raw || !isFinite(value) || value <= 0) {
        if (!force) return;
        value = base;
        input.value = numericQty(value);
      }
      value = Math.max(0.5, Math.min(99, value));
      var atBase = Math.abs(value - base) < 0.0001;
      var factor = value / base;

      Array.prototype.forEach.call(
        document.querySelectorAll(".ing-amount"), function (el) {
          var text = el.getAttribute("data-qty");
          if (text === null) return;
          var qty = parseFloat(text);
          if (!isFinite(qty)) return;
          qty = qty * factor;
          if (el.getAttribute("data-cs") === "1") {
            var unitText = czechUnit(qty, el);
            var nameText = czechName(qty, el, !!unitText);
            var prep = el.getAttribute("data-prep") || "";
            var itemEl = el.parentElement.querySelector(".ing-item");
            el.textContent = formatQtyCs(qty) +
              (unitText ? " " + unitText : "");
            if (itemEl) itemEl.textContent = nameText + prep;
          } else {
            var unit = el.getAttribute("data-unit") || "";
            el.textContent = formatQty(qty) + (unit ? " " + unit : "");
          }
        });

      if (shop) shop.value = numericQty(value);
      if (pill) {
        pill.textContent = atBase ? baseLabel : "Serves " + formatQty(value);
      }
      if (reset) reset.hidden = atBase;
      setUrlServings(printLink, numericQty(value), atBase);
      chips.forEach(function (chip) {
        setUrlServings(chip, numericQty(value), atBase);
      });
    };

    input.addEventListener("input", function () { apply(false); });
    input.addEventListener("change", function () { apply(true); });
    Array.prototype.forEach.call(box.querySelectorAll(".step"), function (btn) {
      btn.addEventListener("click", function () {
        var value = parseFloat(input.value) || base;
        value = Math.max(0.5, Math.min(99, value + parseFloat(btn.getAttribute("data-step"))));
        input.value = numericQty(value);
        apply(true);
      });
    });
    if (reset) {
      reset.addEventListener("click", function () {
        input.value = numericQty(base);
        apply(true);
        input.focus();
      });
    }
    apply(true);
  }

  Array.prototype.forEach.call(
    document.querySelectorAll(".translate-form"), function (form) {
      form.addEventListener("submit", function () {
        var button = form.querySelector("button[type=submit]");
        if (button) {
          button.disabled = true;
          button.textContent = "Translating\u2026";
        }
      });
    });

  var convBox = document.getElementById("convert-box");
  if (convBox) {
    var convQty = document.getElementById("conv-qty");
    var convFrom = document.getElementById("conv-from");
    var convTo = document.getElementById("conv-to");
    var convIngredient = document.getElementById("conv-ingredient");
    var convResult = document.getElementById("conv-result");
    var convTimer = null;
    var convSeq = 0;
    var metricTargets = {
      g: "kg", kg: "g", mg: "g", oz: "g", lb: "g",
      ml: "l", l: "ml", dl: "ml", cl: "ml",
      cup: "ml", hrnek: "ml", "\u0161\u00e1lek": "ml",
      tbsp: "ml", "l\u017e\u00edce": "ml",
      tsp: "ml", "l\u017ei\u010dka": "ml",
      "fl oz": "ml", pint: "ml", quart: "ml", gallon: "ml"
    };

    var convShow = function (data, amount, from, to) {
      convResult.classList.remove("error");
      var text = amount + " " + from + " = " + data.formatted + " " + to;
      if (convIngredient.value) text += "  (" + convIngredient.value + ")";
      convResult.textContent = text;
    };

    var convFail = function (message) {
      convResult.classList.add("error");
      convResult.textContent = message;
    };

    var convRun = function () {
      var amount = convQty.value.trim();
      var from = convFrom.value;
      var to = convTo.value;
      if (!amount || !from || !to) {
        convResult.textContent = "Pick an amount and units.";
        return;
      }
      var mine = ++convSeq;
      var query = "/api/convert?qty=" + encodeURIComponent(amount) +
        "&from=" + encodeURIComponent(from) +
        "&to=" + encodeURIComponent(to) +
        "&ingredient=" + encodeURIComponent(convIngredient.value);
      fetch(query)
        .then(function (response) { return response.json(); })
        .then(function (data) {
          if (mine !== convSeq) return;
          if (!data.ok) {
            convFail(data.error || "Could not convert those units");
          } else {
            convShow(data, amount, from, to);
          }
        })
        .catch(function () {
          if (mine === convSeq) convFail("Could not reach the converter");
        });
    };

    var debouncedConv = function () {
      clearTimeout(convTimer);
      convTimer = setTimeout(convRun, 160);
    };

    [convQty, convFrom, convTo, convIngredient].forEach(function (field) {
      field.addEventListener("input", debouncedConv);
      field.addEventListener("change", convRun);
    });

    convBox.addEventListener("toggle", function () {
      if (convBox.open) convRun();
    });

    Array.prototype.forEach.call(
      document.querySelectorAll(".ing-convert"), function (button) {
        button.addEventListener("click", function () {
          var row = button.closest("li");
          var amount = row.querySelector(".ing-amount");
          var name = row.querySelector(".ing-item").textContent.trim();
          var key = amount.getAttribute("data-unit-key") || "";
          var qty = parseFloat(amount.getAttribute("data-qty"));
          var factor = 1;
          var portionsBox = document.querySelector(".portions");
          var portionsInput = document.getElementById("portions-input");
          if (portionsBox && portionsInput) {
            var base = parseFloat(portionsBox.getAttribute("data-base"));
            var value = parseFloat(portionsInput.value);
            if (isFinite(base) && isFinite(value) && base > 0) {
              factor = value / base;
            }
          }
          convQty.value = isFinite(qty) ? numericQty(qty * factor) : "1";
          convFrom.value = key;
          convTo.value = metricTargets[key] || "ml";
          var baseName = amount.getAttribute("data-base-name") ||
            name.split(",")[0].replace(/\([^)]*\)/g, "").trim();
          var found = "";
          Array.prototype.forEach.call(
            convIngredient.options, function (option) {
              if (option.value && option.value.toLowerCase() ===
                  baseName.toLowerCase()) {
                found = option.value;
              }
            });
          convIngredient.value = found;
          convBox.open = true;
          convRun();
          convQty.focus();
        });
      });
  }
})();
