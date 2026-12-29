import { el, fmtSeconds, fmtDuration, fmtNumber, fmtIsoUtc, fmtDate, isNum, rich, apiPost, holdoverNote, fmtZoned, serverZone } from "../util.js";
import { t as tr } from "../i18n.js";
import { aloneNote } from "../restartwarn.js";
import { card, statCard, statGroup, kv, infoButton, badge, emptyState, errorState, loadingOr, toast, chartCard } from "../ui.js";
import { lineChart, skyPlot, snrBars, satCode, SAT_LETTERS, SNR_GOOD, SNR_USABLE } from "../charts.js";
import { stateBadge, reasonCell, reasonDiffers, hasMeasurement } from "./sources.js";
import { axisSeconds } from "../clockhistory.js";
import { hardwareData, hardwareError, pickReceiver, accuracyLadder, PPS_PATH } from "./hardware.js";
import { receptionCard, roleCard, antennaCard } from "./gpsquality.js";
import { gnssCard } from "./gnss.js";
import { netGpsCard } from "./netgps.js";

// 1.5.4: kein „gesamter Verlauf“ mehr – über 30 Tage dauerte das auf einem Pi Sekunden, alle 15 s.
// Der Server begrenzt ohnehin auf 7 Tage (CALIBRATION_MAX_WINDOW).
const WINDOWS = [[3600, "letzte Stunde"], [21600, "letzte 6 h"], [86400, "letzte 24 h"], [604800, "letzte 7 Tage"]];
const CAL_DEFAULT_WINDOW = 86400;

// Karte „Dein Empfänger“ aus dem Hardware-Check – auch bei ausgeschaltetem GPS.
function receiverCard(ctx, report) {
  const link = el("a", { href: "#/uhr/hardware", class: "insight-action", text: "Details → Hardware-Check" });
  if (!report) {
    const failed = hardwareError(ctx);
    return card("Dein Empfänger", { help: "gps_receiver_card" },
      failed ? errorState(failed, "den Hardware-Bericht") : emptyState("Hardware wird geprüft …"));
  }
  const receiver = pickReceiver(report);
  if (!receiver) {
    return card("Dein Empfänger", { help: "gps_receiver_card" },
      el("div", { class: "verdict", "data-tone": "info" }, el("p", { text: "Kein GPS-Empfänger gefunden, weder am Host noch im Container." })),
      emptyState("USB-Sticks erscheinen als `/dev/ttyACM0` oder `/dev/ttyUSB0`, GPS-HATs am Raspberry Pi als `/dev/ttyAMA0` oder `/dev/serial0`."),
      link);
  }
  const path = PPS_PATH[receiver.pps_path] || PPS_PATH.unknown;
  return card("Dein Empfänger", { help: "gps_receiver_card", badge: receiver.configured ? null : badge("nicht eingetragen", "muted", "Erster gefundener Empfänger. In den Einstellungen steht ein anderes Gerät") },
    el("div", { class: "verdict", "data-tone": receiver.tone || "info" },
      el("span", { class: "verdict-label" }, receiver.product || receiver.dev || "Empfänger", " ", infoButton("hw_verdict", "Urteil")),
      el("p", { text: receiver.verdict || "–" })),
    el("div", { class: "hw-item-grid" },
      kv([
        ["Schnittstelle", `${receiver.interface || "–"}${receiver.dev ? ` · ${receiver.dev}` : ""}`, "hw_interface"],
        ["PPS-Weg", path.label, "hw_pps_path"],
        ["Genauigkeit", receiver.accuracy || "–", "hw_accuracy"],
      ]),
      accuracyLadder(receiver, report)),
    link);
}

// PPS-Kachel: Einstellung + tatsächliche Impulse aus dem Hardware-Check.
function ppsTile(gps, cfg, report) {
  const sources = report?.pps || [];
  const wanted = cfg.gps_pps_device || gps.pps_missing || gps.pps;
  const source = sources.find((p) => p.configured) || sources.find((p) => wanted && p.dev === wanted) || null;
  const receiver = pickReceiver(report);
  if (source) {
    if (source.state === "live") {
      return statCard({ label: "PPS", help: "hw_pps_state", value: "live", unit: isNum(source.rate_hz) ? `${fmtNumber(source.rate_hz, 1)} Hz` : "",
        tone: source.configured ? "good" : "warn", note: source.configured ? source.dev : `${source.dev}, nicht eingetragen` });
    }
    return statCard({ label: "PPS", help: "hw_pps_state", value: "keine Impulse", tone: source.configured ? "crit" : "warn",
      note: `${source.dev} · ${source.state === "never" ? "noch nie ein Impuls" : "kein Fix? Kabel/Pin?"}` });
  }
  if (gps.pps_missing) return statCard({ label: "PPS", help: "pps", value: "fehlt", tone: "crit", note: `${gps.pps_missing} fehlt im Container` });
  if (gps.pps) {
    const seen = report?.gps?.gpsd_pps?.seen;
    return statCard({ label: "PPS", help: "hw_gpsd_pps", value: seen === false ? "keine Impulse" : seen ? "live" : "aktiv",
      tone: seen === false ? "warn" : "good", note: gps.pps });
  }
  return statCard({ label: "PPS", help: "pps", value: "kein PPS", tone: "muted",
    note: receiver ? (PPS_PATH[receiver.pps_path] || PPS_PATH.unknown).label : "USB-Empfänger: ms-Genauigkeit" });
}

