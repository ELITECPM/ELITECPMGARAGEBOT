
import os
import json
from http.server import BaseHTTPRequestHandler
from appwrite.client import Client
from appwrite.services.tables_db import TablesDB

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            client = Client()
            client.set_endpoint(os.environ["APPWRITE_ENDPOINT"])
            client.set_project(os.environ["APPWRITE_PROJECT_ID"])
            client.set_key(os.environ["APPWRITE_API_KEY"])

            db = TablesDB(client).get(
                database_id="6b1528d900133b7c47f4"
            )

            response = {
                "status": "connected",
                "website": "ELITE CPM GARAGE",
                "backend": "Python",
                "database": "online"
            }
            self.send_response(200)

        except Exception:
            response = {
                "status": "error",
                "message": "Appwrite connection failed"
            }
            self.send_response(500)

        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(response).encode())
