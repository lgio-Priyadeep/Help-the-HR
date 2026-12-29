#!/usr/bin/env bash
# All SQL runs in a private, throwaway pg16 instance.
set -euo pipefail
cd "$(dirname "$0")/.."
# Exact legacy inputs from 02e7f3b, including in shallow and archive checkouts.
sha256sum -c - <<'CHECKS'
91bf2888e962ebad295827e9a517f5ad1ca0454dbe1525d504aa3680b874bc3e  db/001_foundation.sql
59e9b1855985ad4ccd9a0cb5d907b5d61792321037bd5c808f7ba4cc550bf474  db/002_policy.sql
3baa77937415754d1f6a96e21fd6c43d1965c729aec99eaa5db5aac912e19f3e  db/003_ticket.sql
0561a1420def7a7ceb9ef7c61981158c9fd077e0851243275c8fb677ee78a949  db/seed.sql
18fbb8f10f79325c355d9730ba486f8fccc960cbcdb2cbc511badab61351af87  db/004_workflow.sql
6d773b0e69a4d804efc72adbfb6ecc1e170dc3b5fad4c62a63b5f8ce3fb52b86  db/005_management.sql
32dd89deb8a8edda38dead8d3bd76125d06c1f33b710a635f83a6fc0466a95dc  db/006_staff_queue.sql
906805defdff3c9cfda623d1f312ce2e219d77ca49604017d80fe5812c2c248c  db/007_leave.sql
85095d1c414931eda1a830002c774282f2140b88bb6faf1930d6fec3836ab8e6  db/008_lifecycle.sql
CHECKS
cid=$(docker run --rm -d --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg16)
trap 'docker stop -t 2 "$cid" >/dev/null' EXIT
for i in {1..60}; do
  if docker exec "$cid" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi
  sleep 1
done
sql() { docker exec -i -e PGOPTIONS=-cclient_min_messages=warning "$cid" psql -XqAt -v ON_ERROR_STOP=1 -U postgres -d "$@"; }
{
 echo 'CREATE ROLE lifecycle_worker; BEGIN;'
echo 'CREATE EXTENSION vector; CREATE ROLE policy_reader; CREATE ROLE leave_reader; CREATE ROLE ticket_writer; CREATE ROLE workflow_writer; CREATE ROLE migrator; GRANT CREATE ON SCHEMA public TO migrator; SET ROLE migrator;'
cat db/{001_foundation,002_policy,003_ticket,seed,004_workflow,005_management,006_staff_queue}.sql
cat <<'SQL'
INSERT INTO employee VALUES ('E900'),('E901'),('E902');
INSERT INTO staff_account(employee_id,key_digest,is_hr) VALUES ('E900','admin',true);
INSERT INTO staff_account(employee_id,key_digest,manager) VALUES ('E901','staff','E900'),('E902','missing','E900');
INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days)
VALUES ('E901',2020,20.25,3.25), ('E900',2020,0,0);
INSERT INTO leave_request(id,employee_id,manager,starts,ends,days,state,decided)
VALUES (gen_random_uuid(),'E901','E900','2020-01-01','2020-01-01',1,'approved',now()),
(gen_random_uuid(),'E901','E900','2020-01-02','2020-01-02',1,'pending',null);
INSERT INTO staff_notice(recipient,message,seen) VALUES ('E901','test',true);
INSERT INTO staff_audit(actor,subject,message) VALUES ('E900','E901','fixture');
INSERT INTO ticket_intent(offer,operation,owner_session,actor,topic,destination,title,receipt,expires,state,generation)
VALUES ('offer',gen_random_uuid(),'session','E901','vpn','mock','title','receipt',now(),'success',1);
INSERT INTO mock_ticket(operation,reference,title) SELECT operation,'mock','title' FROM ticket_intent;
SQL
 cat db/007_leave.sql
 cat db/008_lifecycle.sql
 echo "COMMIT;"
} | sql postgres
docker exec "$cid" createdb -U postgres restored
docker exec "$cid" pg_dump -U postgres postgres | sql restored >/dev/null
snapshot() {
 sql "$1" <<'SQL'
SELECT format('SELECT %L,jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)) FROM %I t;',tablename,tablename)
 FROM pg_tables WHERE schemaname='public' AND tablename NOT LIKE 'attendance%' ORDER BY tablename \gexec
SQL
}
test "$(snapshot postgres)" = "$(snapshot restored)"

