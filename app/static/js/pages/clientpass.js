// Gerätepass (1.5, Clients 3): #/clients/<adresse>/pass
// Eine druckbare Seite je Gerät – Browser-Druck, kein Export-Endpunkt. Alle Werte landen per
// el()/textContent im DOM. „Gefilterte Kopie“ holt eine Textfassung, die der Datenschutzfilter
// (egress) bereinigt hat – zum Weitergeben im Forum oder Ticket.
import { el, apiGet, fmtNumber, fmtDate, isNum, serverTime } from "../util.js";
import { card, infoButton, badge, kv, emptyState, toast, copyButton } from "../ui.js";
import { lineChart } from "../charts.js";
import { axisSeconds } from "../clockhistory.js";
import { fmtOffset, fmtInterval, clientHref, qualityBadge, fmtDrift, deviceAnswer, seenFacts } from "./clientdetail.js";

const ORIGIN = { erwartet: "erwartet (deine Angabe)", vermutet: "vermutlich", unbekannt: "unbekannt" };

let shareBusy = false;

async function loadShare(ctx, ip) {
  if (shareBusy) return;
  shareBusy = true;
  ctx.rerender();
  const shares = ctx.uiState.passShare || (ctx.uiState.passShare = {});
  try {
    shares[ip] = await apiGet(`/api/clients/pass?ip=${encodeURIComponent(ip)}&share=1`);
  } catch (error) {
    toast(`Keine Kopie: ${error.message}`, "crit");
  }
  shareBusy = false;
  ctx.rerender();
}

// Druck: Das Diagramm kennt nur die Breite und Farben von Fenster und Thema. Kurz vorher neu zeichnen, so breit wie auf
// A4 und hell – sonst stünden die Marker neben der Kurve und helle Linien auf weißem Papier.
const PAPER_WIDTH = 656;
let printChart = null;

function drawForPaper(on) {
  if (!printChart?.host.isConnected) return;
  const root = document.documentElement;
  const theme = root.dataset.theme;
  printChart.host.style.width = on ? `${PAPER_WIDTH}px` : "";
  if (on) root.dataset.theme = "light";
  printChart.draw();
  if (!on) return;
  if (theme === undefined) delete root.dataset.theme; else root.dataset.theme = theme;
}
globalThis.window?.addEventListener?.("beforeprint", () => drawForPaper(true));
globalThis.window?.addEventListener?.("afterprint", () => drawForPaper(false));

function recommendation(rec, placeholder, serverIp) {
  const code = serverIp ? String(rec.code).split(placeholder).join(serverIp) : String(rec.code);
  const pre = el("pre", { class: "code", text: code });
  return el("div", { class: "snippet" },
    el("div", { class: "snippet-head" }, el("strong", { text: rec.title }), copyButton(code, pre)), pre);
}

