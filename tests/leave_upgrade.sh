#!/usr/bin/env bash
# All SQL runs in a private, throwaway pg16 instance.
set -euo pipefail
cd "$(dirname "$0")/.."
base=41111e812c41d3bf36715065504b8da4955b6e9d336db9e47311daf628c273ae
cid=$(docker run --rm -d --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg16)
trap 'docker stop -t 2 "$cid" >/dev/null' EXIT
for i in {1..60}; do
  if docker exec "$cid" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi
  sleep 1
done
sql() { docker exec -i -e PGOPTIONS=-cclient_min_messages=warning "$cid" psql -XqAt -v ON_ERROR_STOP=1 -U postgres -d "$@"; }
{
echo 'CREATE EXTENSION vector; CREATE ROLE policy_reader; CREATE ROLE leave_reader; CREATE ROLE ticket_writer; CREATE ROLE workflow_writer; CREATE ROLE migrator; GRANT CREATE ON SCHEMA public TO migrator; SET ROLE migrator;'
for file in db/{001_foundation,002_policy,003_ticket,seed,004_workflow,005_management,006_staff_queue}.sql; do git show "$base:$file"; done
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
CREATE FUNCTION snapshot() RETURNS text LANGUAGE sql AS $$
 SELECT string_agg(line,E'\n' ORDER BY line) FROM (
 SELECT 'person'||to_jsonb(t)::text AS line FROM staff_account t
 UNION ALL SELECT 'balance'||to_jsonb(t)::text FROM leave_balance t
 UNION ALL SELECT 'request'||to_jsonb(t)::text FROM leave_request t
 UNION ALL SELECT 'notice'||to_jsonb(t)::text FROM staff_notice t
 UNION ALL SELECT 'audit'||to_jsonb(t)::text FROM staff_audit t
 UNION ALL SELECT 'intent'||to_jsonb(t)::text FROM ticket_intent t
 UNION ALL SELECT 'ticket'||to_jsonb(t)::text FROM mock_ticket t
 UNION ALL SELECT 'employee'||to_jsonb(t)::text FROM employee t) allrows
$$;
SQL
} | sql postgres
before=$(sql postgres -c 'SELECT snapshot()')
docker exec "$cid" createdb -U postgres restored
docker exec "$cid" pg_dump -U postgres postgres | sql restored >/dev/null
test "$before" = "$(sql restored -c 'SELECT snapshot()')"
for mutation in "UPDATE leave_balance SET used_days=0" "DELETE FROM staff_notice" "UPDATE staff_account SET is_hr=true"; do
 test "$before" != "$(sql restored -c "BEGIN; $mutation; SELECT snapshot(); ROLLBACK")"
done
echo 'PASS restore and all three negative controls'
upgrade() {
  { echo 'BEGIN; SET ROLE migrator;'
    cat db/{004_workflow,005_management,006_staff_queue,007_leave}.sql
    echo "$1;"
  } | sql restored
}
# Force an inconsistency and verify that no activation or partial schema survives.
sql restored -c "UPDATE leave_balance SET used_days=0 WHERE employee_id='E901'"
if result=$(upgrade COMMIT 2>&1); then exit 1; fi
grep -q "reconcile annual usage" <<< "$result"
test "$(sql restored -c "select to_regclass('leave_case') is null")" = t
sql restored -c "UPDATE leave_balance SET used_days=3.25 WHERE employee_id='E901'"
upgrade ROLLBACK
test "$(sql restored -c "select to_regclass('leave_case') is null")" = t
for i in 1 2; do
 upgrade COMMIT
 test "$before" = "$(sql restored -c 'SELECT snapshot()')"
 test "$(sql restored -c "SELECT string_agg(state,',' ORDER BY state) FROM leave_case")" = approved,expired
 test "$(sql restored -c "SELECT count(*) FROM leave_slot")" = 2
 test "$(sql restored -c "SELECT count(*) FROM leave_event WHERE kind='import'")" = 2
 test "$(sql restored -c "SELECT has_column_privilege('workflow_writer','leave_request','state','UPDATE') OR has_table_privilege('workflow_writer','leave_event','DELETE') OR has_table_privilege('leave_reader','leave_case','SELECT')")" = f
done
echo 'PASS migration rollback, repeatability, records and permissions'
