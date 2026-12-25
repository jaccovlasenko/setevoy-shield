#!/usr/bin/env bash
# SETEVOY SHIELD installer. Run on a Raspberry Pi that already has Pi-hole v6:  sudo ./install.sh
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run me with sudo."; exit 1; }
command -v pihole-FTL >/dev/null || { echo "Install Pi-hole v6 first: https://pi-hole.net"; exit 1; }
cd "$(dirname "$(readlink -f "$0")")"
APP=/opt/setevoy-shield
UA="setevoy-shield-installer/1.0"

echo ">> packages"
apt-get update -q
apt-get install -y -q unbound python3-pil fonts-dejavu-core curl

echo ">> unbound: your own recursive resolver"
cat > /etc/unbound/unbound.conf.d/pi-hole.conf <<'CONF'
server:
    verbosity: 0
    interface: 127.0.0.1
    port: 5335
    do-ip4: yes
    do-udp: yes
    do-tcp: yes
    do-ip6: no
    harden-glue: yes
    harden-dnssec-stripped: yes
    use-caps-for-id: no
    edns-buffer-size: 1232
    prefetch: yes
    num-threads: 1
    so-rcvbuf: 1m
    serve-expired: yes
    serve-expired-ttl: 86400
    serve-expired-client-timeout: 1800
    msg-cache-size: 32m
    rrset-cache-size: 64m
    private-address: 192.168.0.0/16
    private-address: 169.254.0.0/16
    private-address: 172.16.0.0/12
    private-address: 10.0.0.0/8
    private-address: fd00::/8
    private-address: fe80::/10
CONF
systemctl disable --now unbound-resolvconf.service 2>/dev/null || true
unbound-checkconf
systemctl restart unbound
pihole-FTL --config dns.upstreams '["127.0.0.1#5335"]'
pihole-FTL --config dns.queryLogging true

echo ">> blocklists"
[ -f /etc/pihole/gravity.db.before-setevoy ] || cp /etc/pihole/gravity.db /etc/pihole/gravity.db.before-setevoy
for url in \
  https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts \
  https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/pro.txt \
  https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/tif.medium.txt; do
  pihole-FTL sqlite3 /etc/pihole/gravity.db "insert or ignore into adlist (address,enabled,comment,type) values ('$url',1,'setevoy-shield',0)"
done
pihole -g

echo ">> dashboard"
install -d "$APP"
install -m 755 shield.py data.py "$APP/"
# public domain artwork, fetched from Wikimedia Commons
curl -fsSL -A "$UA" -o "$APP/marx.jpg" https://upload.wikimedia.org/wikipedia/commons/d/d4/Karl_Marx_001.jpg
curl -fsSL -A "$UA" -o "$APP/emblem.png" https://thumb.wikimedia.org/wikipedia/commons/thumb/7/7e/Hammer_and_sickle.svg/960px-Hammer_and_sickle.svg.png
install -m 644 setevoy-shield.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable setevoy-shield
systemctl restart setevoy-shield

echo
echo "Done. The TV shows the boot screen for about two minutes while the tube warms up."
echo "Now point your router's DNS (IPv4 and IPv6) at this Pi."