function disabledView(ctx) {
  return [
    receiverCard(ctx, hardwareData(ctx)),
    card("GPS ist nicht eingeschaltet", { help: "gps" },
      el("p", {}, rich("Mit einem GPS-Empfänger hat dieser Server eine eigene Zeitquelle, unabhängig vom Internet (**Stratum 1**).")),
      el("div", { class: "compare" },
        el("div", { class: "compare-col" }, el("h3", { text: "USB-GPS ohne PPS (z. B. VK-162)" }),
          el("ul", {},
            el("li", {}, rich("Nach der Kalibrierung auf **1–10 ms** genau. Das schafft auch NTP über gutes Festnetz.")),
            el("li", {}, rich("**Lohnt sich bei**: Mobilfunk, Starlink und Satellit (dort hat NTP 10–50 ms Fehler), häufigen Ausfällen und Netzen ohne Internet.")),
            el("li", {}, rich("**Außerdem**: GPS deckt falsche Internetzeit auf.")))),
        el("div", { class: "compare-col" }, el("h3", { text: "GPS mit PPS (HAT, GPIO, seriell)" }),
          el("ul", {},
            el("li", {}, rich("**Unter 1 µs** genau, also über tausendmal besser.")),
            el("li", {}, rich("Nötig für einen sinnvollen **PTP-Grandmaster**.")),
            el("li", {}, rich("Am Raspberry Pi über GPIO (`dtoverlay=pps-gpio`)."))))),
      el("p", {}, el("a", { href: "#/system/einstellungen?s=gps", class: "button", text: "GPS in den Einstellungen einschalten" }))),
    netGpsCard(ctx),
  ];
}

// --- Automatische Kalibrierung (GET /api/gps/autocal, POST /api/gps/autocal/rollback) ---
const AUTOCAL_TONE = { off: "muted", suggest: "info", auto: "good" };
const AUTOCAL_ACTION = { none: ["keine Änderung", "muted"], suggest: ["Vorschlag", "warn"], apply: ["wird geändert", "good"] };

// Einstellwert in Sekunden (Offset, Delay aus chrony.conf): volle Genauigkeit, deutsches Komma, ohne
// Nullen am Ende – „0,123 s“ statt „0.123 s“.
function configSeconds(value) {
  const number = typeof value === "string" && value.trim() !== "" ? Number(value) : value;
  return isNum(number) ? `${fmtNumber(number, 6, { group: false })} s` : `${value ?? "–"} s`;
}

function fmtWhen(unix) {
  return fmtDate(unix, { date: "numeric" });
}

// Nach einer Offset-Änderung wartet die Messung erst die Einschwingzeit ab – der
// Zeitpunkt liegt dann noch in der Zukunft. Maßgeblich ist die Uhr des Servers.
function measuringLabel(ctx, since) {
  const now = isNum(ctx.status?.system?.time) ? ctx.status.system.time : Date.now() / 1000;
  return isNum(since) && since > now ? "Messung zählt ab" : "Messung zählt seit";
}

function fmtMs(value, signed = false) {
  return isNum(value) ? `${fmtNumber(value, 1, { signed, group: false })} ms` : "–";
}

function autocalReference(decision) {
  const ref = decision?.reference;
  if (!ref || !isNum(ref.current_network)) return "–";
  const inWindow = isNum(ref.window_median) ? ` · im Messzeitraum im Mittel ${fmtNumber(ref.window_median, 1)}` : "";
  return `${fmtNumber(ref.current_network)} genutzt, davon ${fmtNumber(ref.current_nts || 0)} mit NTS${inWindow}`;
}

async function rollbackAutocal(ctx, button, change) {
  const text = `Offset von ${configSeconds(change.new_offset)} auf ${configSeconds(change.old_offset)} zurücksetzen? chrony startet dafür kurz neu.${holdoverNote(ctx)}${aloneNote(ctx)}`;
  if (!window.confirm(text)) return;
  button.disabled = true;
  try {
    const result = await apiPost("/api/gps/autocal/rollback", { steps: 1 });
    toast(result.reload_triggered ? `Zurückgenommen: Offset ${configSeconds(result.restored_offset)}, Zeitdienste starten neu`
      : `Zurückgenommen: Offset ${configSeconds(result.restored_offset)}`);
    ctx.watchReload();
    ctx.invalidate("autocal");
    ctx.invalidate("calibration");
    ctx.refresh();
  } catch (error) {
    toast(error.message, "crit");
    button.disabled = false;
  }
}

