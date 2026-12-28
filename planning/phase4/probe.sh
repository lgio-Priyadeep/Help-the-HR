#!/usr/bin/env bash
# Synthetic constraints and upgrade rehearsal only. Never connect to a running project.
set -euo pipefail
cd "$(dirname "$0")/../.."
test "$(git branch --show-current)" = reliability
cid=$(docker run -d --rm --pull=never --network none --tmpfs /var/lib/postgresql/data   -e POSTGRES_HOST_AUTH_METHOD=trust pgvector/pgvector:pg16)
trap 'docker stop -t 2 "$cid" >/dev/null' EXIT
for i in {1..60}; do
  if docker exec "$cid" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi
  sleep 1
done
{
  echo 'CREATE EXTENSION vector; CREATE ROLE policy_reader; CREATE ROLE leave_reader; CREATE ROLE workflow_writer; CREATE ROLE ticket_writer; CREATE ROLE migrator; GRANT CREATE ON SCHEMA public TO migrator; SET ROLE migrator;'
  cat db/{001_foundation,002_policy,003_ticket,seed,004_workflow,005_management,006_staff_queue}.sql
  cat <<'SQL'
INSERT INTO employee VALUES ('E901'),('E902');
INSERT INTO staff_account(employee_id,key_digest) VALUES ('E901','fixture');
INSERT INTO staff_account(employee_id,key_digest,manager) VALUES ('E902','second','E901');
INSERT INTO leave_balance(employee_id,leave_year,allocated_days,used_days) VALUES ('E902',2028,20.25,3.25);
INSERT INTO leave_request(id,employee_id,manager,starts,ends,days,state,decided)
 VALUES (gen_random_uuid(),'E902','E901','2028-01-03','2028-01-03',1,'approved',now()),
 (gen_random_uuid(),'E902','E901','2028-01-04','2028-01-04',1,'pending',null);
CREATE TEMP TABLE before_upgrade AS SELECT * FROM leave_balance;
SQL
  cat db/{001_foundation,002_policy,003_ticket,seed,004_workflow,005_management,006_staff_queue}.sql
  cat <<'SQL'
DO $$
BEGIN
 IF EXISTS ((TABLE before_upgrade EXCEPT ALL TABLE leave_balance) UNION ALL
            (TABLE leave_balance EXCEPT ALL TABLE before_upgrade)) THEN RAISE EXCEPTION 'replay drift'; END IF;
 IF (SELECT allocated_days-used_days FROM leave_balance WHERE employee_id='E102' AND leave_year=extract(year FROM now() AT TIME ZONE 'UTC')) IS DISTINCT FROM 12 THEN RAISE EXCEPTION 'demo drift'; END IF;
 IF (SELECT used_days-(SELECT sum(days) FROM leave_request WHERE state='approved') FROM leave_balance WHERE employee_id='E902') IS DISTINCT FROM 2.25 THEN RAISE EXCEPTION 'opening adjustment lost'; END IF;
 IF NOT has_column_privilege('workflow_writer','leave_balance','used_days','UPDATE')
 OR has_table_privilege('leave_reader','leave_request','SELECT') THEN RAISE EXCEPTION 'grant drift'; END IF;
 BEGIN
  UPDATE leave_request SET state='cancelled',decided=now() WHERE state='pending';
  RAISE EXCEPTION 'cancelled supported';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  UPDATE leave_request SET ends='2029-01-01';
  RAISE EXCEPTION 'cross year supported';
 EXCEPTION WHEN check_violation THEN NULL; END;
 IF (SELECT 0.5::numeric::integer) <> 1 THEN RAISE EXCEPTION 'cast changed'; END IF;
END $$;
-- Planning experiment. A single physical slot can belong to one case,
-- with the original and its amendment represented by the same case.
CREATE TEMP TABLE slots(person text, day date, part int, owner int, PRIMARY KEY(person,day,part));
INSERT INTO slots VALUES ('E902','2028-01-03',0,1),('E902','2028-01-03',1,2);
DO $$
BEGIN
 BEGIN
  INSERT INTO slots VALUES ('E902','2028-01-04',0,3),('E902','2028-01-03',0,3);
  RAISE EXCEPTION 'overlap accepted';
 EXCEPTION WHEN unique_violation THEN NULL; END;
 IF (SELECT count(*) FROM slots)<>2 THEN RAISE EXCEPTION 'partial reservation'; END IF;
END $$;
SELECT 'PASS baseline replay, demo, residual, grants, constraints, casting and slot atomicity';
SQL
} | docker exec -i "$cid" psql -XqAt -v ON_ERROR_STOP=1 -U postgres
# Independent sessions test a minimal versioned decision and event transaction.
sql() { docker exec -i "$cid" psql -XqAt -v ON_ERROR_STOP=1 -U postgres "$@"; }
sql <<'SQL'
CREATE TABLE trial(id int PRIMARY KEY, rev int DEFAULT 0, used int DEFAULT 0);
INSERT INTO trial(id) SELECT generate_series(1,12);
CREATE TABLE receipt(id int PRIMARY KEY, actor text);
BEGIN;
UPDATE trial SET used=2 WHERE id=1;
INSERT INTO receipt VALUES(1,'lost');
ROLLBACK;
DO $$ BEGIN
 IF EXISTS (TABLE receipt) OR EXISTS (SELECT FROM trial WHERE used<>0) THEN RAISE EXCEPTION 'rollback failed'; END IF;
END $$;
SQL
race() {
  sql <<SQL
DO \$\$
BEGIN
 FOR n IN 1..12 LOOP
  PERFORM pg_advisory_xact_lock(4100,n);
  WITH winner AS (UPDATE trial SET used=used+2, rev=rev+1 WHERE id=n AND rev=0 RETURNING id)
  INSERT INTO receipt SELECT id,'$1' FROM winner;
 END LOOP;
END \$\$;
SQL
}
race manager & first=$!
race delegate & second=$!
wait "$first"
wait "$second"
test "$(sql -c 'SELECT count(*) FROM trial JOIN receipt USING(id) WHERE rev=1 AND used=2')" = 12
echo 'PASS rollback and two-session serialized decisions across 12 rows'
