import { el, fmtNs, fmtNumber, isNum, rich } from "../util.js";
import { card, statCard, statGroup, kv, infoButton, badge, emptyState, chartCard, stackTable } from "../ui.js";
import { route } from "../routes.js";
import { t as tr } from "../i18n.js";
import { lineChart } from "../charts.js";
import { axisSeconds } from "../clockhistory.js";
import { hardwareData, matrixList } from "./hardware.js";

const ACCURACY = { "0x20": "25 ns", "0x21": "100 ns", "0x22": "250 ns", "0x23": "1 µs", "0x24": "2,5 µs",
  "0x25": "10 µs", "0x26": "25 µs", "0x27": "100 µs", "0x28": "250 µs", "0x29": "1 ms", "0x2a": "2,5 ms",
  "0x2b": "10 ms", "0x2c": "25 ms", "0x2d": "100 ms", "0x2e": "250 ms", "0x2f": "1 s", "0x30": "10 s",
  "0x31": "> 10 s", "0xfe": "unbekannt" };

// Erklärung je Prüfpunkt (Schlüssel aus devices.ptp_readiness).
const CHECK_HELP = {
  host_network: "hw_network", interface: "ptp_interface", hardware_timestamps: "nic_hw_timestamps",
  phc_device: "phc", candidates: "hw_nic_class", capability: "hw_net_admin", network: "ptp_chk_network",
  clients: "ptp_chk_clients", profile: "ptp_profile",
};

function checklist(checks, report) {
  const perms = report?.permissions;
  return el("ul", { class: "checklist" }, (checks || []).map((raw) => {
    let c = raw;
    // Die Rechte lassen sich über den Hardware-Check echt prüfen statt nur grau zu erklären.
    if (c.key === "capability" && perms && typeof perms.net_admin === "boolean") {
      const ok = perms.net_admin && perms.net_raw !== false;
      const missing = [perms.net_admin ? null : "NET_ADMIN", perms.net_raw === false ? "NET_RAW" : null].filter(Boolean);
      c = { ...c, ok, title: "Rechte: NET_ADMIN / NET_RAW", detail: ok
        ? "Der Container darf Hardware-Zeitstempel einschalten und PTP-Pakete senden."
        : `Es fehlt ${missing.join(" und ")}. In der Compose-Datei „cap_add: [${missing.join(", ")}]“ ergänzen und den Container neu erstellen (docker compose up -d). Sonst meldet ptp4l „ioctl SIOCSHWTSTAMP failed“.` };
    }
    const state = c.ok === true ? "ok" : c.ok === false ? (c.warn ? "warn" : "fail") : "note";
    const icon = { ok: "✓", fail: "✕", warn: "!", note: "i" }[state];
    return el("li", { "data-state": state }, el("span", { class: "check-icon", "aria-hidden": "true", text: icon }),
      el("div", {}, el("div", { class: "hw-row-head" }, el("strong", { text: c.title }), CHECK_HELP[c.key] ? infoButton(CHECK_HELP[c.key], c.title) : null),
        el("p", { text: c.detail })));
  }));
}

const NIC_CLASS = { good: ["PTP-tauglich", "good"], limited: ["eingeschränkt", "warn"], none: ["nur Software", "muted"],
  virtual: ["virtuell – nur Software", "warn"] };

function nicTable(nics, report) {
  if (!nics || !nics.length) return emptyState("Keine Netzwerkkarten gefunden.");
  const yes = (v) => (v ? "ja" : "nein");
  const hw = new Map((report?.ptp?.interfaces || []).map((n) => [n.name, n]));
  const head = (text, help) => el("th", {}, text, " ", infoButton(help, text));
  return el("div", { class: "table-scroll" }, stackTable(el("table", {},
    el("thead", {}, el("tr", {}, head("Netzwerkkarte", "ptp_interface"), head("Treiber", "nic_driver"), head("Zustand", "nic_state"),
      head("HW-Zeitstempel", "nic_hw_timestamps"), head("PTP-Uhr", "phc"), head("Eignung", "nic_suitability"))),
    el("tbody", {}, nics.map((n) => {
      const extra = hw.get(n.name);
      const cls = extra && NIC_CLASS[extra.nic_class];
      const verdict = cls ? badge(cls[0], cls[1], extra.nic_note || null)
        : n.ptp_hardware ? badge("PTP-tauglich", "good")
          : n.virtual_nic ? badge("virtuell – nur Software", "warn") : badge("nur Software", "muted");
      return el("tr", {},
        el("td", { class: "mono", text: n.name }),
        el("td", { text: n.driver || (n.physical ? "?" : "virtuell") }),
        el("td", { text: n.operstate || "–" }),
        el("td", { text: isNum(n.hardware_tx) || n.hardware_tx !== undefined ? `${yes(n.hardware_tx)} / ${yes(n.hardware_rx)}` : "–" }),
        el("td", { class: "mono", text: n.phc || "keine" }),
        el("td", { class: "wrap-cell" }, verdict, extra?.passthrough ? badge("Passthrough", "good", "PCI-Passthrough erkannt") : null,
          extra?.nic_note ? el("div", { class: "sub", text: extra.nic_note }) : null));
    })))));
}

