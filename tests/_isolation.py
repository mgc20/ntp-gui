"""Testsuite vom Host trennen – vor jedem Import aus app/ laden.

Die App liest ihre Pfade beim Import aus der Umgebung (settings.DATA_DIR, server.RUN_DIR,
CHRONY_CONF …) und fällt sonst auf die echten Host-Pfade zurück: /var/lib/chrony/ntp-gui,
/run/ntp-gui, /etc/chrony/chrony.conf. Tests, die diese nicht selbst umlenken, lasen dann
eine settings.json des Hosts (GUI-Werte schlagen Umgebungswerte) oder legten als root eine
echte Datenbank an. Hier zeigen alle diese Pfade in ein eigenes, leeres Temp-Verzeichnis.

Bewusst gesetzt, nicht setdefault: Auch Werte aus der Shell des Entwicklers sollen nicht
mitspielen. Tests, die eigene Pfade brauchen, patchen sie wie bisher selbst.
"""

import atexit
import faulthandler
import os
import shutil
import tempfile

# Stürzt der Interpreter ab (Segfault in einer C-Erweiterung), soll der Testlauf wenigstens die
# Python-Stapel aller Threads zeigen statt nur „Segmentation fault“.
if not faulthandler.is_enabled():
    faulthandler.enable()

ROOT = tempfile.mkdtemp(prefix="ntpgui-tests-")
atexit.register(shutil.rmtree, ROOT, ignore_errors=True)

PATHS = {
    "NTPGUI_DATA_DIR": os.path.join(ROOT, "data"),
    "NTPGUI_RUN_DIR": os.path.join(ROOT, "run"),
    "CHRONY_CONF": os.path.join(ROOT, "etc", "chrony.conf"),       # fehlt absichtlich
    "PTP4L_CONF": os.path.join(ROOT, "etc", "ptp4l.conf"),         # fehlt absichtlich
    "NTPGUI_NTS_CERT_DIR": os.path.join(ROOT, "nts-certs"),
    "NTPGUI_NTS_CA_DIR": os.path.join(ROOT, "nts-ca"),
    "NTPGUI_CHRONYD": os.path.join(ROOT, "kein-chronyd"),          # Prüfung mit chronyd -p nur, wo ein Test sie will
}
os.environ.update(PATHS)
# Erlaubte Ziele ausgehender Verbindungen: immer der Standard, nicht ein Wert aus der Shell.
os.environ.pop("OUTBOUND_TARGETS", None)
# Verzeichnis für Anforderungen des Dashboards: wie ohne Supervisor gleich RUN_DIR.
os.environ.pop("NTPGUI_REQUEST_DIR", None)