function autocalChanges(ctx, auto) {
  const changes = auto.changes || [];
  if (!changes.length) return emptyState("Bisher keine automatischen Änderungen.");
  const rollback = auto.rollback || {};
  return el("table", { class: "mini-table" },
    el("thead", {}, el("tr", {},
      el("th", { text: "Zeit" }),
      el("th", { text: "Art" }),
      el("th", {}, "Offset ", infoButton("gps_offset", "Offset")),
      el("th", {}, "Grund ", infoButton("autocal_changes", "Änderungen")),
      el("th", {}, infoButton("autocal_rollback", "Rückgängig")))),
    el("tbody", {}, changes.map((change) => {
      let action = null;
      if (change.kind === "auto" && change.rolled_back) {
        action = badge("zurückgenommen", "muted", `am ${fmtWhen(change.rolled_back)}`);
      } else if (change.kind === "auto" && rollback.possible && rollback.change_id === change.id) {
        const button = el("button", { type: "button", class: "button", text: "Rückgängig",
          disabled: ctx.readonly || auto.readonly ? true : null,
          title: `Offset wieder auf ${configSeconds(change.old_offset)} setzen` });
        button.addEventListener("click", () => rollbackAutocal(ctx, button, change));
        action = button;
      } else if (change.kind === "auto" && rollback.change_id === change.id && rollback.reason) {
        action = badge("nicht möglich", "warn", rollback.reason);
      }
      return el("tr", {},
        el("td", { text: fmtWhen(change.t) }),
        el("td", { text: change.kind === "rollback" ? "Rücknahme" : "automatisch" }),
        el("td", { text: `${configSeconds(change.old_offset)} → ${configSeconds(change.new_offset)}` }),
        el("td", { text: change.reason || "–" }),
        el("td", {}, action));
    })));
}

/**
 * Texte der automatischen Kalibrierung ohne Doppelungen (F16): Der Server baut den Plan aus dem Satz der
 * Phase („misst seit …“) – und die Entscheidung trägt oft denselben Satz. Jeder Satz steht nur einmal da:
 * im Plan, sonst in der Zeile „Phase“, sonst in „Entscheidung“. Bei einer Störungssperre steht der Plan
 * (mit dem Sperrtext) als rote Hinweisbox da statt einer zweiten Box mit fast demselben Text.
 */
export function autocalTexts(auto) {
  const norm = (text) => String(text || "").replace(/\s+/g, " ").trim();
  const plan = norm(auto?.plan) || null;
  const phaseRaw = norm(auto?.phase?.text);
  const reasonRaw = norm(auto?.decision?.reason);
  const inPlan = (text) => Boolean(text && plan && plan.includes(text));
  const phaseText = phaseRaw && !inPlan(phaseRaw) ? phaseRaw : null;
  const reason = reasonRaw && !inPlan(reasonRaw) && reasonRaw !== phaseText
    && !(phaseText && phaseText.includes(reasonRaw)) ? reasonRaw : null;
  const held = Boolean(auto?.decision?.guard_hold);
  const holdInText = [plan, phaseText, reason].some((t) => t && t.includes("Gesperrt wegen GNSS-Störung"));
  return { plan, phaseText, reason, held, holdCallout: held && !holdInText };
}

// Offset von Hand geändert (z. B. „zurücksetzen“), während die automatische Kalibrierung läuft:
// sagen, was sie als Nächstes tut, und den Kalibrier-Vorschlag mit einem Klick anbieten.
function autocalPlan(auto, applyOffer) {
  if (!auto.plan) return null;
  const manual = auto.manual_change;
  // Störungssperre: der Plan enthält den Sperrtext – als rote Box, ohne Einladung zum Übernehmen.
  if (auto.decision?.guard_hold) return el("div", { class: "callout", "data-tone": "crit" }, el("p", { text: auto.plan }));
  if (!manual) return el("p", { text: auto.plan });
  const parts = [el("p", { text: auto.plan })];
  if (applyOffer) parts.push(el("div", { class: "cal-apply" }, applyOffer()));
  return el("div", { class: "callout" }, parts);
}

