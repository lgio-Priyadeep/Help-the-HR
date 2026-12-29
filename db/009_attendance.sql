DO $$
DECLARE objects int;
BEGIN
 SELECT count(*) INTO objects FROM unnest(ARRAY[
   to_regclass('attendance_install')::oid,to_regclass('attendance_event')::oid,
   to_regclass('attendance_event_id_seq')::oid,to_regclass('attendance_latest')::oid,
   to_regprocedure('attendance_ready()')::oid]) AS item WHERE item IS NOT NULL;
 IF objects NOT IN (0,5) OR NOT EXISTS(SELECT FROM lifecycle_install WHERE version=5)
    OR NOT EXISTS(SELECT FROM leave_install WHERE version=4)
    OR to_regclass('staff_account') IS NULL OR to_regclass('life_person') IS NULL
    OR to_regclass('leave_case') IS NULL OR to_regclass('leave_rule') IS NULL THEN
   RAISE EXCEPTION 'Incomplete attendance prerequisites';
 END IF;
 IF objects=0 THEN
   CREATE TABLE attendance_install(
     version int PRIMARY KEY CHECK(version=6), installed timestamptz NOT NULL DEFAULT clock_timestamp());
   INSERT INTO attendance_install(version) VALUES(6);
   CREATE TABLE attendance_event(
     id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
     subject text NOT NULL REFERENCES life_person(employee_id),
     service_day date NOT NULL, half text NOT NULL CHECK(half IN ('AM','PM')),
     actor text NOT NULL REFERENCES staff_account(employee_id),
     operation uuid NOT NULL, fingerprint text NOT NULL,
     command text NOT NULL CHECK(command IN ('submit','correct','withdraw','approve','reject','record','clear')),
     accepted boolean NOT NULL, pending boolean CHECK(pending <> accepted),
     created timestamptz NOT NULL DEFAULT clock_timestamp(),
     calendar_id bigint REFERENCES leave_rule(id),
     UNIQUE(actor,operation));
   CREATE INDEX attendance_latest ON attendance_event(subject,service_day,half,id DESC);
 END IF;
 IF NOT EXISTS(SELECT FROM attendance_install WHERE version=6) OR
    (SELECT count(*) FROM attendance_install)<>1 THEN
   RAISE EXCEPTION 'Invalid attendance marker';
 END IF;
 PERFORM id,subject,service_day,half,actor,operation,fingerprint,command,accepted,pending,created,calendar_id
 FROM attendance_event LIMIT 0;
 IF NOT EXISTS(
   SELECT FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid
   WHERE c.conrelid='attendance_event'::regclass AND c.contype='u'
     AND pg_get_constraintdef(c.oid)='UNIQUE (actor, operation)' AND i.indisvalid
 ) THEN
   RAISE EXCEPTION 'Missing attendance operation key';
 END IF;
END $$;

CREATE OR REPLACE FUNCTION attendance_ready() RETURNS boolean
 LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM public.attendance_install WHERE version=6 AND installed IS NOT NULL)
 AND EXISTS(SELECT FROM public.lifecycle_install WHERE version=5)
 AND EXISTS(SELECT FROM public.leave_install WHERE version=4)
 AND to_regclass('public.attendance_latest') IS NOT NULL
 AND EXISTS(
   SELECT FROM pg_constraint c JOIN pg_index i ON i.indexrelid=c.conindid
   WHERE c.conrelid='public.attendance_event'::regclass AND c.contype='u'
     AND pg_get_constraintdef(c.oid)='UNIQUE (actor, operation)' AND i.indisvalid
 )
 AND has_table_privilege('workflow_writer','public.attendance_install','SELECT')
 AND has_table_privilege('workflow_writer','public.attendance_event','SELECT')
 AND has_table_privilege('workflow_writer','public.attendance_event','INSERT')
 AND has_sequence_privilege('workflow_writer','public.attendance_event_id_seq','USAGE')
 AND NOT has_table_privilege('workflow_writer','public.attendance_event','UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
 AND NOT has_table_privilege('workflow_writer','public.attendance_install','INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
 AND NOT has_any_column_privilege('workflow_writer','public.attendance_event','UPDATE,REFERENCES')
 AND NOT has_any_column_privilege('workflow_writer','public.attendance_install','INSERT,UPDATE,REFERENCES')
 AND NOT has_sequence_privilege('workflow_writer','public.attendance_event_id_seq','SELECT,UPDATE')
 AND has_function_privilege('workflow_writer','public.attendance_ready()','EXECUTE')
 AND NOT has_any_column_privilege('lifecycle_worker','public.attendance_event','SELECT,INSERT,UPDATE')
 AND NOT has_any_column_privilege('lifecycle_worker','public.attendance_install','SELECT,INSERT,UPDATE')
 AND has_function_privilege('lifecycle_worker','public.attendance_ready()','EXECUTE')
$$;

REVOKE ALL ON attendance_install,attendance_event FROM PUBLIC,workflow_writer,lifecycle_worker;
REVOKE ALL ON SEQUENCE attendance_event_id_seq FROM PUBLIC,workflow_writer,lifecycle_worker;
REVOKE ALL ON FUNCTION attendance_ready() FROM PUBLIC,workflow_writer,lifecycle_worker;
DO $$
BEGIN
 IF current_setting('helpdesk.attendance',true)='on' THEN
   GRANT SELECT ON attendance_install,attendance_event TO workflow_writer;
   GRANT INSERT ON attendance_event TO workflow_writer;
   GRANT USAGE ON SEQUENCE attendance_event_id_seq TO workflow_writer;
   GRANT EXECUTE ON FUNCTION attendance_ready() TO workflow_writer,lifecycle_worker;
   IF NOT attendance_ready() THEN RAISE EXCEPTION 'Attendance privileges incomplete'; END IF;
 END IF;
 IF EXISTS(SELECT FROM pg_roles WHERE rolname IN ('policy_reader','ticket_writer','leave_reader','lifecycle_worker')
   AND (has_any_column_privilege(oid,'attendance_install','SELECT,INSERT,UPDATE,REFERENCES')
     OR has_any_column_privilege(oid,'attendance_event','SELECT,INSERT,UPDATE,REFERENCES')
     OR has_table_privilege(oid,'attendance_install','DELETE,TRUNCATE,TRIGGER')
     OR has_table_privilege(oid,'attendance_event','DELETE,TRUNCATE,TRIGGER')
     OR has_sequence_privilege(oid,'attendance_event_id_seq','USAGE,SELECT,UPDATE')
     OR (rolname<>'lifecycle_worker' AND has_function_privilege(oid,'attendance_ready()','EXECUTE')))) THEN
   RAISE EXCEPTION 'Unexpected attendance grants';
 END IF;
END $$;
