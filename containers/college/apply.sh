#!/bin/bash
umask 022
set -euo pipefail
cd /opt/firmament
exec 9>deploy.lock
flock -n 9
rev=${1:?revision}
[[ $rev == initial || $rev =~ ^[0-9a-f]{40}$ ]]
export RELEASE_DIR=$PWD/releases/$rev
files=(-f compose.yml)
if [[ -f public.enabled ]]; then
  files+=(-f public.yml)
elif [[ -f lan.yml ]]; then
  files+=(-f lan.yml)
  test -s lan-ca.crt
  grep -q '^SITE=https://' site.env
fi
dc() { docker compose -p firmament --env-file site.env "${files[@]}" "$@"; }
if [[ ! -f $RELEASE_DIR/.built ]]; then
  mkdir -p "$RELEASE_DIR/dist"
  chown 1000:1000 "$RELEASE_DIR/dist"
  docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges --memory 6g --cpus 4 \
    -v "$RELEASE_DIR/frontend:/input:ro" -v "$RELEASE_DIR/dist:/output" \
    firmament-node:jsdom27 sh -ec '
      mkdir /tmp/ui; cd /tmp/ui; cp -R /input/. .; ln -s /app/node_modules node_modules
      npm run build; cp -R dist/. /output/'
  test -s "$RELEASE_DIR/dist/index.html"
  touch "$RELEASE_DIR/.built"
fi
# Existing deployments must fence the running backend before replacing any
# service. No marker is created for the first initialization (no live site).
if [[ -f current ]]; then
  owner=$(python3 -c 'import uuid; print(uuid.uuid4().hex)')
  if dc exec -T backend python -m astroagent.deployment_gate begin "$owner"; then
    :
  else
    result=$?
    echo "Update deferred or admission unavailable; running deployment is unchanged." >&2
    exit "$result"
  fi
  admission_verified=0
  release_admission() {
    local result=$?
    trap - EXIT
    if [[ $admission_verified != 1 ]]; then
      echo "Deployment admission remains fenced pending verified recovery (owner=$owner)." >&2
      exit 1
    fi
    if ! dc exec -T backend python -m astroagent.deployment_gate end "$owner"; then
      echo "Deployment admission requires operator cleanup" >&2
      exit 1
    fi
    exit "$result"
  }
  trap release_admission EXIT
fi
dc up -d --no-build --wait --wait-timeout 120 postgres
sql() { dc exec -T postgres psql -U postgres -d astroagent_dev -AtX -v ON_ERROR_STOP=1 -c "$1"; }
if [[ $(sql "select to_regclass('public.auth_meta') is null") == t ]]; then
  [[ $rev == initial && $(sql "select count(*) from pg_tables where schemaname not in ('pg_catalog','information_schema')") == 0 ]]
  dc run --rm -T --no-deps backend -m astroagent.identity_cli initialize
fi
start_site() {
  if [[ -f lan.yml && ! -f public.enabled ]]; then
    local site
    site=$(sed -n 's/^SITE=//p' site.env)
    dc up --no-build --no-deps -d --wait --wait-timeout 160 backend frontend || return 1
    for i in {1..25}; do
      if wget --timeout=4 --tries=1 --ca-certificate=lan-ca.crt -qO /dev/null "$site/login" &&
         wget --timeout=4 --tries=1 --ca-certificate=lan-ca.crt -qO /dev/null "$site/api/v1/auth/csrf"; then
        return 0
      fi
      sleep 2
    done
    return 1
  fi
  dc up --no-build -d --wait --wait-timeout 160 backend frontend ingress latex-compiler || return 1
  if [[ -f public.enabled ]]; then
    python3 - <<'PYTHON'
import pathlib,ssl,http.client,time
host=next(s.split("=",1)[1] for s in pathlib.Path("site.env").read_text().splitlines() if s.startswith("PUBLIC_HOST="))
for _ in range(45):
    try:
        for path in ("/login","/api/v1/auth/csrf"):
            c=http.client.HTTPSConnection("127.0.0.1",timeout=5)
            c.sock=ssl.create_default_context().wrap_socket(c._create_connection(("127.0.0.1",443),5),server_hostname=host)
            c.request("GET",path,headers={"Host":host})
            if c.getresponse().status!=200: raise ValueError(path)
            c.close()
        break
    except (OSError,ValueError,http.client.HTTPException):
        time.sleep(3)
else: raise SystemExit(1)
PYTHON
    return $?
  fi
  for i in {1..25}; do
    if wget -qO /dev/null http://127.0.0.1:15173/login && wget -qO /dev/null http://127.0.0.1:15173/api/v1/auth/csrf; then return 0; fi
    sleep 2
  done
  return 1
}
if ! start_site; then
  dc logs --tail 12 backend frontend ingress
  if [[ -f current ]]; then
    RELEASE_DIR=$PWD/releases/$(cat current)
    if start_site; then admission_verified=1; fi
  fi
  exit 1
fi
admission_verified=1
echo "$rev" >current.new
mv current.new current
dc ps

