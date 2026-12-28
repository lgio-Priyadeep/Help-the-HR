-- Runs inside the migrator transaction. Keep the original table intact for reconciliation.
SELECT pg_advisory_xact_lock(4101,0);
LOCK TABLE leave_request, leave_balance, staff_account IN SHARE ROW EXCLUSIVE MODE;
CREATE TABLE IF NOT EXISTS leave_install (
    version int PRIMARY KEY CHECK(version=4), activated date NOT NULL
);
CREATE TABLE IF NOT EXISTS leave_wallet (
    employee_id text REFERENCES staff_account, leave_year int NOT NULL,
    source text CHECK(source IN ('carry','earned','casual','sick','unpaid')),
    granted int NOT NULL CHECK(granted BETWEEN 0 AND 732),
    spent int NOT NULL DEFAULT 0 CHECK(spent>=0 AND (source='unpaid' OR spent<=granted)),
    expires date, updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(employee_id,leave_year,source),
    CHECK((source='carry')=(expires IS NOT NULL)),
    CHECK(extract(year FROM expires)=leave_year)
);
CREATE TABLE IF NOT EXISTS leave_case (
    id uuid PRIMARY KEY, employee_id text NOT NULL REFERENCES staff_account,
    category text NOT NULL CHECK(category IN ('annual','earned','casual','sick','unpaid')),
    revision int NOT NULL DEFAULT 1 CHECK(revision>0),
    state text NOT NULL CHECK(state IN ('pending','approved','declined','withdrawn','expired','cancelled')),
    approved jsonb, proposal jsonb, step int NOT NULL DEFAULT 0 CHECK(step IN (0,1)),
    signer text REFERENCES staff_account, deadline date,
    created timestamptz NOT NULL DEFAULT clock_timestamp(), decided timestamptz,
    UNIQUE(id,employee_id),
    CHECK((state='pending')=(proposal IS NOT NULL)),
    CHECK((state='pending')=(deadline IS NOT NULL)),
    CHECK(state='pending' OR (state='approved')=(approved IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS leave_owner ON leave_case(employee_id,created);
CREATE INDEX IF NOT EXISTS leave_due ON leave_case(deadline) WHERE state='pending';
CREATE TABLE IF NOT EXISTS leave_version (
    id uuid REFERENCES leave_case, revision int, snapshot jsonb NOT NULL,
    PRIMARY KEY(id,revision)
);
CREATE TABLE IF NOT EXISTS leave_slot (
    employee_id text, slot text CHECK(slot ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}(AM|PM)$'),
    id uuid NOT NULL, PRIMARY KEY(employee_id,slot),
    FOREIGN KEY(id,employee_id) REFERENCES leave_case(id,employee_id)
);
CREATE TABLE IF NOT EXISTS leave_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor text REFERENCES staff_account, subject text REFERENCES staff_account,
    kind text NOT NULL, case_id uuid REFERENCES leave_case,
    operation uuid, details jsonb NOT NULL, once_key text UNIQUE
);
CREATE INDEX IF NOT EXISTS leave_history ON leave_event(subject,id DESC);
CREATE TABLE IF NOT EXISTS leave_rule (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, kind text NOT NULL,
    subject text NOT NULL, effective date NOT NULL, settings jsonb NOT NULL,
    created timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS leave_rules ON leave_rule(kind,subject,effective DESC,id DESC);
CREATE TABLE IF NOT EXISTS leave_receipt (
    actor text REFERENCES staff_account, operation uuid, fingerprint text NOT NULL,
    PRIMARY KEY(actor,operation)
);
CREATE TABLE IF NOT EXISTS leave_job (
    name text PRIMARY KEY, finished timestamptz NOT NULL, failures int NOT NULL
);
CREATE OR REPLACE FUNCTION record_leave_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 INSERT INTO leave_version VALUES (NEW.id,NEW.revision,to_jsonb(NEW));
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER version_leave AFTER INSERT OR UPDATE ON leave_case
 FOR EACH ROW EXECUTE FUNCTION record_leave_version();

DO $$
DECLARE
 today date := (clock_timestamp() AT TIME ZONE 'UTC')::date;
 r record;
 parts text[];
 doc jsonb;
 status text;
BEGIN
 IF EXISTS (SELECT FROM leave_install) THEN RETURN; END IF;
 IF EXISTS (
   SELECT FROM (SELECT employee_id,extract(year FROM starts)::int AS y,
     sum(days) FILTER(WHERE state='approved') AS used,
     sum(days) FILTER(WHERE state='pending' AND starts>=today) AS held
     FROM leave_request GROUP BY 1,2) x
   LEFT JOIN leave_balance b ON b.employee_id=x.employee_id AND b.leave_year=x.y
   WHERE coalesce(x.used,0)>coalesce(b.used_days,0)
      OR coalesce(x.held,0)>coalesce(b.allocated_days-b.used_days,0)
 ) THEN RAISE EXCEPTION 'Leave import failed: reconcile annual usage and reservations'; END IF;
 FOR r IN SELECT q.*,s.manager AS current_manager FROM leave_request q JOIN staff_account s USING(employee_id)
 LOOP
   status := CASE WHEN r.state='pending' AND r.starts<today THEN 'expired' ELSE r.state END;
   IF status='pending' AND r.manager IS DISTINCT FROM r.current_manager THEN
     RAISE EXCEPTION 'Leave import failed: pending route changed for %',r.id;
   END IF;
   SELECT array_agg((r.starts+i)::text||p ORDER BY i,p) INTO parts
    FROM generate_series(0,r.ends-r.starts) i CROSS JOIN (VALUES ('AM'),('PM')) halves(p)
    WHERE extract(isodow FROM r.starts+i)<=5;
   IF cardinality(parts) IS DISTINCT FROM 2*r.days THEN
      RAISE EXCEPTION 'Leave import failed: invalid duration for %',r.id;
   END IF;
   doc := jsonb_build_object('starts',r.starts,'ends',r.ends,'first','AM','last','PM',
     'slots',parts,'base',2*r.days,'carry',0,'route',ARRAY[r.manager],'calendar',0,'kind','submit');
   INSERT INTO leave_case(id,employee_id,category,state,approved,proposal,deadline,created,decided)
   VALUES(r.id,r.employee_id,'annual',status,CASE WHEN status='approved' THEN doc END,
     CASE WHEN status='pending' THEN doc END,CASE WHEN status='pending' THEN r.starts+1 END,r.created,r.decided);
   IF status IN ('approved','pending') THEN
     INSERT INTO leave_slot SELECT r.employee_id,unnest(parts),r.id;
   END IF;
   INSERT INTO leave_event(subject,kind,case_id,details)
   VALUES(r.employee_id,'import',r.id,doc||jsonb_build_object('state',status,'decided',r.decided));
 END LOOP;
 INSERT INTO leave_event(subject,kind,details)
 SELECT employee_id,'opening',jsonb_build_object('year',leave_year,'allocated',allocated_days,'used',used_days,
   'residual',used_days-coalesce((SELECT sum(days) FROM leave_request q WHERE q.employee_id=b.employee_id
    AND q.state='approved' AND extract(year FROM starts)=b.leave_year),0))
 FROM leave_balance b JOIN staff_account USING(employee_id);
 INSERT INTO leave_wallet(employee_id,leave_year,source,granted)
 SELECT employee_id,extract(year FROM today),source,0 FROM staff_account
 CROSS JOIN unnest(ARRAY['casual','sick','earned','unpaid']) source;
 INSERT INTO leave_install VALUES(4,today);
END $$;

CREATE OR REPLACE VIEW annual_lookup AS
 SELECT b.employee_id,b.leave_year,
 b.allocated_days-b.used_days+CASE WHEN w.expires >= (now() AT TIME ZONE 'UTC')::date
 THEN (w.granted-w.spent)/2.0 ELSE 0 END AS remaining,
 greatest(b.updated_at,w.updated_at,CASE WHEN w.expires < (now() AT TIME ZONE 'UTC')::date
 THEN (w.expires+1)::timestamp AT TIME ZONE 'UTC' END) AS updated_at
 FROM leave_balance b LEFT JOIN leave_wallet w ON w.employee_id=b.employee_id
 AND w.leave_year=b.leave_year AND w.source='carry';
GRANT SELECT ON annual_lookup TO leave_reader;
REVOKE INSERT, UPDATE, UPDATE(state,decided) ON leave_request FROM workflow_writer;
GRANT SELECT ON leave_install TO workflow_writer;
GRANT SELECT, INSERT ON leave_event,leave_rule,leave_receipt,leave_version TO workflow_writer;
GRANT SELECT, INSERT, UPDATE ON leave_wallet,leave_case,leave_job TO workflow_writer;
GRANT SELECT, INSERT, DELETE ON leave_slot TO workflow_writer;

-- Last proposal remains available after withdrawal, decline and expiry.
CREATE OR REPLACE VIEW leave_display AS
SELECT c.*,coalesce(c.proposal,c.approved,
    (SELECT v.snapshot->'proposal' FROM leave_version v WHERE v.id=c.id
     AND jsonb_typeof(v.snapshot->'proposal')='object' ORDER BY revision DESC LIMIT 1),
    (SELECT details FROM leave_event e WHERE e.case_id=c.id AND kind='import' LIMIT 1)) AS display
FROM leave_case c;
GRANT SELECT ON leave_display TO workflow_writer;
