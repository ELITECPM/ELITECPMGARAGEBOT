
from http.server import BaseHTTPRequestHandler
import json
import os

from appwrite.client import Client
from appwrite.services.account import Account
from appwrite.services.tables_db import TablesDB
from appwrite.query import Query


def send_json(handler, status, data):
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(json.dumps(data).encode())


class handler(BaseHTTPRequestHandler):

    def do_POST(self):
        try:
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                return send_json(self, 401, {
                    "success": False,
                    "message": "Login required."
                })

            jwt = auth[7:].strip()
            if not jwt:
                return send_json(self, 401, {
                    "success": False,
                    "message": "Invalid session."
                })

            endpoint = os.environ["APPWRITE_ENDPOINT"]
            project_id = os.environ["APPWRITE_PROJECT_ID"]
            api_key = os.environ["APPWRITE_API_KEY"]

            # Verify the signed-in Appwrite user using their JWT.
            user_client = Client()
            user_client.set_endpoint(endpoint)
            user_client.set_project(project_id)
            user_client.set_jwt(jwt)

            account = Account(user_client)
            user = account.get()
            user_id = user["$id"]

            # Read the user's role using the server API key.
            admin_client = Client()
            admin_client.set_endpoint(endpoint)
            admin_client.set_project(project_id)
            admin_client.set_key(api_key)

            tables = TablesDB(admin_client)

            result = tables.list_rows(
                database_id="6b1528d900133b7c47f4",
                table_id="6b152902003439e5ae00",
                queries=[
                    Query.equal("user_id", [user_id]),
                    Query.limit(1)
                ]
            )

            rows = result.get("rows", [])

            if not rows:
                return send_json(self, 403, {
                    "success": False,
                    "message": "No user role record found."
                })

            record = rows[0]

            if record.get("is_banned") is True:
                return send_json(self, 403, {
                    "success": False,
                    "message": "This account is banned."
                })

            if record.get("role") != "owner":
                return send_json(self, 403, {
                    "success": False,
                    "message": "Owner access required."
                })

            return send_json(self, 200, {
                "success": True,
                "role": "owner",
                "name": user.get("name", "")
            })

        except Exception:
            return send_json(self, 401, {
                "success": False,
                "message": "Authorization check failed."
            })
