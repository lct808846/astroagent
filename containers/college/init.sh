set -eu
umask 022
test ! -e /opt/firmament
if [[ -e /opt/firmament-live ]]; then
  echo "Existing image-based research institute instance; legacy initialization refused." >&2
  exit 1
fi
install -d -m700 /opt/firmament
install -m644 college/compose.yml college/apply.sh containers/dev/10-database.sql scripts/dev_identity.py containers/frontend/ingress.mjs /opt/firmament/
mkdir -p /opt/firmament/releases/initial
cp -R src frontend /opt/firmament/releases/initial/
install -D -m644 containers/application/requirements-runtime.lock /opt/firmament/releases/initial/containers/application/requirements-runtime.lock
install -m644 pyproject.toml /opt/firmament/releases/initial/
mkdir -p /opt/firmament/baseline
cp --parents frontend/package*.json pyproject.toml containers/application/requirements-runtime.lock /opt/firmament/baseline/
cd /opt/firmament
python3 - <<'PY'
import secrets,base64,os
os.umask(0o077)
token=secrets.token_hex(32)
open('proxy_token','x').write(token)
os.chmod('proxy_token',0o444)
with open('site.env','x') as f:
 print('SITE=http://127.0.0.1:5173',file=f)
 print('PROXY_TOKEN='+token,file=f)
 print('AUTH_SECRET='+base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),file=f)
 for key in ('PG_PASS','DB_PASS'):print(key+'='+secrets.token_hex(32),file=f)
PY
bash apply.sh initial
