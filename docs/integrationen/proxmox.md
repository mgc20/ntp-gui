# ntp-gui in Proxmox

**Nimm eine VM, keinen LXC.** Ein LXC teilt sich die Uhr mit dem Proxmox-Host. ntp-gui dürfte sie dort nicht stellen oder würde an der
Uhr des Hosts drehen. Eine VM hat ihre eigene.

Du brauchst Proxmox 7.2 oder neuer. Die Befehle haben wir noch nicht auf einem echten Proxmox-Host getestet.

## Vorlage anlegen

Das machst du einmal. Aus der Vorlage entstehen danach beliebig viele VMs, auch für andere Zwecke. Füg den Block auf dem Proxmox-Host
ein (Knoten → **Shell**). Heißt dein Speicher nicht `local-lvm`, ändere die erste Zeile.

**Debian 13:**

```bash
STORAGE=local-lvm
ID=$(pvesh get /cluster/nextid)
IMG=/var/lib/vz/template/debian-13-generic-amd64.qcow2
wget -O "$IMG" https://cloud.debian.org/images/cloud/trixie/latest/debian-13-generic-amd64.qcow2 &&
qm create "$ID" --name debian-13-vorlage --memory 1024 --cores 1 --cpu host --ostype l26 \
  --net0 virtio,bridge=vmbr0 --scsihw virtio-scsi-single \
  --scsi0 "$STORAGE:0,import-from=$IMG" --ide2 "$STORAGE:cloudinit" \
  --boot order=scsi0 --serial0 socket --vga serial0 \
  --ciuser debian --ipconfig0 ip=dhcp &&
qm disk resize "$ID" scsi0 10G &&
qm template "$ID" &&
echo "Fertig: Vorlage $ID"
```

**Ubuntu 26.04:** Ändere drei Dinge: die Adresse in `https://cloud-images.ubuntu.com/resolute/current/resolute-server-cloudimg-amd64.img`,
den Dateinamen in `ubuntu-26.04-amd64.qcow2` und den Benutzer in `ubuntu`. Den Namen der Vorlage wählst du frei.

Nimm bei Debian die Variante `generic`. In `genericcloud` fehlen Treiber für USB.

## VM aus der Vorlage

1. Rechtsklick auf die Vorlage → **Klonen** → Modus **Vollständiger Klon**, Name zum Beispiel `ntp-gui`.
2. Neue VM → **Cloud-Init**: Passwort setzen, für SSH auch deinen Schlüssel.
3. Neue VM → **Optionen** → **Beim Booten starten** einschalten.
4. Starten und in der **Konsole** als `debian` oder `ubuntu` anmelden.

Oder im Terminal des Hosts, mit der Nummer deiner Vorlage statt `9000`:

```bash
NEU=$(pvesh get /cluster/nextid) && qm clone 9000 "$NEU" --name ntp-gui --full && qm set "$NEU" --onboot 1
```

## ntp-gui installieren

In der VM:

```bash
curl -fsSLO https://raw.githubusercontent.com/mgc20/ntp-gui/main/scripts/install.sh && sudo bash install.sh
```

Das Skript installiert Docker und ntp-gui und schaltet den Zeitdienst der VM aus. Steckt schon ein USB-GPS, fragt es, ob du es nutzen willst.
Am Ende nennt es die Adresse des Dashboards.

## USB-GPS durchreichen

1. Empfänger am Proxmox-Rechner einstecken.
2. VM → **Hardware** → **Hinzufügen** → **USB-Gerät** → **USB-Hersteller-/Geräte-ID verwenden** und den Empfänger wählen.
3. VM herunterfahren und neu starten. Ein Neustart von innen reicht nicht.
4. In der VM: `sudo bash install.sh --gps`. Das geht auch, wenn ntp-gui schon läuft. Fehlt unter Ubuntu der USB-Treiber, installiert ihn das
   Skript.

Wieder abschalten: `sudo bash install.sh --ohne-gps`. Steckt der Empfänger einmal nicht, startet ntp-gui trotzdem.

Mit durchgereichtem USB lässt sich die VM nicht im laufenden Betrieb auf einen anderen Knoten verschieben.

Steht der Server dort, wo es keinen GPS-Empfang gibt, nimm stattdessen [GPS im Netz](gps-im-netz.md).

## Gut zu wissen

- **Pausieren und Snapshots mit RAM** halten die Uhr der VM an. Danach braucht ntp-gui kurz, bis die Zeit wieder stimmt.
- **PTP** mit Hardware-Zeitstempeln geht nur mit einer durchgereichten Netzwerkkarte.
