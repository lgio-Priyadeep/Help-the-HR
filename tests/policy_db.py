"""Run only in a fresh disposable Compose project via the migrate container."""
import json
import math
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.catalog import Catalog, ROOT, rank, vector
from app.main import app, policy_connection
from app.policy import retrieve, resolve_policy
from app.providers import create_providers
from db.index import publish
from db.migrate import connect
from tests.policy_live import MONITOR, PARAPHRASE, check


def writer():
    return connect("migrator", "MIGRATION_PASSWORD")


def build(catalog, model, documents, calibration):
    calls = dict(documents=0, calibration=0)
    with writer() as conn:
        cutoff = publish(conn, catalog, model, calls)
    print(model.embedding_model, cutoff, calls)
    assert calls == dict(documents=documents, calibration=calibration)
    return cutoff


def unit(score):
    return [score, math.sqrt(1 - score**2)] + [0.] * 766


def fake(name):
    model = Mock(embedding_provider="fixture", embedding_model=name)
    model.profile_model.return_value = name
    model.embed.return_value = unit(1)
    model.select.return_value = {"chunk_id": key, "quote": base.docs[key][-1]}
    return model


def ask(model, catalog=None, text=PARAPHRASE):
    return resolve_policy(text, model, catalog or base, policy_connection)


def invalid_vectors(model):
    for bad in ([1], [0]*768, *([x]+[1]*767 for x in (True, "1", math.nan, math.inf)),
                [1e-60]*768, [1e-30]+[0.]*767, [1e20]+[0.]*767):
        for doc in (True, False):
            broken = fake("invalid")
            broken.embed.side_effect = lambda text, document=False: bad if doc == document else unit(1)
            try:
                build(base, broken, 3, 4)
            except ValueError:
                pass
            else:
                raise AssertionError("Invalid vector accepted")
            with writer() as conn:
                assert not conn.execute("SELECT 1 FROM embedding_profile WHERE model='invalid'").fetchone()
        with patch("app.policy.rank") as search, patch.object(model, "embed", return_value=bad):
            try:
                ask(model)
            except ValueError:
                pass
            else:
                raise AssertionError("Invalid query accepted")
            search.assert_not_called()
            model.select.assert_not_called()
    print("Invalid document, calibration and serving vectors rejected")


def fixtures():
    model, other = fake("a"), fake("b")
    queries = [unit(s) for s in (.7,.8,.9,.95)]
    model.embed.side_effect = lambda text, document=False: unit(1) if document else queries.pop(0)
    lowest = queries[0]
    cutoff = build(base, model, 3, 4)
    model.embed.side_effect = None
    with writer() as conn:
        profiles = dict(conn.execute("SELECT model,profile_id FROM embedding_profile"))
        pid = profiles["a"]
        assert rank(conn, base, pid, vector(lowest), cutoff)[key] == cutoff
        assert not rank(conn, base, pid, vector(lowest), math.nextafter(cutoff, 1))
    invalid_vectors(model)
    for question in (MONITOR, "How many annual leave days can full-time staff carry into next year?"):
        assert ask(model, text=question)["status"] == "insufficient_evidence"
        assert key in model.select.call_args.args[1]
    assert ask(model)["status"] == "answered"
    second = Catalog(algorithm="2")
    build(second, model, 0, 4)
    build(base, other, 3, 4)
    with writer() as conn:
        conn.execute("DELETE FROM policy_embedding WHERE profile_id=%s AND chunk_id=%s", (pid,key))
    with patch("app.policy.rank") as search, patch.object(model, "select") as selector:
        for catalog in (base, second):
            assert ask(model, catalog)["status"] == "unavailable"
        search.assert_not_called()
        selector.assert_not_called()
    build(base, model, 1, 4)
    assert ask(model)["status"] == "answered" and ask(model, second)["status"] == "unavailable"
    build(base, model, 0, 0)
    build(base, other, 0, 0)
    build(second, model, 0, 4)

    for invalid_norm in (0.0, 1e-30, 1e20):
        with writer() as conn:
            conn.execute("""UPDATE policy_embedding SET embedding=%s::vector
                WHERE profile_id=%s AND chunk_id=%s""",
                (str([invalid_norm] + [0.] * 767), pid, key))
        with patch("app.policy.rank") as search, patch.object(model, "select") as selector:
            for catalog in (base, second):
                assert ask(model, catalog)["status"] == "unavailable"
            search.assert_not_called()
            selector.assert_not_called()
        build(base, model, 1, 4)
        assert ask(model)["status"] == "answered" and ask(model, second)["status"] == "unavailable"
        build(base, model, 0, 0)
        build(base, other, 0, 0)
        build(second, model, 0, 4)

    updated = update_copy(model)
    with writer() as conn:
        for chunk, score in zip([key, *updated.ids], [.99,.70,.90,.80]):
            conn.execute("UPDATE policy_embedding SET embedding=%s::vector WHERE profile_id=%s AND chunk_id=%s",
                         (vector(unit(score)),pid,chunk))
        conn.execute("UPDATE policy_embedding SET embedding=%s::vector WHERE profile_id<>%s",
                     (vector(unit(.96)),pid))
        q = vector(unit(1))
        scores = rank(conn, updated, pid, q, .6)
        assert list(scores) == updated.ids[1:] + updated.ids[:1]
        for chunk, score in scores.items():
            assert (score,) == conn.execute("""SELECT 1-(embedding <=> %s::vector)
                FROM policy_embedding WHERE profile_id=%s AND chunk_id=%s""", (q,pid,chunk)).fetchone()
    print("Equality, relevance, repair and pre-limit filtering passed")