function autocalSection(ctx, applyOffer = null) {
  const auto = ctx.data("autocal", "/api/gps/autocal", 60);
  const head = el("h3", { class: "mini-head" }, "Automatische Kalibrierung ", infoButton("autocal_mode", "Automatische Kalibrierung"));
  if (!auto) return el("div", { class: "autocal" }, head, loadingOr(ctx, "autocal", "/api/gps/autocal", "die Kalibrierung"));
  const decision = auto.decision || {};
  const [actionLabel, actionTone] = AUTOCAL_ACTION[decision.action] || AUTOCAL_ACTION.none;
  const settingsLink = el("a", { href: "#/system/einstellungen?s=gps", text: "Modus in den Einstellungen ändern" });
  const parts = [
    head,
    el("div", { class: "cal-status", "data-tone": AUTOCAL_TONE[auto.mode] || "muted" },
      badge(`Modus: ${auto.mode_label || auto.mode}`, AUTOCAL_TONE[auto.mode] || "muted"),
      el("span", { text: auto.mode_text || "" })),
    el("p", {}, settingsLink),
  ];
  if (auto.mode !== "off") {
    const phase = auto.phase || null;
    const texts = autocalTexts(auto);
    parts.push(kv([
      phase ? ["Phase", el("span", {}, badge(phase.label, phase.tone || "muted"), texts.phaseText ? ` ${texts.phaseText}` : null), "autocal_phase"] : null,
      ["Entscheidung", el("span", {}, badge(actionLabel, actionTone), texts.reason ? ` ${texts.reason}` : null), "autocal_decision"],
      isNum(decision.bias_ms) ? ["Gemessene Abweichung", `${fmtMs(decision.bias_ms, true)} (Streuung ± ${fmtMs(decision.spread_ms)})`, "autocal_bias"] : null,
      isNum(decision.threshold_ms) ? ["Schwelle", fmtMs(decision.threshold_ms), "autocal_threshold"] : null,
      decision.reference ? ["Vergleichsquellen", autocalReference(decision), "autocal_reference"] : null,
      [measuringLabel(ctx, decision.measuring_since), fmtWhen(decision.measuring_since), "autocal_window"],
      auto.mode === "auto" && isNum(auto.next_change_at) ? ["Nächster Schritt", fmtWhen(auto.next_change_at), "autocal_next"] : null,
      auto.mode === "auto" ? ["Größter Schritt", fmtMs(auto.max_step_ms), "autocal_step"] : null,
    ]));
    const plan = autocalPlan(auto, applyOffer);
    if (plan) parts.push(plan);
    if (texts.held) {
      if (texts.holdCallout) parts.push(el("div", { class: "callout", "data-tone": "crit" },
        el("p", { text: "Gesperrt wegen GNSS-Störung. Hast du Empfänger, Antenne oder USB-Port gewechselt? Dann klick in der Karte „GNSS-Störungen“ auf „Neu lernen“. ntp-gui misst danach neu und korrigiert selbst. Sonst prüfe Antenne und Umgebung. Übernimm den Versatz nicht von Hand: Er könnte von einem gefälschten Signal stammen." })));
    } else if (decision.action === "suggest" && isNum(decision.new_offset)) {
      const delay = isNum(decision.new_delay) ? `, Delay ${configSeconds(decision.new_delay)}` : "";
      parts.push(emptyState(`Vorschlag: Offset ${configSeconds(decision.new_offset)}${delay}. Übernimm ihn oben mit „Vorschlag übernehmen“, wenn der Messzeitraum passt.`));
    }
  }
  parts.push(el("h3", { class: "mini-head" }, "Letzte automatische Änderungen ", infoButton("autocal_changes", "Änderungen")));
  parts.push(autocalChanges(ctx, auto));
  return el("div", { class: "autocal" }, parts);
}

