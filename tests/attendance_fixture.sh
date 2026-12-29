#!/usr/bin/env bash
# Separate build and database. Never install a controllable clock in a normal deployment.
set -euo pipefail
cd "$(dirname "$0")/.."
source_dir=$PWD
project=$(mktemp -d)
cd "$project"
cp -r "$source_dir"/{app,db,tests,policies,mcp_server,_tools,Dockerfile,.dockerignore,.env.example,requirements.txt,docker-compose.yml} .
python3 -I _tools/init_demo.py --local --port "${ATTENDANCE_TEST_PORT:-18632}"
python3 - <<'PY'
from pathlib import Path
for folder in ("app","db"):
    for path in Path(folder).glob("*"):
        if path.suffix not in (".sql",".py"):
            continue
        text = path.read_text().replace("clock_timestamp()", "public.attendance_clock()")
        if path.name in ("workflow.py","lifecycle.py"):
            text = text.replace("int(time.time())", 'int(db.execute("SELECT extract(epoch FROM public.attendance_clock()) AS stamp").fetchone()["stamp"])')
        path.write_text(text)
path = Path("tests/fixture_account.py")
path.write_text(path.read_text().replace("now()", "public.attendance_clock()"))
path = Path("db/001_foundation.sql")
path.write_text("""
CREATE TABLE IF NOT EXISTS attendance_fixture(instant timestamptz NOT NULL);
INSERT INTO attendance_fixture SELECT '2030-01-06 00:00:00+00' WHERE NOT EXISTS(TABLE attendance_fixture);
CREATE OR REPLACE FUNCTION public.attendance_clock() RETURNS timestamptz
 LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS
 'SELECT instant FROM public.attendance_fixture';
""" + path.read_text())
PY
cleanup() {
    docker compose down -v --rmi local
    cd "$source_dir"
    rm -rf -- "$project"
}
trap cleanup EXIT
docker compose up -d --build --wait --wait-timeout 150 app
run() { docker compose run --rm -T --no-deps -e DISPOSABLE=yes migrate python -m tests.attendance_live "$@"; }
run
if [[ "${1:-}" == "--browser" ]]; then
    NODE_PATH="$source_dir/node_modules${NODE_PATH:+:$NODE_PATH}" node tests/browser_attendance.cjs "http://127.0.0.1:${ATTENDANCE_TEST_PORT:-18632}" --disposable
fi
snapshot() {
    docker compose exec -T db psql -U postgres -d helpdesk -XqAt -c "SELECT jsonb_agg(to_jsonb(e) ORDER BY id) FROM attendance_event e"
}
before=$(snapshot)
for i in 1 2; do
    docker compose stop app
    docker compose up -d --wait app
    test "$(snapshot)" = "$before"
done
echo 'PASS two restarts and exact attendance history'