def update_copy(model):
    with TemporaryDirectory() as folder:
        root = shutil.copytree(ROOT, Path(folder)/"policies")
        path = root/"annual-leave/v1.md"
        original = path.read_text()
        revised = original.replace("get 20", "receive 20")
        path.write_text(revised)
        try:
            build(Catalog(root), model, 0, 0)
        except ValueError as exc:
            assert "new version" in str(exc)
        else:
            raise AssertionError("Reused a changed version")
        with TestClient(app) as client:
            old = client.get("/policies/"+key).text
            assert "get 20" in old and "receive 20" not in old
        path.write_text(original)
        path.with_name("v2.md").write_text(revised)
        manifest = json.loads((root/"manifest.json").read_text())
        manifest["annual-leave"]["version"] = "v2"
        (root/"manifest.json").write_text(json.dumps(manifest))
        updated = Catalog(root)
        build(updated, model, 1, 4)
        with patch("app.graph.Catalog", return_value=updated), TestClient(app) as client:
            assert client.get("/policies/"+key).text == old
            new = client.get("/policies/"+updated.ids[0]).text
            assert "receive 20" in new and "get 20" not in new
            if model.embedding_provider == "ollama":
                hits = retrieve(policy_connection, updated, model, base.queries[0][0])
                assert key not in hits and updated.ids[0] in hits
                client.post("/login")
                check(client, base.queries[0][0], updated.ids[0], updated)
        return updated


def live():
    model = create_providers()
    assert model.provider == model.embedding_provider == "ollama"
    with writer() as conn:
        def interrupt(query, *args):
            if "INSERT INTO policy_publication" in query:
                raise InterruptedError
            return execute(query, *args)
        execute = conn.execute
        try:
            with conn.transaction(), patch.object(conn, "execute", side_effect=interrupt):
                publish(conn, base, model, dict(documents=0, calibration=0))
        except InterruptedError:
            pass
        else:
            raise AssertionError("Build did not reach publication")
        assert not execute("SELECT 1 FROM policy_embedding").fetchone()
        assert not execute("SELECT 1 FROM policy_publication").fetchone()
    with TestClient(app) as client:
        assert client.post("/login").is_success
        with patch("app.policy.retrieve", wraps=retrieve) as lookup, patch("app.policy.rank") as search:
            assert client.post("/ask", json={"question": base.queries[0][0]}).json()["status"] == "unavailable"
            lookup.assert_called_once()
            search.assert_not_called()
        build(base, model, 3, 4)
        check(client, base.queries[0][0], key, base)
        build(base, model, 0, 0)
        with writer() as conn:
            sql = "SELECT chunk_id,embedding::text FROM policy_embedding ORDER BY chunk_id"
            before = conn.execute(sql).fetchall()
            build(Catalog(algorithm="2"), model, 0, 4)
            assert before == conn.execute(sql).fetchall()
    update_copy(model)


if __name__ == "__main__":
    assert os.getenv("DISPOSABLE") == "yes"
    with writer() as conn:
        assert not conn.execute("SELECT 1 FROM policy_document").fetchone()
        assert conn.execute("SELECT current_user").fetchone() == ("migrator",)
    base = Catalog()
    key = base.ids[0]
    if "live" in sys.argv:
        live()
    else:
        fixtures()
