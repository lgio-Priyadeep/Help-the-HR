ALTER TABLE policy_document ADD COLUMN IF NOT EXISTS content_hash text;
CREATE TABLE IF NOT EXISTS policy_publication (
    profile_id bigint REFERENCES embedding_profile,
    digest text NOT NULL,
    chunk_ids text[] NOT NULL,
    cutoff double precision NOT NULL CHECK (cutoff BETWEEN -1 AND 1),
    PRIMARY KEY (profile_id, digest)
);
GRANT SELECT ON policy_publication TO policy_reader;
