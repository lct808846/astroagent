set -eu
if [[ -e /opt/firmament-live ]]; then
  echo "Existing image-based research institute instance; legacy updater refused." >&2
  exit 1
fi
test -s /opt/firmament/current
install -m644 college/{poll.py,apply.sh,public.yml} containers/gcp/Caddyfile /opt/firmament/
install -m644 college/firmament-update.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now firmament-update.timer
systemctl start firmament-update.service
systemctl is-active firmament-update.timer