// Die Seite wird alle paar Sekunden neu aufgebaut – aufgeklappte Details sollen offen bleiben.
function keepOpen(ctx, id) {
  return { class: "more", open: ctx.uiState[id] ? true : null,
    ontoggle: (event) => { ctx.uiState[id] = event.currentTarget.open; } };
}

const compare = () => el("div", { class: "compare" },
  el("div", { class: "compare-col" }, el("h3", { text: "Lohnt sich für" }), el("ul", {},
    el("li", {}, rich("Audio und Video über IP: **AES67**, **Ravenna**, Dante nur im AES67-Modus")),
    el("li", {}, rich("Messaufbauten, Datenerfassung, Kameras mit Zeitstempeln")),
    el("li", {}, rich("Lernen und Experimentieren im Homelab")))),
  el("div", { class: "compare-col" }, el("h3", { text: "Nicht nötig für" }), el("ul", {},
    el("li", {}, rich("PCs, Server, Smart-Home, Logs, Zertifikate: Dafür reicht **NTP**")),
    el("li", {}, rich("Geräte ohne PTP: macOS gar nicht, Windows nur eingeschränkt")))));

// PTP aus: eine Karte mit Nutzen und Weg zum Einschalten, wie auf der GPS-Seite – keine leeren Messwert-Karten.
function offCard() {
  return card(tr("pages.ptp.off_title"), { help: "ptp_requirements", class: "ptp-off" },
    el("p", { text: tr("pages.ptp.off_text") }), compare(),
    el("p", {}, el("a", { class: "button", href: route("settings", "", "s=ptp"), text: tr("pages.ptp.off_button") })));
}

