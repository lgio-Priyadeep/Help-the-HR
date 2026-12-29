# Sourced only by probe.sh inside its disposable-container lifetime.
# Each two-bit flag is workflow followed by tickets. SQL order mirrors db/migrate.py.
matrix_sql() {
  docker exec -i -e PGOPTIONS=-cclient_min_messages=warning "$cid" psql -XqAt -v ON_ERROR_STOP=1 -U postgres -d "$1" "${@:2}"
}
startup() {
  echo 'BEGIN; SET ROLE migrator; SELECT pg_advisory_xact_lock(4102,0);'
  cat db/{001_foundation,002_policy}.sql
  if [[ $1 == ?1 ]]; then cat db/003_ticket.sql; fi
  cat db/seed.sql
  if [[ $1 == 1? ]]; then
    cat db/{004_workflow,005_management}.sql
    if [[ $1 == 11 ]]; then cat db/006_staff_queue.sql; fi
    cat db/007_leave.sql
  else
    cat <<'SQL'
SELECT to_regclass('leave_install') IS NULL AS legacy \gset
\if :legacy
CREATE OR REPLACE VIEW annual_lookup AS SELECT employee_id,leave_year,
  allocated_days-used_days AS remaining,updated_at FROM leave_balance;
GRANT SELECT ON annual_lookup TO leave_reader;
\endif
SQL
  fi
  # Model the final privilege pass only. Do not install lifecycle objects.
  cat <<'SQL'
SELECT to_regclass('leave_install') IS NOT NULL AS upgraded \gset
\if :upgraded
REVOKE SELECT ON leave_balance FROM leave_reader;
REVOKE SELECT ON staff_account FROM workflow_writer;
GRANT SELECT(employee_id,manager,is_hr,revision) ON staff_account TO workflow_writer;
\endif
COMMIT;
RESET ROLE;
SQL
}
snapshot() {
  matrix_sql "$1" <<'SQL'
SELECT format('SELECT %L, count(*), coalesce(jsonb_agg(to_jsonb(x) ORDER BY to_jsonb(x)),%L) FROM %I x;',
 tablename,'[]',tablename) FROM pg_tables WHERE schemaname='public' ORDER BY tablename \gexec
SQL
}
check_access() {
  matrix_sql "$1" <<'SQL'
DO $$ BEGIN
 IF to_regclass('leave_install') IS NOT NULL THEN
   IF has_any_column_privilege('leave_reader','leave_balance','SELECT')
    OR has_column_privilege('workflow_writer','staff_account','key_digest','SELECT')
    OR NOT has_column_privilege('workflow_writer','staff_account','manager','SELECT')
    THEN RAISE EXCEPTION 'permission drift'; END IF;
 ELSIF NOT has_table_privilege('leave_reader','leave_balance','SELECT') THEN
   RAISE EXCEPTION 'unexpected legacy scope';
 END IF;
END $$;
SET ROLE leave_reader;
SELECT 1 / (count(*)=1)::int FROM annual_lookup WHERE employee_id='E102' AND remaining=12
 AND leave_year=extract(year from now() at time zone 'UTC');
SQL
}
modes=(00 01 10 11)
for initial in "${modes[@]}"; do
  base="base$initial"
  sql_probe "CREATE DATABASE $base"
  matrix_sql "$base" -c 'CREATE EXTENSION vector; REVOKE CREATE ON SCHEMA public FROM PUBLIC; GRANT CREATE ON SCHEMA public TO migrator;'
  startup "$initial" | matrix_sql "$base" >/dev/null
  if [[ $initial == 1? ]]; then
    matrix_sql "$base" <<'SQL'
SET ROLE migrator;
INSERT INTO employee VALUES ('E800'),('E801');
INSERT INTO staff_account(employee_id,key_digest,manager,is_hr) VALUES ('E800','dummy',null,true),('E801','fixture','E800',false);
INSERT INTO staff_notice(recipient,message,seen) VALUES('E800','fixture',true);
INSERT INTO leave_balance VALUES('E801',2031,17.25,3.25,now());
INSERT INTO leave_case(id,employee_id,category,state,approved) VALUES
 (gen_random_uuid(),'E801','annual','approved','{"base":1,"carry":0,"slots":["2031-01-03AM"]}');
INSERT INTO leave_slot SELECT employee_id,'2031-01-03AM',id FROM leave_case;
SQL
  fi
  if [[ $initial == ?1 ]]; then
    matrix_sql "$base" <<'SQL'
SET ROLE migrator;
INSERT INTO ticket_intent(offer,operation,owner_session,actor,topic,destination,title,receipt,expires,state,generation)
VALUES('example',gen_random_uuid(),'session','E102','vpn-access','local','title','receipt',now(),'success',1);
INSERT INTO mock_ticket(operation,reference,title) SELECT operation,'synthetic',title FROM ticket_intent;
SQL
  fi
  check_access "$base" >/dev/null
  before=$(snapshot "$base")
  for next in "${modes[@]}"; do
    dest="copy$initial$next"
    sql_probe "CREATE DATABASE $dest"
    docker exec "$cid" pg_dump -U postgres "$base" | matrix_sql "$dest" >/dev/null
    test "$(snapshot "$dest")" = "$before"
    check_access "$dest" >/dev/null
    matrix_sql "$dest" -c "BEGIN; UPDATE leave_balance SET used_days=0; ROLLBACK;"
    test "$(snapshot "$dest")" = "$before"
    startup "$next" | matrix_sql "$dest" >/dev/null
    check_access "$dest" >/dev/null
    after=$(snapshot "$dest")
    while IFS= read -r row; do grep -Fxq -- "$row" <<<"$after"; done <<<"$before"
    startup "$next" | matrix_sql "$dest" >/dev/null
    check_access "$dest" >/dev/null
    test "$(snapshot "$dest")" = "$after"
    sql_probe "DROP DATABASE $dest"
  done
  sql_probe "DROP DATABASE $base"
  echo "PASS baseline $initial restored into all four modes with rollback and two replays"
done