export function renderPass(ctx, ip, serverIp) {
  const url = `/api/clients/pass?ip=${encodeURIComponent(ip)}`;
  const data = ctx.data(`clientpass:${ip}`, url, 60);
  const back = el("p", { class: "client-back no-print" }, el("a", { href: clientHref(ip), text: "← Zurück zum Gerät" }));
  const failed = data === undefined ? ctx.dataError?.(`clientpass:${ip}`, url) : null;
  if (failed) {
    return [back, card("Steckbrief", { help: "client_pass" },
      emptyState(failed.status === 404 ? "Zu diesem Gerät gibt es keine Daten."
        : failed.status === 400 ? "Ungültige Adresse im Link." : `Nicht geladen: ${failed.message}`))];
  }
  if (data === undefined) return [back, emptyState("Lade Steckbrief …")];
  const entry = data.entry || {};
  const q = data.quality || {};
  const nts = data.nts || {};
  const week = data.week || {};
  const month = data.month || {};
  const title = data.name || data.address;
  const now = serverTime();
  const seen = seenFacts(data, now);
  const share = (ctx.uiState.passShare || {})[ip];

  const chartHost = el("div", { class: "chart-host" });
  const points = (data.series || []).filter((p) => isNum(p[1]));
  const draw = () => lineChart(chartHost, {
    key: `client-pass:${ip}`,
    series: [{ id: "offset", label: "Abweichung", color: "var(--accent)", points }],
    format: fmtOffset, axisFormat: axisSeconds, range: 604800, end: data.generated,
    ariaLabel: `Abweichung der Uhr von ${title} über 7 Tage`,
    emptyText: entry.measurable === false ? "Nicht messbar: Das Gerät schickt keine echte Uhrzeit" : "Noch keine Messwerte",
  });
  ctx.afterRender(draw);
  printChart = { host: chartHost, draw };

  const actions = el("div", { class: "button-row no-print" },
    el("button", { type: "button", class: "button primary", text: "Drucken", onclick: () => window.print() }),
    el("button", { type: "button", class: "button", disabled: shareBusy || null,
      text: shareBusy ? "Filtere …" : "Gefilterte Kopie", onclick: () => loadShare(ctx, ip) }),
    infoButton("client_pass_share", "Gefilterte Kopie"));
  const softwareText = `${data.software?.label || "unbekannt"} · ${ORIGIN[data.software?.origin] || "unbekannt"}`;
  const ntsText = !nts.server ? "NTS-Server hier ist aus"
    : nts.uses ? "nutzt NTS" : nts.can === true ? "nein – könnte es" : "nein";

  return [
    back,
    el("article", { class: "client-pass" },
      el("header", { class: "client-pass-head" },
        el("div", {},
          el("p", { class: "client-pass-kind", text: "Steckbrief" }),
          el("h1", { class: "client-title", text: title }),
          data.name ? el("span", { class: "mono client-sub", text: data.address }) : null),
        el("div", { class: "client-pass-meta" },
          qualityBadge(q),
          el("span", { class: "field-help", text: `Stand ${fmtDate(data.generated)}` })),
        actions),
      share ? card("Gefilterte Kopie", { help: "client_pass_share", class: "no-print",
        sub: "Diese Fassung kannst du weitergeben: Adressen und eigene Namen sind ersetzt, Notiz und MAC fehlen." },
      el("pre", { class: "code", text: share.text }),
      el("div", { class: "button-row" }, copyButton(share.text))) : null,
      deviceAnswer(ctx, data, seen, { actions: false }),
      el("div", { class: "grid-2" },
        card("Uhr", { help: "client_pass_values" }, kv([
          ["Abweichung jetzt", entry.measurable ? fmtOffset(entry.ewma) : "–", "client_offset"],
          ["Median (7 Tage)", fmtOffset(week.median), "client_pass_values"],
          ["P95 |Abweichung| (7 Tage)", isNum(week.p95) ? fmtOffset(week.p95).replace(/^\+/, "") : "–", "client_pass_values"],
          ["Median (30 Tage)", fmtOffset(month.median), "client_pass_values"],
          ["Gangabweichung", fmtDrift(q), "client_drift"],
          ["Uhrgüte", isNum(q.score) ? `${q.score}/100 – ${q.grade}` : (q.grade || "–"), "client_quality"],
          ["Messungen (7 Tage)", fmtNumber(week.n || 0), "client_pass_values"],
        ]),
        // Sonst steht der Satz schon oben in der Antwort.
        q.text && (seen.silent || seen.stale || !entry.measurable) ? el("p", { class: "field-help", text: q.text }) : null),
        card("Gerät", { help: "client_detail" }, kv([
          ["Name", data.name || "–", "client_meta"],
          ["Adresse", el("span", { class: "mono", text: data.address }), "client_address"],
          ["Gruppe", data.group ? `${data.group.name} (${data.group.network})` : "ohne Gruppe", "client_group"],
          ["Software", softwareText, "client_rule_expect"],
          ["NTP-Version", isNum(entry.version) ? String(entry.version) : "–", "client_version"],
          ["Typischer Abstand", fmtInterval(entry.interval), "client_typical_interval"],
          ["Zuerst gesehen", fmtDate(entry.first_seen), "client_seen"],
          ["Letzte Anfrage", isNum(entry.last_seen) && !seen.stale ? `${fmtDate(entry.last_seen)} (vor ${fmtInterval(Math.max(0, now - entry.last_seen))})`
            : isNum(data.chrony?.ntp_last_rx) ? `vor ${fmtInterval(Math.max(0, data.chrony.ntp_last_rx))} (laut chrony)` : "–", "client_seen"],
          ...(isNum(entry.last_seen) || !data.chrony ? [] : [["Anfragen (laut chrony)", fmtNumber(data.chrony.ntp_packets ?? 0), "client_packets"]]),
          ["Messbar", entry.state_text || "–", "client_measurable"],
          ["NTS", ntsText, "client_nts"],
        ]),
        data.note ? el("p", { class: "client-pass-note" }, el("strong", { text: "Notiz: " }), el("span", { text: data.note })) : null)),
      card("Abweichung – 7 Tage", { help: "client_offset_chart" }, chartHost),
      card("Empfehlung", { help: "client_pass",
        sub: serverIp ? null : "Die Adresse dieses Servers ist unbekannt. Setz sie für **<IP-des-Servers>** ein." },
      (data.recommendations || []).length
        ? el("div", { class: "snippets" }, data.recommendations.map((r) => recommendation(r, data.server_placeholder, serverIp)))
        : emptyState("Nichts zu tun: Die Uhr des Geräts geht gut.")),
      el("p", { class: "field-help client-pass-foot" },
        badge("lokal", "muted"), " Dieser Steckbrief bleibt auf diesem Server. Drucken oder als PDF speichern kannst du im Browser.")),
  ];
}
