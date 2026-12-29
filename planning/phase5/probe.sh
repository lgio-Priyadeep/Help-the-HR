#!/usr/bin/env bash
# Phase 4 only. Temporary tables model proposed invariants, never install application DDL.
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(git branch --show-current)" = reliability
cid=$(docker run -d --rm --pull=never --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg16)
trap 'docker stop -t 2 "$cid" >/dev/null' EXIT
for i in {1..60}; do
  if docker exec "$cid" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi
  sleep 1
done
phase4_sql() {
  echo 'BEGIN; SET LOCAL client_min_messages=warning; SELECT pg_advisory_xact_lock(4102,0);'
  cat db/{001_foundation,002_policy,003_ticket,seed,004_workflow,005_management,006_staff_queue,007_leave}.sql
  echo 'COMMIT;'
}
{
  echo 'CREATE EXTENSION vector; CREATE ROLE policy_reader; CREATE ROLE leave_reader; CREATE ROLE workflow_writer; CREATE ROLE ticket_writer; CREATE ROLE migrator; REVOKE CREATE ON SCHEMA public FROM PUBLIC; GRANT CREATE ON SCHEMA public TO migrator; SET ROLE migrator;'
  phase4_sql
  cat <<'SQL'
INSERT INTO employee VALUES ('E901'),('E902'),('E903');
INSERT INTO staff_account(employee_id,key_digest,is_hr) VALUES ('E901','one',true),('E902','two',false);
INSERT INTO staff_account(employee_id,key_digest,manager) VALUES ('E903','three','E902');
INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days) VALUES ('E903',2030,20.25,3.25);
INSERT INTO leave_case(id,employee_id,category,state,proposal,deadline)
 VALUES(gen_random_uuid(),'E903','annual','pending','{"route":["E902","E901"]}',current_date+1);
CREATE TEMP TABLE original AS SELECT * FROM staff_account;
CREATE TEMP TABLE original_balance AS TABLE leave_balance;
CREATE TEMP TABLE original_versions AS TABLE leave_version;
-- Counterexamples against the real baseline.
DO $$
BEGIN
 BEGIN
  INSERT INTO leave_install VALUES(5,current_date);
  RAISE EXCEPTION 'expected version check';
 EXCEPTION WHEN check_violation THEN RAISE NOTICE 'leave_install accepts only 4'; END;
 BEGIN
  DELETE FROM staff_account WHERE employee_id='E902';
  RAISE EXCEPTION 'expected reporting FK';
 EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'manager deletion blocked'; END;
 BEGIN
  DELETE FROM staff_account WHERE employee_id='E903';
  RAISE EXCEPTION 'expected leave FK';
 EXCEPTION WHEN foreign_key_violation THEN RAISE NOTICE 'case owner deletion blocked'; END;
 IF EXISTS(SELECT FROM leave_wallet WHERE employee_id='E903') THEN RAISE EXCEPTION 'unexpected automatic wallets'; END IF;
 IF (SELECT count(*) FROM leave_case WHERE proposal->'route' ? 'E901')<>1
 OR EXISTS(SELECT FROM staff_account WHERE manager='E901') THEN RAISE EXCEPTION 'bad fixture'; END IF;
 RAISE NOTICE 'second reviewer has pending work but zero reports';
END $$;
SQL
  phase4_sql
  cat <<'SQL'
DO $$
BEGIN
 IF EXISTS ((TABLE original EXCEPT ALL TABLE staff_account) UNION ALL (TABLE staff_account EXCEPT ALL TABLE original))
 OR EXISTS ((TABLE original_balance EXCEPT ALL TABLE leave_balance) UNION ALL (TABLE leave_balance EXCEPT ALL TABLE original_balance))
 OR EXISTS ((TABLE original_versions EXCEPT ALL TABLE leave_version) UNION ALL (TABLE leave_version EXCEPT ALL TABLE original_versions))
 OR EXISTS(SELECT FROM leave_wallet WHERE employee_id='E903')
 OR (SELECT count(*) FROM leave_version)<>1 THEN RAISE EXCEPTION 'replay drift'; END IF;
 IF has_column_privilege('workflow_writer','staff_account','key_digest','UPDATE')
 OR NOT has_column_privilege('workflow_writer','staff_account','key_digest','SELECT')
 OR has_table_privilege('ticket_writer','staff_account','SELECT')
 OR has_table_privilege('workflow_writer','staff_account','INSERT')
 OR has_column_privilege('workflow_writer','leave_request','state','UPDATE')
 THEN RAISE EXCEPTION 'role grants changed'; END IF;
 RAISE NOTICE 'replay preserves accounts, balances and versions, does not initialize new wallets; roles checked';
