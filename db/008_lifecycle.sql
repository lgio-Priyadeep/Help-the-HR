-- After 007, also replay the final grants when staff mode is switched off.
SELECT pg_advisory_xact_lock(4101,0);
DO $$
BEGIN
 IF to_regclass('life_person') IS NOT NULL OR to_regclass('lifecycle_install') IS NOT NULL THEN
   IF to_regclass('life_person') IS NULL OR to_regclass('lifecycle_install') IS NULL THEN
     RAISE EXCEPTION 'Incomplete lifecycle marker';
   END IF;
   IF NOT EXISTS(SELECT FROM lifecycle_install WHERE version=5) THEN
     RAISE EXCEPTION 'Invalid lifecycle marker';
   END IF;
 END IF;
 IF EXISTS(WITH RECURSIVE tree AS (
    SELECT employee_id FROM staff_account WHERE manager IS NULL
    UNION SELECT s.employee_id FROM staff_account s JOIN tree ON s.manager=tree.employee_id
 ) SELECT employee_id FROM staff_account EXCEPT SELECT employee_id FROM tree)
 THEN RAISE EXCEPTION 'Invalid reporting tree'; END IF;
END $$;
CREATE TABLE IF NOT EXISTS lifecycle_install(
 version int PRIMARY KEY CHECK(version=5), installed timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE IF NOT EXISTS life_person(
 employee_id text PRIMARY KEY REFERENCES employee CHECK(employee_id NOT IN ('E102','E103')),
 status text NOT NULL CHECK(status IN ('draft','ready','cancelled','active','scheduled','blocked','closed')),
 epoch bigint NOT NULL DEFAULT 1 CHECK(epoch>0), revision bigint NOT NULL DEFAULT 1,
 start_day date, activated timestamptz, cutoff timestamptz, settle date,
 profile jsonb NOT NULL DEFAULT '{}',
 CHECK ((status IN ('scheduled','blocked','closed'))=(cutoff IS NOT NULL)),
 CHECK ((cutoff IS NULL)=(settle IS NULL))
);
DO $$
BEGIN
 IF NOT EXISTS(TABLE lifecycle_install) THEN
   INSERT INTO life_person(employee_id,status) SELECT employee_id,'active' FROM staff_account;
   ALTER TABLE staff_account ADD CONSTRAINT installed_person FOREIGN KEY(employee_id) REFERENCES life_person;
   INSERT INTO lifecycle_install(version) VALUES(5);
 END IF;
 IF EXISTS(SELECT FROM employee e LEFT JOIN life_person p USING(employee_id)
   LEFT JOIN staff_account s USING(employee_id)
   WHERE e.employee_id NOT IN ('E102','E103') AND (p.employee_id IS NULL OR
   (p.status IN ('active','scheduled','blocked','closed'))<>(s.employee_id IS NOT NULL)))
 THEN RAISE EXCEPTION 'Unclassified employee or missing account'; END IF;
END $$;
CREATE INDEX IF NOT EXISTS life_cutoff ON life_person(cutoff) WHERE status='scheduled';
CREATE TABLE IF NOT EXISTS life_item(
 kind text NOT NULL, id text NOT NULL, subject text REFERENCES life_person, owner_id text REFERENCES staff_account,
 state text NOT NULL, due date, revision bigint NOT NULL DEFAULT 1, data jsonb NOT NULL DEFAULT '{}',
 PRIMARY KEY(kind,id)
);
CREATE INDEX IF NOT EXISTS life_inbox ON life_item(owner_id,state,due,id);
CREATE INDEX IF NOT EXISTS life_subject ON life_item(subject,kind,state);
CREATE UNIQUE INDEX IF NOT EXISTS life_case ON life_item(subject,kind)
 WHERE kind IN ('hire','probation','exit','onboard','correction') AND state='open';
CREATE UNIQUE INDEX IF NOT EXISTS life_assignment ON life_item((data->>'tag'))
 WHERE kind='custody' AND state='open';
CREATE TABLE IF NOT EXISTS life_event(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, actor text NOT NULL, subject text REFERENCES life_person,
 action text NOT NULL, operation text, fingerprint text, details jsonb NOT NULL DEFAULT '{}',
 created timestamptz NOT NULL DEFAULT clock_timestamp(), UNIQUE(actor,operation)
);
CREATE INDEX IF NOT EXISTS life_history ON life_event(subject,id DESC);
CREATE TABLE IF NOT EXISTS life_blob(
 handle uuid PRIMARY KEY, actor text REFERENCES staff_account NOT NULL, epoch bigint NOT NULL,
 requirement text NOT NULL, staged_revision bigint NOT NULL, expires timestamptz, version int, digest text NOT NULL,
 content bytea NOT NULL CHECK(octet_length(content) BETWEEN 1 AND 5242880),
 CHECK((version IS NULL)=(expires IS NOT NULL)), UNIQUE(requirement,version)
);
CREATE UNIQUE INDEX IF NOT EXISTS life_stage ON life_blob(actor,requirement) WHERE version IS NULL;
CREATE OR REPLACE FUNCTION life_sweep() RETURNS void LANGUAGE sql SECURITY DEFINER
 SET search_path=pg_catalog AS 'DELETE FROM public.life_blob WHERE expires<=clock_timestamp()';
CREATE OR REPLACE FUNCTION life_login(d text) RETURNS TABLE(employee_id text, epoch bigint)
 LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT p.employee_id,p.epoch FROM public.staff_account a JOIN public.life_person p USING(employee_id)
 WHERE a.key_digest=d AND p.status IN ('active','scheduled') AND (p.cutoff IS NULL OR p.cutoff>clock_timestamp())
 AND EXISTS(SELECT FROM public.lifecycle_install WHERE version=5)
$$;
CREATE OR REPLACE FUNCTION life_access(who text, generation bigint) RETURNS boolean
 LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM public.life_person p,public.lifecycle_install i
 WHERE i.version=5 AND employee_id=who AND epoch=generation AND status IN ('active','scheduled')
 AND (cutoff IS NULL OR cutoff>clock_timestamp()))
