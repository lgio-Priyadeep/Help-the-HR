"""Publish a complete calibrated policy set in one transaction."""
import httpx

from app.catalog import MAX_VECTOR_NORM, MIN_VECTOR_NORM, Catalog, rank, ready, vector
from app.providers import create_providers
from app.handbook import Handbook
from db.migrate import connect


def save_document(conn, key, doc):
    conn.execute("""INSERT INTO policy_document
        (slug,version,title,domain,source_path,content_hash)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""", doc[:6])
    conn.execute("""INSERT INTO policy_chunk VALUES (%s,%s,%s,%s,0,%s)
                    ON CONFLICT DO NOTHING""", (key, *doc[:2], *doc[6:]))
    rows = conn.execute("""
        SELECT slug,version,title,domain,source_path,content_hash,section_anchor,body,chunk_id,ordinal
        FROM policy_document JOIN policy_chunk USING(slug,version)
        WHERE slug=%s AND version=%s""", doc[:2]).fetchall()
    if rows != [(*doc, key, 0)]:
        raise ValueError("Policy changed without a new version")


def publish(conn, catalog, providers, calls):
    identity = providers.embedding_provider, providers.profile_model()
    conn.execute("LOCK TABLE policy_publication IN SHARE ROW EXCLUSIVE MODE")
    conn.execute("""INSERT INTO embedding_profile(provider,model,dimensions)
                    VALUES (%s,%s,768) ON CONFLICT DO NOTHING""", identity)
    profile, = conn.execute("""SELECT profile_id FROM embedding_profile
        WHERE provider=%s AND model=%s AND dimensions=768""", identity).fetchone()
    for key, doc in catalog.docs.items():
        save_document(conn, key, doc)
    cutoff = ready(conn, catalog, profile)
    if cutoff is not None:
        return cutoff
    norm_bounds = MIN_VECTOR_NORM, MAX_VECTOR_NORM
    for key, doc in catalog.docs.items():
        if conn.execute("""SELECT 1 FROM policy_embedding
            WHERE profile_id=%s AND chunk_id=%s AND vector_norm(embedding) BETWEEN %s AND %s""",
            (profile, key, *norm_bounds)).fetchone():
            continue
        calls["documents"] += 1
        embedding = vector(providers.embed(doc[-1], document=True))
        conn.execute("DELETE FROM policy_publication WHERE profile_id=%s AND %s=ANY(chunk_ids)",
                     (profile, key))
        conn.execute("""INSERT INTO policy_embedding (chunk_id, profile_id, embedding)
            VALUES (%s,%s,%s::vector) ON CONFLICT (chunk_id, profile_id)
            DO UPDATE SET embedding=excluded.embedding
            WHERE vector_norm(policy_embedding.embedding) NOT BETWEEN %s AND %s""",
            (key, profile, embedding, *norm_bounds))

    scores = []
    for text, expected in catalog.queries:
        calls["calibration"] += 1
        scores.append(rank(conn, catalog, profile, vector(providers.embed(text)))[expected])
    cutoff = min(scores)
    if providers.profile_model() != identity[1]:
        raise ValueError("Embedding revision changed during indexing")
    conn.execute("""INSERT INTO policy_publication VALUES (%s,%s,%s,%s)
        ON CONFLICT (profile_id,digest) DO UPDATE SET
        chunk_ids=excluded.chunk_ids, cutoff=excluded.cutoff""",
        (profile, catalog.digest, catalog.ids, cutoff))
    return cutoff


if __name__ == "__main__":
    providers = create_providers()
    catalog = Catalog()
    calls = dict(documents=0, calibration=0)
    print(providers, catalog.digest)
    try:
        with connect("migrator", "MIGRATION_PASSWORD") as conn:
            for doc in Handbook().versions:
                save_document(conn, doc.key, doc.record())
            cutoff = publish(conn, catalog, providers, calls)
        print("Published", catalog.ids, cutoff)
    except Exception as exc:
        detail = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else ""
        raise SystemExit(f"Index failed: {type(exc).__name__} {detail}") from None
    finally:
        print(calls)
