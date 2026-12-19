/* "Try it" box on the DataPulse project page.
 *
 * Runs the repository's own dry run (src/datapulse/preview.py) in the browser
 * through Pyodide, so the page and the CLI share one implementation. Nothing
 * is uploaded: the CSV is read with FileReader and processed in this tab.
 */
(function () {
  "use strict";

  var PYODIDE_URL = "https://cdn.jsdelivr.net/pyodide/v0.29.5/full/";
  var MODULES = ["validate.py", "reference.py", "preview.py"];
  var MAX_ROWS = 20000;
  var MAX_BYTES = 5 * 1024 * 1024;
  var SHOW_REJECTIONS = 8;

  var runtime = null;
  var busy = false;

  function $(id) {
    return document.getElementById(id);
  }

  function esc(value) {
    return String(value).replace(/[&<>"']/g, function (character) {
      return {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      }[character];
    });
  }

  function count(value) {
    return Number(value).toLocaleString("en-US");
  }

  function money(value) {
    return Number(value).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  }

  function setStatus(text) {
    $("status").textContent = text;
  }

  function setBusy(state) {
    busy = state;
    $("pick").disabled = state;
    $("sample").disabled = state;
  }

  function boot() {
    if (runtime) {
      return Promise.resolve(runtime);
    }
    setStatus("Loading Python in your browser (about 10 MB). This happens once.");
    var start = Promise.resolve();
    if (!window.loadPyodide) {
      start = new Promise(function (resolve, reject) {
        var script = document.createElement("script");
        script.src = PYODIDE_URL + "pyodide.js";
        script.onload = resolve;
        script.onerror = function () {
          reject(new Error("The Python runtime could not be downloaded."));
        };
        document.head.appendChild(script);
      });
    }
    return start
      .then(function () {
        return loadPyodide({ indexURL: PYODIDE_URL });
      })
      .then(function (py) {
        py.FS.mkdirTree("/demo/datapulse");
        // Written here rather than fetched: GitHub Pages skips files whose name
        // starts with an underscore.
        py.FS.writeFile("/demo/datapulse/__init__.py", "");
        return MODULES.reduce(function (chain, name) {
          return chain.then(function () {
            return fetch("demo/datapulse/" + name).then(function (response) {
              if (!response.ok) {
                throw new Error("Could not load demo/datapulse/" + name);
              }
              return response.text().then(function (source) {
                py.FS.writeFile("/demo/datapulse/" + name, source);
              });
            });
          });
        }, Promise.resolve()).then(function () {
          py.runPython(
            "import sys\nsys.path.insert(0, '/demo')\nimport datapulse.preview"
          );
          runtime = py;
          return py;
        });
      });
  }

  function runner() {
    return [
      "import json",
      "from datapulse.preview import preview_csv",
      "json.dumps(preview_csv(csv_text, max_rows=" + MAX_ROWS + ").as_dict(), default=str)"
    ].join("\n");
  }

  function reveal() {
    var out = $("out");
    if (out && out.scrollIntoView) {
      out.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function fail(message) {
    $("out").hidden = false;
    $("out").innerHTML =
      '<div class="bad"><strong>That did not work.</strong> ' + esc(message) + "</div>";
    setStatus("Nothing was uploaded.");
    reveal();
  }

  function check(name, text) {
    if (busy) {
      return;
    }
    setBusy(true);
    $("out").hidden = false;
    $("out").innerHTML = '<p class="status">Checking ' + esc(name) + " ...</p>";
    boot()
      .then(function (py) {
        py.globals.set("csv_text", text);
        var raw = py.runPython(runner());
        render(name, JSON.parse(raw));
        setStatus("Done. Nothing was uploaded.");
        reveal();
      })
      .catch(function (error) {
        fail(error && error.message ? error.message : String(error));
      })
      .then(function () {
        setBusy(false);
      });
  }

  function metric(label, value) {
    return (
      '<div class="metric"><div class="k">' +
      esc(label) +
      '</div><div class="v">' +
      value +
      "</div></div>"
    );
  }

  function render(name, result) {
    var out = $("out");
    if (!result.importable) {
      out.innerHTML =
        '<div class="bad"><strong>This file would be refused.</strong><br>' +
        "<code>" +
        esc(result.fatal) +
        "</code><br><span class=\"hint\">The importer checks the header and the " +
        "field count before it touches the database, so a broken file is refused " +
        "as a whole instead of half-loaded.</span></div>";
      return;
    }

    var quarantined = result.rejected + result.conflict;
    var parts = [
      '<div class="good"><strong>' + esc(name) + "</strong> - " +
        count(result.source_rows) + " rows read: " + count(result.accepted) +
        " accepted, " + count(result.duplicate) + " duplicates skipped, " +
        count(quarantined) + " quarantined.</div>",
      '<div class="grid">',
      metric("Accepted rows", count(result.accepted)),
      metric("Duplicates skipped", count(result.duplicate)),
      metric("Quarantined rows", count(quarantined)),
      metric("Net revenue", money(result.net_revenue) + " EUR"),
      "</div>"
    ];

    if (result.source_rows >= MAX_ROWS) {
      parts.push(
        '<p class="hint">Checked the first ' + count(MAX_ROWS) + " rows.</p>"
      );
    }

    if (result.rejection_counts.length) {
      parts.push("<h3>Why rows were quarantined</h3><div class='tablewrap'><table>");
      parts.push(
        '<thead><tr><th>Reason</th><th class="num">Rows</th></tr></thead><tbody>'
      );
      result.rejection_counts.forEach(function (row) {
        parts.push(
          "<tr><td><code>" + esc(row.code) + "</code></td><td class=\"num\">" +
            count(row.occurrences) + "</td></tr>"
        );
      });
      parts.push("</tbody></table></div>");
    }

    if (result.conflict) {
      parts.push(
        '<p class="hint">' + count(result.conflict) + " of the quarantined rows are " +
          "conflicting duplicates: the same transaction line arriving with different " +
          "values. DataPulse keeps the first one and never overwrites it silently.</p>"
      );
    }

    if (result.rejections.length) {
      parts.push("<h3>First rejected rows</h3><div class='tablewrap'><table>");
      parts.push(
        '<thead><tr><th class="num">Line</th><th>Reason</th><th>Field</th></tr></thead><tbody>'
      );
      result.rejections.slice(0, SHOW_REJECTIONS).forEach(function (row) {
        parts.push(
          '<tr><td class="num">' + count(row.row_number) + "</td><td><code>" +
            esc(row.code) + "</code></td><td>" + esc(row.field || "") + "</td></tr>"
        );
      });
      parts.push("</tbody></table></div>");
      if (quarantined > result.rejections.length) {
        parts.push(
          '<p class="hint">' + count(quarantined - result.rejections.length) +
            " more rows were quarantined; the CLI prints the full list.</p>"
        );
      }
    }

    if (result.daily.length) {
      parts.push("<h3>Daily totals (UTC)</h3><div class='tablewrap'><table>");
      parts.push(
        '<thead><tr><th>Date</th><th class="num">Net revenue</th>' +
          '<th class="num">Rows</th></tr></thead><tbody>'
      );
      result.daily.forEach(function (row) {
        parts.push(
          '<tr><td class="date">' + esc(row.sales_date) + '</td><td class="num">' +
            money(row.net_revenue) + '</td><td class="num">' +
            count(row.line_count) + "</td></tr>"
        );
      });
      parts.push("</tbody></table></div>");
    }

    out.innerHTML = parts.join("");
  }

  function readFile(file) {
    if (!file) {
      return;
    }
    if (file.size > MAX_BYTES) {
      fail("That file is larger than 5 MB. The CLI has no such limit.");
      return;
    }
    setStatus("Reading " + file.name + " ...");
    file
      .text()
      .then(function (text) {
        check(file.name, text);
      })
      .catch(function (error) {
        fail(error.message || String(error));
      });
  }

  function wire() {
    var drop = $("drop");
    var input = $("file");

    $("pick").addEventListener("click", function () {
      input.click();
    });
    input.addEventListener("change", function () {
      readFile(input.files[0]);
    });
    $("sample").addEventListener("click", function () {
      setStatus("Loading the sample file ...");
      fetch("demo/sample_sales.csv")
        .then(function (response) {
          if (!response.ok) {
            throw new Error("Could not load the sample file.");
          }
          return response.text();
        })
        .then(function (text) {
          check("sample_sales.csv", text);
        })
        .catch(function (error) {
          fail(error.message || String(error));
        });
    });

    ["dragenter", "dragover"].forEach(function (name) {
      drop.addEventListener(name, function (event) {
        event.preventDefault();
        drop.classList.add("hot");
      });
    });
    ["dragleave", "drop"].forEach(function (name) {
      drop.addEventListener(name, function (event) {
        event.preventDefault();
        drop.classList.remove("hot");
      });
    });
    drop.addEventListener("drop", function (event) {
      if (event.dataTransfer && event.dataTransfer.files.length) {
        readFile(event.dataTransfer.files[0]);
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wire);
  } else {
    wire();
  }
})();