upgrade() {
  { echo "BEGIN; SET ROLE migrator; SELECT pg_advisory_xact_lock(4102,0); SELECT pg_advisory_xact_lock(4101,0); SET LOCAL helpdesk.attendance='on';"
    cat db/{001_foundation,002_policy,003_ticket,seed,004_workflow,005_management,006_staff_queue,007_leave,008_lifecycle,009_attendance}.sql
    echo "$1"
    echo 'COMMIT;'
  } | sql restored
}
before=$(snapshot postgres)
if upgrade "SELECT 1/0;" 2>/dev/null; then exit 1; fi
test "$(sql restored -c "SELECT to_regclass('attendance_event') IS NULL")" = t
test "$(snapshot restored)" = "$before"
upgrade ""
stamp=$(sql restored -c "SELECT installed FROM attendance_install")
test "$(sql restored -c 'SELECT attendance_ready()')" = t
sql restored -c "SET ROLE workflow_writer; INSERT INTO attendance_event(subject,service_day,half,actor,operation,fingerprint,command,accepted) VALUES ('E901',current_date,'AM','E900',gen_random_uuid(),'fixture','record',true)"
event=$(sql restored -c 'SELECT to_jsonb(e) FROM attendance_event e')
upgrade ""
test "$(sql restored -c 'SELECT installed FROM attendance_install')" = "$stamp"
test "$(sql restored -c 'SELECT to_jsonb(e) FROM attendance_event e')" = "$event"
test "$(snapshot restored)" = "$before"
if sql restored -c 'SET ROLE workflow_writer; DELETE FROM attendance_event' 2>/dev/null; then exit 1; fi
sql restored -c "GRANT SELECT ON attendance_event TO leave_reader"
if upgrade "" 2>/dev/null; then exit 1; fi
sql restored -c "REVOKE SELECT ON attendance_event FROM leave_reader"
docker exec "$cid" createdb -U postgres recovered
docker exec "$cid" pg_dump -U postgres restored | sql recovered >/dev/null
test "$(snapshot recovered)" = "$before"
test "$(sql recovered -c 'SELECT to_jsonb(e) FROM attendance_event e')" = "$event"
test "$(sql recovered -c 'SELECT attendance_ready()')" = t
sql recovered -c 'ALTER TABLE attendance_event DROP CONSTRAINT attendance_event_actor_operation_key'
test "$(sql recovered -c 'SELECT attendance_ready()')" = f
sql recovered -c 'ALTER TABLE attendance_event ADD UNIQUE(actor,operation)'
test "$(sql recovered -c 'SELECT attendance_ready()')" = t
sql restored -c 'ALTER TABLE attendance_event DROP CONSTRAINT attendance_event_actor_operation_key'
if result=$(upgrade "" 2>&1); then exit 1; fi
grep -q 'Missing attendance operation key' <<<"$result"
sql restored -c 'ALTER TABLE attendance_event ADD UNIQUE(actor,operation)'
sql recovered -c 'DROP INDEX attendance_latest'
test "$(sql recovered -c 'SELECT attendance_ready()')" = f
sql restored -c 'ALTER TABLE attendance_install DROP CONSTRAINT attendance_install_version_check; UPDATE attendance_install SET version=7'
if upgrade "" 2>/dev/null; then exit 1; fi
test "$(sql restored -c 'SELECT attendance_ready()')" = f
sql restored -c "DELETE FROM attendance_install"
if upgrade "" 2>/dev/null; then exit 1; fi
test "$(sql restored -c 'SELECT attendance_ready()')" = f
echo "PASS Phase 5 restore, injected rollback, attendance replay, privilege violations and recovery"