END $$;
BEGIN;
CREATE TEMP TABLE people AS SELECT employee_id, 'active'::text AS status FROM staff_account WITH NO DATA;
ALTER TABLE people ADD PRIMARY KEY(employee_id);
INSERT INTO people(employee_id,status) SELECT employee_id,'active' FROM staff_account ON CONFLICT DO NOTHING;
UPDATE people SET status='blocked' WHERE employee_id='E902';
INSERT INTO people(employee_id,status) SELECT employee_id,'active' FROM staff_account ON CONFLICT DO NOTHING;
CREATE TEMP TABLE custody(tag text, holder text REFERENCES people, returned date);
CREATE UNIQUE INDEX ON custody(tag) WHERE returned IS NULL;
INSERT INTO custody VALUES ('A','E903',NULL);
CREATE TEMP TABLE due(task int, revision int, milestone text, PRIMARY KEY(task,revision,milestone));
INSERT INTO due VALUES (1,1,'due'),(1,1,'due'),(1,2,'due') ON CONFLICT DO NOTHING;
DO $$
BEGIN
 IF (SELECT count(*) FROM people)<>3 OR (SELECT status FROM people WHERE employee_id='E902') IS DISTINCT FROM 'blocked'
 OR EXISTS(SELECT FROM people WHERE employee_id IN ('E102','E103')) OR (SELECT count(*) FROM due)<>2
 THEN RAISE EXCEPTION 'import or reminder drift'; END IF;
 BEGIN
  INSERT INTO custody VALUES ('A','E901',NULL);
  RAISE EXCEPTION 'double checkout';
 EXCEPTION WHEN unique_violation THEN NULL; END;
 UPDATE custody SET returned=current_date WHERE tag='A';
 INSERT INTO custody VALUES ('A','E901',NULL);
 IF (SELECT count(*) FROM custody)<>2 THEN RAISE EXCEPTION 'lost history'; END IF;
END $$;
ROLLBACK;
-- Model a restricted installation followed by workflow-disabled startup.
SET client_min_messages=warning;
REVOKE SELECT ON leave_balance FROM leave_reader;
DO $$ BEGIN IF has_table_privilege('leave_reader','leave_balance','SELECT') THEN RAISE EXCEPTION 'revoke failed'; END IF; END $$;
SQL
  cat db/{001_foundation,002_policy,seed}.sql
  cat <<'SQL'
SET client_min_messages=notice;
DO $$ BEGIN
 IF NOT has_table_privilege('leave_reader','leave_balance','SELECT') THEN RAISE EXCEPTION 'foundation replay changed'; END IF;
 RAISE NOTICE 'workflow-disabled foundation replay restores direct balance access';
END $$;
DO $$ BEGIN IF to_regclass('pg_temp.people') IS NOT NULL THEN RAISE EXCEPTION 'rollback failed'; END IF; END $$;
SQL
} | docker exec -i "$cid" psql -Xq -v ON_ERROR_STOP=1 -U postgres >/dev/null
echo 'PASS Phase 4 baseline, replay, temporary import, custody, reminder and rollback probes'

# Two independent backends. Force an in-flight revocation and observe actual blocking.
sql_probe() {
  docker exec "$cid" psql -XqAt -v ON_ERROR_STOP=1 -U postgres -c "$1"
}
sql_probe 'CREATE TABLE synthetic_access(epoch int); INSERT INTO synthetic_access VALUES(1);'
for isolation in 'REPEATABLE READ' 'READ COMMITTED'; do
  sql_probe 'UPDATE synthetic_access SET epoch=1;'
  sql_probe "BEGIN; SELECT pg_advisory_xact_lock(4101,0); UPDATE synthetic_access SET epoch=2;
    DO \$\$ BEGIN FOR i IN 1..250 LOOP
      IF EXISTS(SELECT FROM pg_locks WHERE locktype='advisory' AND classid=4101 AND objid=0 AND NOT granted)
      THEN RETURN; END IF; PERFORM pg_sleep(0.02); END LOOP; RAISE EXCEPTION 'no blocked reader'; END \$\$; COMMIT;" >/dev/null &
  writer=$!
  for i in {1..50}; do
    if test "$(sql_probe "SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND classid=4101 AND granted")" = 1; then break; fi
    sleep 0.02
  done
  epoch=$(sql_probe "BEGIN ISOLATION LEVEL $isolation; SELECT pg_advisory_xact_lock_shared(4101,0); SELECT epoch FROM synthetic_access; COMMIT;")
  wait "$writer"
  expected=2
  if test "$isolation" = 'REPEATABLE READ'; then expected=1; fi
  test "${epoch##*$'\n'}" = "$expected"
  echo "PASS $isolation after waiting on advisory lock observed epoch $expected"
done

docker exec -i "$cid" psql -Xq -v ON_ERROR_STOP=1 -U postgres < planning/phase5/history.sql
# SQL feasibility only. Test that conflicting custody / event inserts cannot both win.
sql_probe "CREATE TABLE scratch_issue(tag text, holder text, closed bool DEFAULT false);
  CREATE UNIQUE INDEX ON scratch_issue(tag) WHERE NOT closed;
  CREATE TABLE scratch_effect(op int PRIMARY KEY, payload text);"
for who in left right; do
  sql_probe "BEGIN;
    INSERT INTO scratch_issue(tag,holder) SELECT i::text,'$who' FROM generate_series(1,50) i ON CONFLICT DO NOTHING;
    INSERT INTO scratch_effect SELECT i,'same' FROM generate_series(1,50) i ON CONFLICT DO NOTHING;
    COMMIT;" &
  if test "$who" = left; then first=$!; else second=$!; fi
done
wait "$first"
wait "$second"
test "$(sql_probe "SELECT count(DISTINCT tag),count(*) FROM scratch_issue WHERE NOT closed")" = '50|50'
test "$(sql_probe "SELECT count(*) FROM scratch_effect WHERE payload='same'")" = 50
echo 'PASS paired SQL insert batches retain one open holder and one effect per key'

source planning/phase5/matrix.sh

# Verify teardown rather than relying solely on process exit.
docker stop -t 2 "$cid" >/dev/null
trap - EXIT
for i in {1..50}; do
  remaining=$(docker ps -aq --no-trunc --filter "id=$cid")
  if test -z "$remaining"; then echo "PASS disposable container removed"; exit 0; fi
  sleep 0.1
done
echo "Container still visible after stop" >&2
exit 1
