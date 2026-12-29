import httpx

from app.leave import make_lookup
from mcp_server.main import connection
from tests.live import check_role
from tests.test_private import YEAR

if __name__ == "__main__":
    with connection() as conn:
        check_role(conn, "leave_reader", set() if conn.execute("SELECT to_regclass('lifecycle_install')").fetchone()[0] else {"leave_balance"})
    with httpx.Client(base_url="http://mcp:8001", timeout=5, trust_env=False) as client:
        for credential in ({}, {"Authorization": "Bearer invalid-test-credential"}):
            response = client.post("/mcp", headers={"Accept": "application/json, text/event-stream", **credential},
                                   json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                                       "name": "get_leave_balance", "arguments": {
                                           "actor": "E102", "target": "E102", "year": YEAR}}})
            assert response.status_code == 401 and not response.content
    call = make_lookup()
    for args in (("E102", "E103", YEAR), ("E 102", "E 102", YEAR),
                 ("E102", "E102", YEAR - 1), ("E102", "E102", str(YEAR))):
        result = call(*args)
        assert result.get("isError") is False and result["structuredContent"] == {"status": "denied"}
    assert call("E102", "E102", YEAR)["structuredContent"]["remaining_days"] == 12
    print("Live MCP role, authentication, self read and rejection verified")
