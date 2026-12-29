-- Reproduce a Phase 4 display fallback on a hypothetical administrative cancellation.
-- Never retain these fixtures. Run only in probe.sh's disposable database.
BEGIN;
SET LOCAL ROLE migrator;
INSERT INTO leave_case(id,employee_id,category,state,proposal,deadline)
VALUES('11111111-1111-1111-1111-111111111111','E903','annual','pending',
 '{"kind":"submit","route":["E902"],"starts":"2030-01-14","ends":"2030-01-14","slots":["2030-01-14AM"],"base":1,"carry":0,"calendar":0}', '2030-01-15');
DO $$
DECLARE
 k uuid := '11111111-1111-1111-1111-111111111111';
 baseline text;
 actual text;
BEGIN
 UPDATE leave_case SET approved=proposal,proposal=NULL,deadline=NULL,state='approved',revision=2 WHERE id=k;
 UPDATE leave_case SET state='pending',revision=3,deadline='2030-01-14',
   proposal=approved || '{"kind":"reschedule","starts":"2030-01-15","ends":"2030-01-15","slots":["2030-01-15AM"]}'::jsonb
   WHERE id=k;
 UPDATE leave_case SET proposal=NULL,state='approved',deadline=NULL,revision=4 WHERE id=k;
 UPDATE leave_case SET approved=NULL,state='cancelled',revision=5 WHERE id=k;
 SELECT display->>'starts' INTO baseline FROM leave_display WHERE id=k;
 SELECT snapshot->'approved'->>'starts' INTO actual FROM leave_version WHERE id=k AND revision=4;
 IF baseline IS DISTINCT FROM '2030-01-15' OR actual IS DISTINCT FROM '2030-01-14'
    OR (SELECT count(*) FROM leave_version WHERE id=k)<>5
 THEN RAISE EXCEPTION 'display premise changed'; END IF;
 RAISE NOTICE 'cancelled fallback shows %, last approved snapshot shows %',baseline,actual;
END $$;
ROLLBACK;
