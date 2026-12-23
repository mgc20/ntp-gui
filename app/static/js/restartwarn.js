// Rückfrage vor einem Neustart der Zeitdienste: Ein Freilauf-Test bricht dabei ab, oder kein anderer eigener Server
// meldet sich gerade als bereit (status.restart_alone, nur mit Eintrag unter „Meine Server“). Sie warnt nur, sie
// verhindert nichts.
import { t } from "./i18n.js";

/** Zusatz „kein anderer Server bereit“ für eine Rückfrage, sonst "". */
export function aloneNote(ctx) {
  return ctx?.status?.restart_alone === true ? ` ${t("restart.alone")}` : "";
}

/** true = weiter. Fragt nur, wenn ein Grund vorliegt. holdoverText: ganze Frage beim Freilauf-Test. */
export function confirmRestart(ctx, holdoverText = t("setup.holdover_confirm")) {
  const alone = aloneNote(ctx).trim();
  if (ctx?.status?.holdover_active) return window.confirm(alone ? `${alone} ${holdoverText}` : holdoverText);
  return !alone || window.confirm(`${alone} ${t("restart.ask")}`);
}