export function render(ctx) {
  const { status, history } = ctx;
  const ptp = status.ptp || {};
  if (!ptp.enabled) return [offCard()];
  const devices = ctx.data("devices", "/api/devices", 30);
  const report = hardwareData(ctx);
  const matrixRows = (report?.matrix || []).filter((m) => ["ptp_hw", "ptp_sw", "ptp_to_ntp", "gps_to_ptp"].includes(m.key));
  const masterMode = ptp.is_grandmaster || (status.config || {}).ptp_mode === "master";
  const out = [];

  out.push(card("Brauche ich PTP?", { help: "ptp", class: "explain" },
    el("p", {}, rich("**PTP** (IEEE 1588) verteilt die Zeit im LAN auf **Nanosekunden** genau. Dafür stempelt die Netzwerkkarte jedes Paket selbst. Verzögerungen in Betriebssystem und Treibern fallen so weg.")),
    compare(),
    emptyState("Dieser Server kann beides zugleich: PTP für Geräte, die es können, NTP für alle anderen. Dante nutzt sonst PTPv1, das dieser Server nicht kann. Schalte Dante-Geräte deshalb in den AES67-Modus."),
    el("details", keepOpen(ctx, "ptpReq"), el("summary", { text: "Alle Voraussetzungen im Detail" }), el("p", {}, rich(
      "1. **Netzwerkkarte mit Hardware-Zeitstempeln** und eigener PTP-Uhr (Prüfung unten). Gut: Intel i210/i211/i225/i226/X550, Raspberry Pi CM4/CM5. Virtuelle Karten in VMs können es nicht.  "
      + "2. **Host-Netzwerk**, die Rechte `NET_ADMIN` und `NET_RAW` und das Gerät `/dev/ptpN` im Container.  "
      + "3. **Eine gute Zeitquelle**: Als Grandmaster ist PTP nur mit GPS **plus PPS** sinnvoll. Sonst verteilst du sehr genau eine Zeit, die um Millisekunden falsch ist. Als Slave übernimmt der Server die Zeit eines anderen Grandmasters.  "
      + "4. **PTP-fähige Clients** (Linux mit linuxptp, viele Audio- und Netzwerkgeräte).  "
      + "5. **Switches**: Einfache gehen, sind aber nur auf Mikrosekunden genau. Für Nanosekunden brauchst du Switches mit Transparent- oder Boundary-Clock oder eine Direktverbindung."))),
    el("details", keepOpen(ctx, "ptpGm"), el("summary", {}, "So wird dieser Server zum GPS-Grandmaster ", infoButton("ptp_grandmaster_flow", "Grandmaster")),
      el("ol", { class: "steps gm-flow" },
        el("li", {}, rich("**chrony** stellt die Systemuhr nach GPS, mit **PPS** auf Mikrosekunden genau.")),
        el("li", {}, rich("**phc2sys** überträgt die Systemuhr in die PTP-Uhr der Netzwerkkarte (`/dev/ptp0`). Dabei rechnet es die 37 s zwischen UTC und der PTP-Zeit TAI ein. Schalte dafür „Systemuhr und PTP-Uhr koppeln (phc2sys)“ ein (`PHC2SYS_ENABLE=true`). Die Richtung wählt ntp-gui in der Rolle „Grandmaster“ selbst.")),
        el("li", {}, rich("**ptp4l** verteilt die Zeit der Karte als Grandmaster an alle PTP-Clients im LAN."))),
      el("p", {}, rich("Im Modus **Slave** läuft es umgekehrt: ptp4l übernimmt die Zeit eines anderen Grandmasters in die Karte. chrony liest sie über `PHC_REFCLOCK` und verteilt sie per NTP. Oder phc2sys stellt die Systemuhr, dann läuft chrony mit `-x`.")))));

  out.push(card("Voraussetzungen hier", { help: "ptp_requirements",
    sub: "Live geprüft. Graue Punkte prüfst du selbst." },
    matrixRows.length ? [el("h3", { class: "mini-head" }, "Was mit dieser Hardware geht ", infoButton("hw_matrix", "Was mit dieser Hardware geht")),
      matrixList(matrixRows),
      el("p", { class: "hw-more" }, el("a", { href: route("hardware"), text: "Alle Fähigkeiten im Hardware-Check →" })),
      el("h3", { class: "mini-head hw-gap" }, "Einzelprüfungen ", infoButton("ptp_requirements", "Einzelprüfungen"))] : null,
    devices ? checklist(devices.ptp_checks, report) : emptyState("Wird geprüft …")));
  out.push(card("Netzwerkkarten", { help: "phc", sub: "Fähigkeiten laut `ethtool -T`." },
    devices ? nicTable(devices.interfaces, report) : emptyState("Wird geprüft …")));

  if (ptp.enabled && ptp.running) {
    const metrics = ptp.log_metrics || {};
    out.unshift(statGroup([
      statCard({ label: "Rolle", help: "port_state", value: ptp.is_grandmaster ? "Grandmaster" : (ptp.portState || "–"),
        tone: ptp.synchronised ? "good" : "warn", note: ptp.port_state_label || "" }),
      statCard({ label: "Offset zum Master", help: "offset_from_master", value: ptp.is_grandmaster ? "–" : fmtNs(ptp.offset_ns),
        tone: "muted", note: ptp.is_grandmaster ? "dieser Server ist die Referenz" : `RMS ${isNum(metrics.rms_ns) ? fmtNs(metrics.rms_ns) : "–"}` }),
      statCard({ label: "Laufzeit", help: "mean_path_delay", value: fmtNs(ptp.meanPathDelay ?? metrics.path_delay_ns), tone: "muted",
        note: "eine Richtung" }),
      statCard({ label: "Zeitstempel", help: "timestamping", value: ptp.time_stamping === "hardware" ? "Hardware" : "Software",
        tone: ptp.time_stamping === "hardware" ? "good" : "warn", note: ptp.interface || "" })]));

    out.push(card("PTP im Detail", { help: "grandmaster" }, el("div", { class: "grid-2" },
      kv([
        ["Netzwerkkarte", ptp.interface, "ptp_interface"],
        ["Domain", ptp.domainNumber ?? ptp.domain, "ptp_domain"],
        ["Transport", ptp.transport, "ptp_transport"],
        ["Portzustand", ptp.port_state_label || ptp.portState, "port_state"],
        ["Servo", metrics.servo_state || "–", "ptp_servo"],
        ["Frequenzkorrektur", isNum(metrics.freq_ppb) ? `${fmtNumber(metrics.freq_ppb, 1, { group: false })} ppb` : "–", "ptp_freq"],
        ["RMS / Max", isNum(metrics.rms_ns) ? `${fmtNs(metrics.rms_ns)} / ${fmtNs(metrics.max_ns)}` : "–", "ptp_rms"],
        ["phc2sys", ptp.phc2sys ? (masterMode ? "an, überträgt die Systemuhr in die Karte" : "an, stellt die Systemuhr") : "aus", "phc2sys"],
      ]),
      kv([
        ["Grandmaster", ptp.grandmasterIdentity || ptp.gmIdentity || "–", "grandmaster"],
        // Nur in der Rolle „Grandmaster“ vorhanden; null heißt: noch keine Aussage.
        ptp.foreign_gm === undefined ? null : ["Fremder Grandmaster", ptp.foreign_gm === null ? "–"
          : ptp.foreign_gm.gm ? badge(ptp.foreign_gm.gm, "warn") : "keiner", "ptp_foreign_gm"],
        ["Eigene Kennung", ptp.clockIdentity || "–", "ptp_clock_identity"],
        ["Steps Removed", ptp.stepsRemoved ?? "–", "steps_removed"],
        ["Clock Class (GM)", ptp["gm.ClockClass"] ?? "–", "clock_class"],
        ["Genauigkeit (GM)", ACCURACY[String(ptp["gm.ClockAccuracy"] || "").toLowerCase()] || ptp["gm.ClockAccuracy"] || "–", "clock_accuracy"],
        ["Priority 1 / 2 (GM)", `${ptp.grandmasterPriority1 ?? "–"} / ${ptp.grandmasterPriority2 ?? "–"}`, "grandmaster"],
        ["UTC-Offset", isNum(ptp.currentUtcOffset) ? `${ptp.currentUtcOffset} s` : "–", "utc_offset"],
        ["Zeit rückverfolgbar", ptp.timeTraceable === "1" || ptp.timeTraceable === true ? "ja" : "nein", "ptp_time_traceable"],
      ]))));

    // Diagramme als chartCard: leer → eine Zeile „sammelt seit …“, gleichbleibend → „stabil um …“.
    const offsetSeries = [{ id: "ptp-off", label: "Offset", color: "var(--accent)",
      points: history.map((s) => [s.t, s.ptp?.offset_ns ?? null]) }];
    const delaySeries = [{ id: "ptp-delay", label: "Laufzeit", color: "var(--accent)",
      points: history.map((s) => [s.t, s.ptp?.delay_ns ?? null]) }];
    const axis = (v, step, extent) => axisSeconds(v / 1e9, step / 1e9, extent / 1e9);
    const since = history.length ? history[0].t : null;
    const zone = ctx.status.system?.tz_name || isNum(ctx.status.system?.utc_offset) ? ctx.status.system : null;
    out.push(el("div", { class: "grid-2" },
      chartCard(ctx, { title: "Offset zum Master", help: "offset_from_master", key: "ptp-offset", series: offsetSeries,
        format: (v) => fmtNs(v), flatAbs: 50, since, zone,
        emptyText: ptp.is_grandmaster ? "kein Offset, dieser Server ist selbst der Grandmaster" : undefined,
        draw: (host) => lineChart(host, { series: offsetSeries, format: (v) => fmtNs(v), range: ctx.range, end: ctx.status.system?.time,
          ariaLabel: "Offset zum PTP-Master", axisFormat: axis,
          emptyText: ptp.is_grandmaster ? "Kein Offset: Dieser Server ist selbst der Grandmaster" : undefined }) }),
      chartCard(ctx, { title: "Laufzeit zum Master", help: "mean_path_delay", key: "ptp-delay", series: delaySeries,
        format: (v) => fmtNs(v), since, zone,
        draw: (host) => lineChart(host, { series: delaySeries, format: (v) => fmtNs(v), range: ctx.range, end: ctx.status.system?.time,
          ariaLabel: "Laufzeit zum PTP-Master", axisFormat: axis, zeroLine: false }) })));
    if ((metrics.transitions || []).length) {
      out.push(card("Letzte Zustandswechsel", { help: "port_state" }, el("ol", { class: "transitions" },
        metrics.transitions.map((t) => el("li", {}, el("span", { class: "mono", text: `${t.from} → ${t.to}` }),
          el("span", { class: "muted", text: ` (${t.event})` }))))));
    }
  } else if (ptp.enabled) {
    out.unshift(card("PTP läuft nicht", { class: "card-alert" },
      el("p", {}, rich("PTP ist eingeschaltet, aber ptp4l antwortet nicht. Häufige Gründe zeigt die Prüfliste unten. Den genauen Fehler nennt das Log, z. B. `ioctl SIOCSHWTSTAMP failed`: Dann fehlen Rechte oder Hardware-Zeitstempel.")),
    ));
  }
  if (ptp.enabled && (ptp.log || []).length) {
    out.push(card("ptp4l-Log", {}, el("pre", { class: "log", text: ptp.log.join("\n") })));
  }
  return out;
}
