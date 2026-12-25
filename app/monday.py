"""One mutation per committed dispatch. All other board requests are reads."""
import os
import re
from dataclasses import dataclass, field

import httpx

VERSION = "2026-10"
API = "https://api.monday.com/v2"
CREATE = """mutation Create($board:ID!,$title:String!){
  create_item(board_id:$board,item_name:$title){id}}"""
CHECK = """query Board($board:ID!){me{account{id slug}} boards(ids:[$board]){id}}"""
READ = """query Item($item:ID!){items(ids:[$item]){id name url board{id}}}"""
FIRST = """query First($board:ID!){boards(ids:[$board]){id
  items_page(limit:100){cursor items{id name}}}}"""
NEXT = """query Next($cursor:String!){next_items_page(cursor:$cursor,limit:100){cursor items{id name}}}"""


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch("[1-9][0-9]{0,19}", value))


@dataclass(frozen=True)
class Board:
    account: str
    board: str
    host: str
    token: str = field(repr=False)
    transport: object = field(default=None, repr=False)

    def __post_init__(self):
        if not (valid_id(self.account) and valid_id(self.board) and self.token.strip()
                and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}\.monday\.com", self.host)):
            raise ValueError("Invalid board configuration")

    @property
    def destination(self):
        return f"{self.host}/boards/{self.board} (account {self.account})"

    def query(self, query, variables, operation=None):
        headers = {"API-Version": VERSION, "Authorization": self.token}
        if operation:
            headers["Idempotency-Key"] = str(operation)
        with httpx.Client(transport=self.transport, trust_env=False, timeout=6,
                          follow_redirects=False) as client:
            response = client.post(API, headers=headers, json={"query": query, "variables": variables})
        if response.status_code != 200 or response.headers.get("API-Version", VERSION) != VERSION:
            raise ValueError("Board request failed")
        result = response.json()
        if "errors" in result or not isinstance(result["data"], dict):
            raise ValueError("Invalid board response")
        return result["data"]

    def check(self):
        data = self.query(CHECK, {"board": self.board})
        account = data["me"]["account"]
        if (account["id"] != self.account or account["slug"] + ".monday.com" != self.host
                or data["boards"] != [{"id": self.board}]):
            raise ValueError("Board mismatch")

    def create(self, row):
        data = self.query(CREATE, {"board": self.board, "title": row["title"]}, row["operation"])
        item = data["create_item"]["id"]
        if not valid_id(item):
            raise ValueError("Invalid item")
        return item

    def link(self, item):
        if not valid_id(item):
            raise ValueError("Invalid item")
        return f"https://{self.host}/boards/{self.board}/pulses/{item}"

    def verify(self, item, title):
        url = self.link(item)
        expected = {"id": item, "name": title, "board": {"id": self.board}, "url": url}
        if self.query(READ, {"item": item})["items"] != [expected]:
            raise ValueError("Unverified item")
        return url

    def scan(self, title):
        boards = self.query(FIRST, {"board": self.board}).get("boards")
        if (not isinstance(boards, list) or len(boards) != 1 or not isinstance(boards[0], dict)
                or boards[0].get("id") != self.board):
            raise ValueError("Unverified board scan")
        page = boards[0].get("items_page")
        ref = title.split("[Ref ")[-1].rstrip("]")
        seen, matches = set(), []
        for _ in range(20):
            if not isinstance(page, dict) or not isinstance(page.get("items"), list) or "cursor" not in page:
                raise ValueError("Incomplete board page")
            for item in page["items"]:
                if (not isinstance(item, dict) or not valid_id(item.get("id"))
                        or not isinstance(item.get("name"), str)):
                    raise ValueError("Malformed board item")
                if ref in item["name"]:
                    matches.append(item)
            cursor = page["cursor"]
            if cursor is None:
                return matches
            if not isinstance(cursor, str) or not cursor.strip() or cursor in seen:
                break
            seen.add(cursor)
            page = self.query(NEXT, {"cursor": cursor}).get("next_items_page")
        raise ValueError("Incomplete board scan")


def configured():
    mode = os.getenv("TICKET_PROVIDER", "mock")
    if mode == "mock":
        return None
    if mode != "monday":
        raise ValueError("Unknown ticket provider")
    return Board(*(os.getenv("MONDAY_" + k, "") for k in ("ACCOUNT_ID", "BOARD_ID", "HOST", "API_TOKEN")))
