CREATE TABLE IF NOT EXISTS ticket_intent (
    offer text PRIMARY KEY,
    operation uuid UNIQUE NOT NULL,
    owner_session text NOT NULL,
    actor text NOT NULL,
    topic text NOT NULL,
    destination text NOT NULL,
    title text UNIQUE NOT NULL,
    receipt text UNIQUE NOT NULL,
    expires timestamptz NOT NULL,
    state text NOT NULL CHECK (state IN ('pending','cancelled','expired','sending','unknown','rejected','success')),
    generation bigint NOT NULL,
    changed timestamptz NOT NULL DEFAULT clock_timestamp(),
    dispatch_started boolean NOT NULL DEFAULT false,
    item text,
    link text
);
CREATE UNIQUE INDEX IF NOT EXISTS ticket_active
    ON ticket_intent(actor,topic,destination) WHERE state IN ('pending','sending','unknown');
CREATE INDEX IF NOT EXISTS ticket_history ON ticket_intent(actor,topic,destination,generation DESC);
CREATE TABLE IF NOT EXISTS mock_ticket (
    operation uuid PRIMARY KEY REFERENCES ticket_intent(operation),
    reference text UNIQUE NOT NULL,
    title text NOT NULL
);
REVOKE ALL ON ticket_intent, mock_ticket FROM PUBLIC, policy_reader, leave_reader;
GRANT SELECT, INSERT, UPDATE(state,changed,dispatch_started,item,link) ON ticket_intent TO ticket_writer;
GRANT SELECT, INSERT ON mock_ticket TO ticket_writer;