function calibrationCard(ctx, gpsSource) {
  const cfg = ctx.status.config || {};
  const windowSeconds = WINDOWS.some(([s]) => s === ctx.uiState.calWindow) ? ctx.uiState.calWindow : CAL_DEFAULT_WINDOW;
  // Lange Fenster seltener neu messen: 7 Tage ändern sich in 15 s nicht.
  const calUrl = `/api/gps/calibration?window=${windowSeconds}`;
  const cal = ctx.data("calibration", calUrl, windowSeconds > CAL_DEFAULT_WINDOW ? 120 : 15);
  // Für die Rückfrage beim Übernehmen: Meldet die Störungserkennung gerade etwas?
  const gnssNow = ctx.data("gnss", "/api/gnss", 10);
  const autoNow = ctx.data("autocal", "/api/gps/autocal", 60);
  const body = [];
  let applyOffer = null;   // „Vorschlag übernehmen“ auch im Hinweis der automatischen Kalibrierung

  body.push(el("p", {}, rich("Ein USB-Empfänger meldet die Zeit immer etwas **zu spät**, meist 20–150 ms. ntp-gui vergleicht das GPS mit den Netzquellen und schlägt den passenden Korrekturwert vor."), " ", infoButton("gps_offset", "Warum ein Offset?")));
  body.push(el("div", { class: "toolbar" }, el("span", { class: "toolbar-label", text: "Messzeitraum" }),
    el("div", { class: "range-group" }, WINDOWS.map(([seconds, label]) => el("button", {
      type: "button", class: `range${windowSeconds === seconds ? " is-active" : ""}`, text: label,
      onclick: () => { ctx.uiState.calWindow = seconds; ctx.invalidate("calibration"); ctx.rerender(); },
    })))));

  if (!cal) {
    body.push(loadingOr(ctx, "calibration", calUrl, "die Messung"));
    body.push(autocalSection(ctx));
    return card("GPS kalibrieren", { help: "gps_offset", id: "kalibrierung" }, body);
  }
  const tone = { ready: "good", calibrated: "good", preliminary: "warn", insufficient: "muted" }[cal.status] || "muted";
  body.push(el("div", { class: "cal-status", "data-tone": tone },
    badge({ ready: "Vorschlag bereit", calibrated: "bereits kalibriert", preliminary: "vorläufig", insufficient: "zu wenig Daten" }[cal.status] || cal.status, tone),
    el("span", { text: cal.message })));
  if (autoNow?.mode === "auto" && cal.status === "ready" && !autoNow.decision?.guard_hold) {
    body.push(emptyState("Du musst nichts tun: Die automatische Kalibrierung (siehe unten) übernimmt den Wert selbst. „Vorschlag übernehmen“ brauchst du nur, wenn du nicht warten willst."));
  }
  if (isNum(cal.since_offset_change)) {
    body.push(emptyState(`Es zählen nur Werte seit der letzten Offset-Änderung (ab ${fmtWhen(cal.since_offset_change)}). Ältere passen nicht mehr.`));
  }

  if (isNum(cal.bias)) {
    // Modus „gemessen“ (ohne PPS): chrony nutzt die gemessene Schranke bzw. den Standard, nicht
    // gps_delay – dann zeigt „aktuell“ diesen Wert und „Übernehmen“ setzt nur den Offset.
    const delayManaged = cal.delay_managed === true;
    const delayChanged = !delayManaged && Math.abs(cal.suggested_delay - cal.current_delay) > 1e-9;
    const delaySourceLabel = cal.delay_source === "measured" ? "gemessen" : "Standard";
    const offsetChanged = Math.abs(cal.suggested_offset - cal.current_offset) > 0.0005;
    body.push(el("div", { class: "cal-grid" },
      kv([
        ["Gemessene Verspätung", fmtSeconds(cal.bias, 3, true), "gps_offset"],
        ["Streuung", `± ${fmtSeconds(cal.spread)}`, "jitter"],
        ["Datenbasis", `${fmtNumber(cal.samples)} Messungen über ${fmtDuration(cal.duration_seconds)}`, "gps_samples"],
      ]),
      el("table", { class: "cal-table" },
        el("thead", {}, el("tr", {}, el("th", { text: "" }), el("th", { text: "aktuell" }), el("th", { text: "Vorschlag" }))),
        el("tbody", {},
          el("tr", {}, el("th", {}, "Offset ", infoButton("gps_offset", "Offset")), el("td", { text: `${configSeconds(cal.current_offset)}` }),
            el("td", { class: offsetChanged ? "changed" : "", text: `${configSeconds(cal.suggested_offset)}` })),
          el("tr", {}, el("th", {}, "Delay ", infoButton("gps_delay", "Delay")),
            el("td", { text: delayManaged ? `${configSeconds(cal.current_delay)} (${delaySourceLabel})` : `${configSeconds(cal.current_delay)}` }),
            el("td", { class: delayChanged ? "changed" : "", text: delayManaged ? "automatisch gemessen" : `${configSeconds(cal.suggested_delay)}` }))))));

    // Die Wahl im Feld übersteht den Live-Refresh (die Seite wird alle paar Sekunden neu gebaut). Sie gilt,
    // bis übernommen wird oder sich die gespeicherte Rolle anderswo ändert.
    const savedRole = cfg.gps_select || "auto";
    const pick = ctx.uiState.calRole;
    const roleValue = pick && pick.base === savedRole ? pick.value : savedRole;
    const role = el("select", { id: "cal-role", "aria-label": "Rolle des GPS" },
      [["auto", "automatisch: chrony entscheidet"], ["prefer", "bevorzugen: GPS ist erste Wahl"]].map(([value, label]) =>
        el("option", { value, selected: roleValue === value ? true : null, text: label })));
    role.addEventListener("change", () => { ctx.uiState.calRole = { value: role.value, base: savedRole }; });
    const applyButton = (label) => {
      const button = el("button", { type: "button", class: "button primary", text: label,
        disabled: ctx.readonly || cal.status === "insufficient" ? true : null,
        title: `Offset ${configSeconds(cal.suggested_offset)} übernehmen` });
      button.addEventListener("click", async () => {
        const hold = autoNow?.decision?.guard_hold;
        const disturbed = gnssNow && (["warnung", "stoerung"].includes(gnssNow.stage) || gnssNow.lock?.locked);
        if ((hold || disturbed) && !window.confirm("Die Störungserkennung meldet gerade eine Warnung oder Störung beim GPS"
          + (hold ? " (die automatische Kalibrierung ist deshalb gesperrt)" : "") + ". Der Versatz kann jetzt von einem "
          + "gefälschten Signal stammen. Prüfe zuerst Antenne und Umgebung. Trotzdem übernehmen?")) return;
        if ((holdoverNote(ctx) || aloneNote(ctx)) && !window.confirm(`Offset ${configSeconds(cal.suggested_offset)} übernehmen? chrony startet dafür kurz neu.${holdoverNote(ctx)}${aloneNote(ctx)}`)) return;
        button.disabled = true;
        try {
          const changes = { gps_offset: cal.suggested_offset, gps_select: role.value };
          if (!delayManaged) changes.gps_delay = cal.suggested_delay;
          const result = await apiPost("/api/settings", { changes });
          ctx.uiState.calRole = null;
          toast(result.reload_triggered ? "Übernommen, Zeitdienste starten neu" : (result.reload_note || "Gespeichert"));
          ctx.watchReload();
          ctx.invalidate("calibration");
          ctx.invalidate("autocal");
        } catch (error) {
          toast(error.message, "crit");
          button.disabled = false;
        }
      });
      return button;
    };
    const apply = applyButton("Vorschlag übernehmen");
    if (cal.status === "ready" && offsetChanged) {
      applyOffer = () => applyButton(`Vorschlag übernehmen (Offset ${configSeconds(cal.suggested_offset)})`);
    }
    body.push(el("div", { class: "cal-apply" },
      el("label", { class: "inline-field" }, el("span", {}, "Rolle ", infoButton("gps_role", "Rolle")), role), apply));
    if (delayManaged) {
      body.push(emptyState("Den Delay (größter möglicher Fehler) misst ntp-gui im Modus „gemessen“ selbst. „Übernehmen“ setzt nur Offset und Rolle. Den Delay stellst du von Hand ein unter Einstellungen → GPS → „Max. Fehler ohne PPS“."));
    }
    body.push(emptyState(autoNow?.mode === "auto"
      ? "Nach dem Übernehmen startet chrony neu. Die Abweichung sollte danach um 0 schwanken. Wechselst du Empfänger, USB-Port oder Firmware, misst ntp-gui neu und korrigiert selbst."
      : "Nach dem Übernehmen startet chrony neu. Die Abweichung sollte danach um 0 schwanken. Wechselst du Empfänger, USB-Port oder Firmware, kalibriere neu."));

    const host = el("div", { class: "chart-host" });
    body.push(host);
    ctx.afterRender(() => lineChart(host, {
      series: [
        { id: "diff", label: "GPS − Netzwerk", color: "var(--accent)", points: (cal.series || []).map((p) => [p.t, p.d]) },
        { id: "median", label: "Median", color: "var(--ink-muted)", points: (cal.series || []).map((p) => [p.t, cal.bias]) },
      ],
      format: (v) => fmtSeconds(v, 3, true), axisFormat: axisSeconds, height: 200, zeroLine: true,
    }));
  }
  // Dieselbe PPS-Prüfung wie im Server (gpsquality.has_pps): Gerät vorhanden oder „PPS über gpsd“.
  const bound = cfg.gps_bound || {};
  const fallback = !bound.pps && (cfg.gps_bound_mode || "measured") === "measured" && cfg.gps_select !== "prefer";
  const delayNow = isNum(bound.delay) ? bound.delay : cfg.gps_delay;
  if (gpsSource && gpsSource.select_state === "large_distance" && fallback) {
    body.push(el("div", { class: "callout" }, rich("**Darum steht das GPS auf „Unsicherheit zu groß“:** Das ist gewollt. "
      + "Ohne PPS ist das GPS die **Rückfallebene** (siehe „Rolle des GPS“). chrony nimmt die Netzquellen, solange sie genauer "
      + "sind. Wird das Internet schlecht oder fällt aus, übernimmt das GPS von selbst."),
      " ", infoButton("gpsq_role", "Rolle des GPS")));
  } else if (gpsSource && gpsSource.select_state === "large_distance") {
    body.push(el("div", { class: "callout" }, rich("**Darum steht das GPS auf „Unsicherheit zu groß“:** Mit Delay "
      + `${delayNow} s rechnet chrony mit bis zu ${fmtSeconds(delayNow / 2)} Fehler. Die Netzquellen sind viel genauer. `
      + "Mit dem kleineren Delay aus dem Vorschlag kann chrony das GPS wählen.")));
  }
  body.push(autocalSection(ctx, applyOffer));
  return card("GPS kalibrieren", { help: "gps_offset", id: "kalibrierung" }, body);
}

