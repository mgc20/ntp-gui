// Startkontrolle, bewusst in altem JavaScript und ohne Import: Lädt eine Datei des Dashboards nicht oder versteht der
// Browser sie nicht, bliebe die Seite sonst leer und zeigte ewig „verbinde …“. app.js meldet den gelungenen Start mit
// data-started. Der Text bleibt auf dem Gerät, nichts wird verschickt.
(function () {
  var root = document.documentElement;
  var problem = "";
  var shown = false;
  var waited = false;

  function started() { return root.hasAttribute("data-started"); }

  function line(tag, text) {
    var node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function show() {
    if (shown || started()) return;
    var main = document.getElementById("main");
    if (!main) return;
    shown = true;
    var box = document.createElement("section");
    box.className = "card boot-error";
    box.id = "boot-error";
    box.setAttribute("role", "alert");
    box.appendChild(line("h2", "Das Dashboard startet in diesem Browser nicht"));
    box.appendChild(line("p", "Auf den Zeitserver hat das keinen Einfluss. Lade die Seite neu. Hilft das nicht, "
      + "aktualisiere den Browser: Nötig ist Safari 15 (iPadOS oder iOS 15), Chrome 89, Edge 89 oder Firefox 89."));
    var english = line("p", "The dashboard does not start in this browser. Reload the page or update the browser.");
    english.lang = "en";
    box.appendChild(english);
    var button = line("button", "Neu laden");
    button.type = "button";
    button.className = "button primary";
    button.addEventListener("click", function () { window.location.reload(); });
    box.appendChild(button);
    box.appendChild(line("p", "Technische Angabe: " + (problem || "keine Fehlermeldung, Start dauert zu lange")));
    box.appendChild(line("p", "Browser: " + navigator.userAgent));
    main.appendChild(box);
    var label = document.getElementById("sync-label");
    if (label) label.textContent = "nicht gestartet";
  }

  window.addEventListener("error", function (event) {
    if (started()) return;
    var target = event.target;
    if (target && target !== window && target.tagName !== "SCRIPT") return;
    var file = String(event.filename || (target && target.src) || "").split("/").pop();
    if (!problem) problem = (event.message || "Datei nicht geladen") + (file ? " (" + file + (event.lineno ? ":" + event.lineno : "") + ")" : "");
    if (waited || event.message) show(); else setTimeout(show, 1500);
  }, true);
  window.addEventListener("unhandledrejection", function (event) {
    if (started()) return;
    if (!problem) problem = String((event.reason && event.reason.message) || event.reason);
    show();
  });

  // Langsame Verbindung: Startet es doch noch, verschwindet der Hinweis (app.js ersetzt den Inhalt von main).
  setTimeout(function () { waited = true; show(); }, 20000);
}());
