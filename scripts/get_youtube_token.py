#!/usr/bin/env python3
"""One-time helper: get a YouTube refresh token for the GitHub publisher.

Run on your own PC:  python get_youtube_token.py
It asks for the Desktop OAuth client ID and secret (Google Cloud project
aime-media-automation > APIs & Services > Credentials > + Create credentials >
OAuth client ID > Desktop app), opens your browser to sign in as the Kitchen Bite
Club channel, then prints the refresh token. Paste the three values into GitHub >
Settings > Secrets and variables > Actions as YT_CLIENT_ID, YT_CLIENT_SECRET and
YT_REFRESH_TOKEN. Nothing is sent anywhere except Google.
"""
import http.server
import json
import secrets
import urllib.parse
import urllib.request
import webbrowser

SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube"
PORT = 8765
REDIRECT = f"http://127.0.0.1:{PORT}"

client_id = input("Desktop client ID: ").strip()
client_secret = input("Desktop client secret: ").strip()
state = secrets.token_urlsafe(16)
url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
    "client_id": client_id, "redirect_uri": REDIRECT, "response_type": "code",
    "scope": SCOPES, "access_type": "offline", "prompt": "consent", "state": state})
code_box = {}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if q.get("state", [""])[0] == state and "code" in q:
            code_box["code"] = q["code"][0]
            msg = "Done - you can close this tab and go back to the window."
        else:
            msg = "Something went wrong - try again."
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(msg.encode())

    def log_message(self, *a):
        pass


print("\nOpening your browser. Sign in and choose the Kitchen Bite Club channel...")
webbrowser.open(url)
srv = http.server.HTTPServer(("127.0.0.1", PORT), H)
while "code" not in code_box:
    srv.handle_request()
data = urllib.parse.urlencode({"code": code_box["code"], "client_id": client_id,
                               "client_secret": client_secret, "redirect_uri": REDIRECT,
                               "grant_type": "authorization_code"}).encode()
tok = json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", data))
print("\nYT_REFRESH_TOKEN (copy everything on the next line):\n")
print(tok.get("refresh_token", "No refresh token returned - remove the app's access at myaccount.google.com/permissions and run again."))
input("\nPress Enter to close.")