// Delay, den chrony wirklich nutzt: im Modus „gemessen“ die gemessene Schranke bzw. der
// vorsichtige Standard (nicht die Einstellung gps_delay), sonst die Einstellung.
// 1.12: Wartet eine automatisch angepasste Schranke noch auf den Neustart von chronyd (Neustart-Koordinator),
// gilt in chronyd noch die bisherige („delay“); die gespeicherte steht unter „saved“ und kommt als Hinweis dazu.
export function delayCell(cfg, system = {}) {
  const bound = cfg.gps_bound || {};
  if (bound.managed && isNum(bound.delay)) {
    const what = isNum(bound.saved) ? "bisher" : bound.source === "measured" ? "gemessen" : "vorsichtiger Standard";
    const text = `${bound.delay} s (${what}, ± ${fmtSeconds(bound.delay / 2)})`;
    const wait = bound.restart;
    if (!isNum(bound.saved) || !wait) return text;
    const time = isNum(wait.next_try) ? fmtZoned(wait.next_try, serverZone(system) ? system : null,
      { hour: "2-digit", minute: "2-digit" }, null, "toLocaleTimeString") : "–";
    const when = tr(`pages.gps.bound_when.${["limit", "holdover", "retry", "peers"].includes(wait.state) ? wait.state : "collecting"}`, { time });
    // Kurzes Badge (bricht nicht um), der ganze Satz als umbrechender Text darunter.
    return el("span", {}, `${text} `, badge(tr("pages.gps.bound_badge"), wait.state === "retry" ? "warn" : "info"),
      el("span", { class: "kv-note", text: tr("pages.gps.bound_pending",
        { delay: `${bound.saved} s (± ${fmtSeconds(bound.saved / 2)})`, when }) }));
  }
  return `${configSeconds(cfg.gps_delay)} (eingestellt)`;
}

/** Ein Satz zum Empfang über der Himmelskarte. Zahlen wie die Kachel „Satelliten“. */
export function skyVerdict(gps) {
  const say = (key, params) => tr(`pages.gps.verdict.${key}`, params);
  if (!gps.running) return say("offline");
  const sats = gps.satellites || [];
  const good = (list) => list.filter((s) => isNum(s.snr) && s.snr >= SNR_GOOD).length;
  if (!gps.has_fix) {
    const heard = sats.filter((s) => isNum(s.snr) && s.snr > 0);
    if (!sats.length && gps.satellites_seen) return say("no_fix_seen", { count: gps.satellites_seen });
    return heard.length ? say(good(heard) ? "no_fix" : "no_fix_weak", { count: heard.length, good: good(heard) }) : say("no_signal");
  }
  const used = gps.satellites_used || 0;
  const seen = gps.satellites_seen || 0;
  if (!seen) return say("unnamed");
  const mine = sats.filter((s) => s.used);
  // Ohne Liste (nur Anzahl gemeldet) gibt es zur Signalstärke nichts zu sagen.
  const key = !mine.some((s) => isNum(s.snr)) ? "used_plain" : good(mine) ? "used" : "used_weak";
  return say(key, { used, seen, good: good(mine) });
}

