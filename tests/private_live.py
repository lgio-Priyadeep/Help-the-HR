import os
from unittest.mock import patch

from app.leave import make_lookup
from mcp_server.main import connection
from tests.live import check_role
from tests.test_private import YEAR

if __name__ == "__main__":
    with connection() as conn:
        check_role(conn, "leave_reader", {"leave_balance"})
    with patch.dict(os.environ, {"MCP_SERVICE_SECRET": "wrong"}):
        try:
            make_lookup()("E102", "E102", YEAR)
        except Exception:
            pass
        else:
            raise AssertionError("Invalid credential accepted")
    call = make_lookup()
    assert call("E102", "E103", YEAR)["structuredContent"] == {"status": "denied"}
    assert call("E102", "E102", YEAR)["structuredContent"]["remaining_days"] == 12
    print("Live MCP role, authentication, self read and rejection verified")
