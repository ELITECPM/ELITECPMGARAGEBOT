from http.server import BaseHTTPRequestHandler
from datetime import datetime, timedelta, timezone
import json
import os
import secrets

from appwrite.client import Client
from appwrite.services.account import Account
from appwrite.services.tables_db import TablesDB
from appwrite.query import Query

DATABASE_ID = "6b1528d900133b7c47f4"
TABLES = {
    "users": "6b152902003439e5ae00",
    "keys": "6b152a21002fe337a353",
    "announcements": "6b152d7c0009fce67cf4",
    "logs": "6b152e6c0037f5c305c9",
}


def respond(h, status, payload):
    body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
    h.send_response(status)
    h.send_header("Content-Type", "application/json; charset=utf-8")
    h.send_header("Cache-Control", "no-store")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


def read_body(h):
    size = int(h.headers.get("Content-Length", "0") or 0)
    if size > 20000:
        raise ValueError("Request is too large.")
    raw = h.rfile.read(size) if size else b"{}"
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Invalid request body.")
    return data


def row_dict(row):
    data = dict(row.data or {})
    data["$id"] = row.id
    return data


class handler(BaseHTTPRequestHandler):
    def _setup(self):
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or not auth[7:].strip():
            raise PermissionError("Please sign in again.")

        endpoint = os.environ["APPWRITE_ENDPOINT"]
        project_id = os.environ["APPWRITE_PROJECT_ID"]
        api_key = os.environ["APPWRITE_API_KEY"]

        user_client = Client()
        user_client.set_endpoint(endpoint)
        user_client.set_project(project_id)
        user_client.set_jwt(auth[7:].strip())
        user = Account(user_client).get()

        admin_client = Client()
        admin_client.set_endpoint(endpoint)
        admin_client.set_project(project_id)
        admin_client.set_key(api_key)
        tables = TablesDB(admin_client)

        result = tables.list_rows(
            database_id=DATABASE_ID,
            table_id=TABLES["users"],
            queries=[Query.equal("user_id", [user.id]), Query.limit(1)],
            ttl=0,
        )
        rows = result.rows
        if not rows:
            raise PermissionError("No website profile exists for this account.")
        profile_row = rows[0]
        profile = dict(profile_row.data or {})
        if profile.get("is_banned") is True:
            raise PermissionError("This website account is suspended.")
        if profile.get("role") != "owner":
            raise PermissionError("Owner access required.")

        return tables, user, profile

    def _log(self, tables, actor, action, details):
        tables.create_row(
            database_id=DATABASE_ID,
            table_id=TABLES["logs"],
            row_id=secrets.token_hex(16),
            data={
                "action": action[:255],
                "performed_by": (actor.name or actor.email or actor.id)[:255],
                "details": details[:2000],
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def _list(self, tables, table_name, limit=100):
        result = tables.list_rows(
            database_id=DATABASE_ID,
            table_id=TABLES[table_name],
            queries=[Query.limit(limit)],
            ttl=0,
        )
        return [row_dict(row) for row in result.rows]

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        try:
            tables, user, profile = self._setup()
            action = self.path.split("?", 1)[0].rstrip("/").split("/")[-1]
            if action not in ("admin_api", ""):
                return respond(self, 404, {"success": False, "message": "Unknown endpoint."})

            users = self._list(tables, "users")
            keys = self._list(tables, "keys")
            announcements = self._list(tables, "announcements")
            logs = self._list(tables, "logs")

            return respond(self, 200, {
                "success": True,
                "owner": {"id": user.id, "name": user.name or "Owner"},
                "stats": {
                    "users": len(users),
                    "active_users": sum(1 for x in users if not x.get("is_banned")),
                    "keys": len(keys),
                    "active_keys": sum(1 for x in keys if x.get("is_active") is True),
                    "announcements": sum(1 for x in announcements if x.get("is_active") is True),
                },
                "users": users,
                "keys": keys,
                "announcements": announcements,
                "logs": logs[-100:],
            })
        except PermissionError as error:
            return respond(self, 403, {"success": False, "message": str(error)})
        except Exception as error:
            print("ADMIN_API_GET_ERROR:", repr(error))
            return respond(self, 500, {"success": False, "message": "Could not load admin data. Check Vercel logs."})

    def do_POST(self):
        try:
            tables, user, profile = self._setup()
            body = read_body(self)
            action = str(body.get("action", "")).strip()

            if action == "set_user_ban":
                target_id = str(body.get("user_id", "")).strip()
                banned = body.get("banned")
                if not target_id or not isinstance(banned, bool):
                    return respond(self, 400, {"success": False, "message": "User ID and ban status are required."})
                result = tables.list_rows(
                    database_id=DATABASE_ID,
                    table_id=TABLES["users"],
                    queries=[Query.equal("user_id", [target_id]), Query.limit(1)],
                    ttl=0,
                )
                if not result.rows:
                    return respond(self, 404, {"success": False, "message": "User profile not found."})
                target = result.rows[0]
                if (target.data or {}).get("role") == "owner":
                    return respond(self, 403, {"success": False, "message": "The Owner account cannot be suspended here."})
                tables.update_row(DATABASE_ID, TABLES["users"], target.id, {"is_banned": banned})
                self._log(tables, user, "USER_BAN" if banned else "USER_UNBAN", "User ID: " + target_id)
                return respond(self, 200, {"success": True, "message": "User status updated."})

            if action == "create_key":
                key_type = str(body.get("key_type", "7_days")).strip()
                durations = {"1_day": 1, "7_days": 7, "30_days": 30}
                if key_type not in ("lifetime",) and key_type not in durations:
                    return respond(self, 400, {"success": False, "message": "Choose 1_day, 7_days, 30_days or lifetime."})
                assigned = str(body.get("assigned_to", "")).strip()[:255]
                code = "ELITE-" + secrets.token_hex(10).upper()
                data = {"key_code": code, "is_active": True, "key_type": key_type}
                if assigned:
                    data["asigned_to"] = assigned
                if key_type in durations:
                    data["expires_at"] = (datetime.now(timezone.utc) + timedelta(days=durations[key_type])).isoformat()
                tables.create_row(DATABASE_ID, TABLES["keys"], code, data)
                self._log(tables, user, "KEY_CREATED", "Type: " + key_type + "; assigned: " + (assigned or "unassigned"))
                return respond(self, 200, {"success": True, "key": data})

            if action == "set_key_status":
                key_id = str(body.get("key_id", "")).strip()
                active = body.get("active")
                if not key_id or not isinstance(active, bool):
                    return respond(self, 400, {"success": False, "message": "Key ID and status are required."})
                tables.update_row(DATABASE_ID, TABLES["keys"], key_id, {"is_active": active})
                self._log(tables, user, "KEY_ENABLED" if active else "KEY_REVOKED", "Key row: " + key_id)
                return respond(self, 200, {"success": True, "message": "Key status updated."})

            if action == "broadcast":
                title = str(body.get("title", "")).strip()
                message = str(body.get("message", "")).strip()
                if not title or not message or len(title) > 150 or len(message) > 2000:
                    return respond(self, 400, {"success": False, "message": "Enter a title and message within the allowed lengths."})
                tables.create_row(
                    DATABASE_ID, TABLES["announcements"], secrets.token_hex(16),
                    {"title": title, "message": message, "created_by": user.id, "is_active": True},
                )
                self._log(tables, user, "ANNOUNCEMENT_POSTED", title)
                return respond(self, 200, {"success": True, "message": "Announcement published."})

            if action == "set_announcement_status":
                announcement_id = str(body.get("announcement_id", "")).strip()
                active = body.get("active")
                if not announcement_id or not isinstance(active, bool):
                    return respond(self, 400, {"success": False, "message": "Announcement ID and status are required."})
                tables.update_row(DATABASE_ID, TABLES["announcements"], announcement_id, {"is_active": active})
                self._log(tables, user, "ANNOUNCEMENT_STATUS", announcement_id)
                return respond(self, 200, {"success": True, "message": "Announcement status updated."})

            return respond(self, 400, {"success": False, "message": "Unknown admin action."})

        except PermissionError as error:
            return respond(self, 403, {"success": False, "message": str(error)})
        except ValueError as error:
            return respond(self, 400, {"success": False, "message": str(error)})
        except Exception as error:
            print("ADMIN_API_POST_ERROR:", repr(error))
            return respond(self, 500, {"success": False, "message": "Admin action failed. Check Vercel logs."})