/** Kürzel und Namen der vorkommenden Systeme; ohne Kürzel im Bild auch keine Zeile. */
function satLegend(sats) {
  const letters = Object.entries(SAT_LETTERS).filter(([name]) => sats.some((s) => s.system === name && satCode(s)));
  return letters.length ? el("ul", { class: "sat-legend", "aria-label": tr("pages.gps.legend") },
    letters.map(([name, letter]) => el("li", {}, el("b", { text: letter }), ` ${name}`))) : null;
}

// Punkt und Balken eines Satelliten gehören zusammen: Wer einen wählt, sieht beide hervorgehoben, auch nach dem
// nächsten Neuzeichnen.
function drawSatellites(ui, sky, bars, sats) {
  const same = (a, b) => a.system === b.system && a.prn === b.prn && a.svid === b.svid;
  const onPick = (sat) => {
    ui.gpsSat = sat;
    plot.mark(sat);
    chart.mark(sat);
  };
  const plot = skyPlot(sky, sats, { onPick });
  const chart = snrBars(bars, sats, { onPick });
  const kept = ui.gpsSat ? sats.find((s) => same(s, ui.gpsSat)) : null;
  if (kept) { plot.mark(kept); chart.mark(kept); }
}

export function render(ctx) {
  const { status, history } = ctx;
  const gps = status.gps || {};
  if (!gps.enabled) return disabledView(ctx);
  const cfg = status.config || {};
  const gpsSource = (status.sources || []).find((s) => s.mode === "#" && s.name === cfg.gps_refid);
  // Ohne Messung (Reach 0, „?“/„x“ ohne Messreihe) meldet chronyc Offset 0 – wie auf „Zeitquellen“ „–“ zeigen.
  const measured = hasMeasurement(gpsSource);
  const gpsOffset = measured && isNum(gpsSource.offset) ? fmtSeconds(gpsSource.offset, 3, true) : "–";
  const gpsJitter = measured && isNum(gpsSource.std_dev) ? fmtSeconds(gpsSource.std_dev) : "–";
  const report = hardwareData(ctx);

  const tiles = statGroup([
    statCard({ label: "Fix", help: "fix", value: gps.running ? (gps.mode_label || "–") : "gpsd offline",
      tone: gps.has_fix ? "good" : gps.running ? "warn" : "crit", note: gps.device || "" }),
    statCard({ label: "Satelliten", help: "satellites", value: `${gps.satellites_used ?? 0} / ${gps.satellites_seen ?? 0}`,
      tone: (gps.satellites_used || 0) >= 4 ? "good" : "warn", note: "genutzt / sichtbar" }),
    statCard({ label: "HDOP", help: "dop", value: isNum(gps.hdop) ? fmtNumber(gps.hdop, 2) : "–",
      tone: isNum(gps.hdop) ? (gps.hdop < 2 ? "good" : gps.hdop < 5 ? "warn" : "crit") : "muted",
      note: `PDOP ${isNum(gps.pdop) ? fmtNumber(gps.pdop, 2) : "–"} · VDOP ${isNum(gps.vdop) ? fmtNumber(gps.vdop, 2) : "–"}` }),
    statCard({ label: "Signal", help: "snr", value: isNum(gps.snr_avg) ? fmtNumber(gps.snr_avg, 1) : "–", unit: "dB-Hz",
      tone: isNum(gps.snr_avg) ? (gps.snr_avg >= SNR_GOOD ? "good" : gps.snr_avg >= SNR_USABLE ? "warn" : "crit") : "muted",
      note: `Ø der genutzten · max. ${isNum(gps.snr_max) ? fmtNumber(gps.snr_max, 1) : "–"}` }),
    ppsTile(gps, cfg, report),
    statCard({ label: "In chrony", help: "gps_role", value: gpsSource ? ({ "*": "ausgewählt", "+": "kombiniert", "-": "beobachtet", x: "geht falsch", "?": "keine Daten" }[gpsSource.state] || gpsSource.state) : "–",
      tone: gpsSource ? ({ "*": "good", "+": "good", "-": "muted", x: "crit", "?": "crit" }[gpsSource.state] || "muted") : "muted",
      note: gpsSource ? `Offset ${gpsOffset}` : "Refclock nicht aktiv" }),
  ], { class: "stat-row is-six" });

  const chronyCard = card("GPS in chrony", { help: "gps_value", sub: "Wie chrony das GPS gerade bewertet." },
    gpsSource ? kv([
      ["Zustand", stateBadge(gpsSource), "gps_source_state"],
      reasonDiffers(gpsSource) ? ["Grund", reasonCell(gpsSource), "gps_select_reason"] : null,
      ["Offset der letzten Messung", gpsOffset, "source_offset"],
      ["Jitter", gpsJitter, "jitter"],
      ["Eingestellter Offset", `${configSeconds(cfg.gps_offset)}`, "gps_offset"],
      ["Delay in chrony", delayCell(cfg, status.system || {}), "gps_delay"],
      ["Rolle", { auto: "automatisch", prefer: "bevorzugt", noselect: "nur beobachten" }[cfg.gps_select] || cfg.gps_select, "gps_role"],
    ]) : emptyState("chrony kennt das GPS nicht, meist weil das Gerät beim Start fehlte. Den Grund nennt der Hinweis oben auf der Übersicht."));

  const sky = el("div", { class: "chart-host" });
  const bars = el("div", { class: "chart-host" });
  const sats = gps.satellites || [];
  ctx.afterRender(() => drawSatellites(ctx.uiState, sky, bars, sats));

  const systems = Object.entries(gps.systems || {});
  const satCard = card("Satelliten", { help: "skyplot", sub: "Ausgefüllte Satelliten nutzt der Empfänger. Fehlt eine ganze Himmelsrichtung, verdeckt dort etwas die Sicht." },
    el("p", { class: "chart-verdict", text: skyVerdict(gps) }),
    el("div", { class: "sky-layout" }, el("div", {}, sky, satLegend(sats)),
      el("div", {}, el("h3", { class: "mini-head" }, "Signalstärke je Satellit ", infoButton("snr", "Signalstärke")), bars,
        systems.length ? el("table", { class: "mini-table" },
          el("thead", {}, el("tr", {}, el("th", {}, "System ", infoButton("gnss", "Systeme")), el("th", { class: "num", text: "sichtbar" }), el("th", { class: "num", text: "genutzt" }))),
          el("tbody", {}, systems.map(([name, v]) => el("tr", {}, el("td", { text: name }), el("td", { class: "num", text: v.seen }), el("td", { class: "num", text: v.used }))))) : null)));

  const satSeries = [
    { id: "gps-used", label: "genutzt", points: history.map((s) => [s.t, s.gps?.used ?? null]) },
    { id: "gps-seen", label: "sichtbar", points: history.map((s) => [s.t, s.gps?.seen ?? null]) },
  ];
  // Leer → „sammelt seit …“; gleichbleibende Zahl → eine Zeile mit Knopf „Diagramm zeigen“.
  const satHistory = chartCard(ctx, {
    title: "Satelliten im Verlauf", help: "satellites", key: "gps-sats", series: satSeries,
    sub: "Fällt die Zahl regelmäßig ab, verdeckt zeitweise etwas die Sicht.",
    format: (v) => `${fmtNumber(v, 0)} Satelliten`, since: history.length ? history[0].t : null,
    zone: ctx.status.system?.tz_name || isNum(ctx.status.system?.utc_offset) ? ctx.status.system : null,
    draw: (host) => lineChart(host, {
      series: satSeries, format: (v) => fmtNumber(v, 0), axisFormat: (v, step) => fmtNumber(v, step < 1 ? 1 : 0), height: 180, min: 0, minSpan: 12,
      range: ctx.range, end: ctx.status.system?.time, ariaLabel: "Satelliten genutzt und sichtbar",
    }),
  });

  const facts = card("Empfänger", { help: "gps" }, kv([
    ["Gerät", `${gps.device || "–"}${gps.driver ? ` (${gps.driver})` : ""}`, "gps_device"],
    ["Baudrate", gps.baud ?? "automatisch", "gps_baud"],
    ["gpsd", gps.gpsd_release || "–", "gpsd_version"],
    ["GPS-Zeit", fmtIsoUtc(gps.time), "gps_time"],
    ["Zeitfehler laut Empfänger", isNum(gps.time_error) ? fmtSeconds(gps.time_error) : "–", "time_error"],
    ["Schaltsekunden (GPS−UTC)", gps.leapseconds ?? "–", "gps_leapseconds"],
    isNum(gps.lat) ? ["Position", `${fmtNumber(gps.lat, 5)}; ${fmtNumber(gps.lon, 5)}${isNum(gps.alt) ? ` · ${fmtNumber(gps.alt, 0)} m` : ""}`, "gps_position"] : null,
  ]));

  // Läuft der Empfänger, steht oben, was er gerade sieht. Sonst zuerst, was mit ihm los ist.
  const receiver = receiverCard(ctx, report);
  const first = !gps.running || !gps.has_fix;
  return [
    first ? receiver : null,
    tiles,
    satCard,
    satHistory,
    el("div", { class: "grid-2" }, receptionCard(ctx), roleCard(ctx)),
    gnssCard(ctx),
    el("div", { class: "grid-2" }, chronyCard, facts),
    first ? null : receiver,
    calibrationCard(ctx, gpsSource),
    antennaCard(ctx),
    netGpsCard(ctx),
    card("Was bringt GPS hier?", { class: "explain", help: "gps_value" }, el("p", {}, rich(
      "Ohne PPS ist GPS auf Millisekunden genau, etwa wie NTP über gutes Festnetz. "
      + "Der Vorteil ist die **Unabhängigkeit**: Die Zeit stimmt auch ohne Internet, und falsche Internetzeit fällt auf. "
      + "Bei **Mobilfunk und Starlink** ist GPS deutlich besser als NTP. Genauer wird es erst mit **PPS-Signal**.")),
    ),
  ];
}
