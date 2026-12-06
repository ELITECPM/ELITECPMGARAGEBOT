from http.server import BaseHTTPRequestHandler
import json
import os
import secrets
from datetime import datetime, timezone

from appwrite.client import Client
from appwrite.services.account import Account
from appwrite.services.tables_db import TablesDB
from appwrite.query import Query

DATABASE_ID = "6b1528d900133b7c47f4"
USERS_TABLE_ID = "6b152902003439e5ae00"
KEYS_TABLE_ID = "6b152a21002fe337a353"
ANNOUNCEMENTS_TABLE_ID = "6b152d7c0009fce67cf4"
LOGS_TABLE_ID = "6b152e6c0037f5c305c9"


def respond(h, status, payload):
    body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
    h.send_response(status)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Cache-Control", "no-store")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer ") or not auth[7:].strip():
                return respond(self, 401, {"success": False, "message": "Please sign in."})

            client = Client()
            client.set_endpoint(os.environ["APPWRITE_ENDPOINT"])
            client.set_project(os.environ["APPWRITE_PROJECT_ID"])
            client.set_jwt(auth[7:].strip())
            user = Account(client).get()

            admin = Client()
            admin.set_endpoint(os.environ["APPWRITE_ENDPOINT"])
            admin.set_project(os.environ["APPWRITE_PROJECT_ID"])
            admin.set_key(os.environ["APPWRITE_API_KEY"])
            tables = TablesDB(admin)

            found = tables.list_rows(
                database_id=DATABASE_ID,
                table_id=USERS_TABLE_ID,
                queries=[Query.equal("user_id", [user.id]), Query.limit(1)],
                ttl=0,
            )

            if found.rows:
                row = found.rows[0]
                profile = dict(row.data or {})
                row_id = row.id
            else:
                profile = {
                    "user_id": user.id,
                    "username": (user.name or "User")[:255],
                    "email": (user.email or "")[:255],
                    "role": "user",
                    "is_banned": False,
                }
                created = tables.create_row(
                    database_id=DATABASE_ID,
                    table_id=USERS_TABLE_ID,
                    row_id=secrets.token_hex(16),
                    data=profile,
                )
                row_id = created.id
                tables.create_row(
                    database_id=DATABASE_ID,
                    table_id=LOGS_TABLE_ID,
                    row_id=secrets.token_hex(16),
                    data={
                        "action": "ACCOUNT_REGISTERED",
                        "performed_by": (user.name or user.email or user.id)[:255],
                        "details": "Website profile created for user account.",
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    },
                )

            if profile.get("is_banned") is True:
                return respond(self, 403, {"success": False, "message": "This website account is suspended."})

            announcements_result = tables.list_rows(
                database_id=DATABASE_ID,
                table_id=ANNOUNCEMENTS_TABLE_ID,
                queries=[Query.equal("is_active", [True]), Query.limit(30)],
                ttl=0,
            )
            announcements = []
            for row in announcements_result.rows:
                item = dict(row.data or {})
                announcements.append({
                    "title": item.get("title", ""),
                    "message": item.get("message", ""),
                    "created_at": getattr(row, "created_at", None),
                })

            keys_result = tables.list_rows(
                database_id=DATABASE_ID,
                table_id=KEYS_TABLE_ID,
                queries=[Query.equal("asigned_to", [user.id]), Query.limit(20)],
                ttl=0,
            )
            keys = []
            for row in keys_result.rows:
                item = dict(row.data or {})
                keys.append({
                    "key_code": item.get("key_code", ""),
                    "key_type": item.get("key_type", ""),
                    "is_active": item.get("is_active", False),
                    "expires_at": item.get("expires_at"),
                })

            return respond(self, 200, {
                "success": True,
                "profile": {
                    "username": profile.get("username") or user.name or "User",
                    "email": user.email,
                    "role": profile.get("role", "user"),
                    "is_banned": False,
                },
                "keys": keys,
                "announcements": announcements,
            })

        except Exception as error:
            print("USER_API_ERROR:", repr(error))
            return respond(self, 500, {"success": False, "message": "Could not load your account. Check Vercel logs."})

    def do_POST(self):
        return respond(self, 405, {"success": False, "message": "Method not allowed."})