$$;
REVOKE ALL ON FUNCTION life_login(text),life_access(text,bigint),life_sweep() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION life_sweep() TO lifecycle_worker;
GRANT EXECUTE ON FUNCTION life_access(text,bigint) TO lifecycle_worker;
GRANT EXECUTE ON FUNCTION life_login(text),life_access(text,bigint) TO workflow_writer;
DO $$ BEGIN
 IF to_regclass('ticket_intent') IS NOT NULL THEN
   GRANT EXECUTE ON FUNCTION life_access(text,bigint) TO ticket_writer;
 END IF;
END $$;
REVOKE SELECT ON staff_account FROM workflow_writer;
GRANT SELECT(employee_id,manager,is_hr,revision) ON staff_account TO workflow_writer,lifecycle_worker;
GRANT SELECT,INSERT ON employee TO workflow_writer;
GRANT SELECT ON lifecycle_install TO workflow_writer,lifecycle_worker;
GRANT SELECT,INSERT,UPDATE ON life_item,life_person,life_blob TO workflow_writer;
GRANT DELETE ON life_blob TO workflow_writer;
GRANT SELECT,INSERT ON life_event TO workflow_writer,lifecycle_worker;
GRANT SELECT ON life_person,life_item,leave_install,leave_rule,leave_balance,leave_display,leave_version TO lifecycle_worker;
GRANT UPDATE(status,epoch,revision) ON life_person TO lifecycle_worker;
GRANT UPDATE(state,revision,owner_id) ON life_item TO lifecycle_worker;
GRANT INSERT,UPDATE ON leave_balance TO lifecycle_worker;
GRANT SELECT,INSERT,UPDATE ON leave_wallet,leave_case,leave_job TO lifecycle_worker;
GRANT SELECT,INSERT ON leave_event,leave_version TO lifecycle_worker;
GRANT SELECT,INSERT,DELETE ON leave_slot TO lifecycle_worker;
GRANT INSERT(recipient,message) ON staff_notice TO lifecycle_worker;

-- Views call functions as the reader. Avoid granting an employee predicate to MCP.
CREATE OR REPLACE VIEW annual_lookup AS
 SELECT b.employee_id,b.leave_year,
 b.allocated_days-b.used_days+CASE WHEN w.expires >= (now() AT TIME ZONE 'UTC')::date
 THEN (w.granted-w.spent)/2.0 ELSE 0 END AS remaining,
 greatest(b.updated_at,w.updated_at,CASE WHEN w.expires < (now() AT TIME ZONE 'UTC')::date
 THEN (w.expires+1)::timestamp AT TIME ZONE 'UTC' END) AS updated_at
 FROM leave_balance b LEFT JOIN leave_wallet w ON w.employee_id=b.employee_id
 AND w.leave_year=b.leave_year AND w.source='carry'
 LEFT JOIN life_person p ON p.employee_id=b.employee_id
 WHERE b.employee_id='E102' OR (p.status IN ('active','scheduled')
 AND (p.cutoff IS NULL OR p.cutoff>clock_timestamp()) AND EXISTS(TABLE lifecycle_install));
REVOKE SELECT ON leave_balance FROM leave_reader;
DO $$ BEGIN
 IF has_any_column_privilege('leave_reader','leave_balance','SELECT')
 OR has_column_privilege('workflow_writer','staff_account','key_digest','SELECT')
 OR has_table_privilege('lifecycle_worker','life_blob','SELECT') THEN
 RAISE EXCEPTION 'Unexpected lifecycle privileges'; END IF;
END $$;

CREATE TABLE IF NOT EXISTS life_cancel(
 id uuid,revision int,approved jsonb NOT NULL,PRIMARY KEY(id,revision),
 FOREIGN KEY(id,revision) REFERENCES leave_version);
GRANT INSERT,SELECT ON life_cancel TO workflow_writer;
CREATE OR REPLACE VIEW lifecycle_leave AS SELECT c.*,coalesce(x.approved,d.display) AS display
 FROM leave_case c JOIN leave_display d USING(id) LEFT JOIN life_cancel x ON (x.id,x.revision)=(c.id,c.revision);
GRANT SELECT ON lifecycle_leave TO workflow_writer;
CREATE OR REPLACE FUNCTION life_expire(who text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog AS $$
BEGIN
 IF EXISTS(SELECT FROM public.life_person WHERE employee_id=who AND status='blocked')
    AND to_regclass('public.ticket_intent') IS NOT NULL THEN
   UPDATE public.ticket_intent SET state=CASE WHEN state='pending' THEN 'expired' ELSE 'rejected' END,
     changed=clock_timestamp() WHERE actor=who AND (state='pending' OR (state='sending' AND NOT dispatch_started));
 END IF;
END $$;
REVOKE ALL ON FUNCTION life_expire(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION life_expire(text) TO workflow_writer,lifecycle_worker;
DO $$ BEGIN
 IF to_regclass('ticket_intent') IS NOT NULL THEN
 CREATE OR REPLACE VIEW life_unresolved AS SELECT actor,operation,state FROM ticket_intent
   WHERE state IN ('unknown','sending');
 GRANT SELECT ON life_unresolved TO workflow_writer;
 END IF;
END $$;
