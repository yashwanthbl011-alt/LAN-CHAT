"""
app.py - Main Flask + Flask-SocketIO server for the LAN-Based Chat Application.

Networking Architecture Overview
--------------------------------
1. Client-Server Model:
   One laptop acts as the central server running this Python process. All other
   laptops or phones on the same Local Area Network (LAN) act as clients by
   opening http://<server-IP>:5000 in their web browser.

2. TCP & Ports:
   Both HTTP (serving HTML/CSS/JS) and WebSockets (real-time chat) run on top
   of TCP (Transmission Control Protocol). TCP establishes a reliable, ordered,
   connection-oriented byte stream via a 3-way handshake (SYN, SYN-ACK, ACK).
   A TCP port (5000 here) identifies this specific chat service on the host OS.

3. WebSockets over TCP (via Flask-SocketIO):
   When a browser loads the chat page over HTTP, Socket.IO initiates a WebSocket
   connection by sending an HTTP/1.1 "Upgrade: websocket" request over TCP.
   Once upgraded, the same TCP socket remains open for full-duplex, low-latency
   bidirectional messaging without repeated HTTP polling overhead.

4. Threading Mode:
   `async_mode="threading"` uses standard OS threads so multiple clients can
   maintain simultaneous open TCP/WebSocket connections without blocking one
   another, requiring no external async brokers or C extensions on Windows/Linux.

5. 0.0.0.0 Binding & IP Addressing:
   Binding to `0.0.0.0` (the unspecified IPv4 wildcard address) instructs the OS
   to accept incoming TCP connections on ALL local network interfaces:
     - 127.0.0.1     (loopback, same machine only)
     - 192.168.43.x  (typical Android mobile hotspot subnet)
     - 172.20.10.x   (typical iPhone personal hotspot subnet)
     - 192.168.x.x   (typical Wi-Fi router / home or lab LAN subnet)
     - 10.x.x.x      (campus or enterprise Ethernet subnet)
"""

from datetime import datetime
import ipaddress
import os
import re
import secrets
import socket
from threading import Lock
from typing import Dict, List, Set

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_socketio import SocketIO, emit, join_room
from markupsafe import escape
import qrcode
from werkzeug.security import check_password_hash, generate_password_hash

import database

HOST = "0.0.0.0"
PORT = 5000
MAX_MESSAGE_LENGTH = 500
HISTORY_LIMIT = 100
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{2,30}$")

app = Flask(__name__)
# Secret key signs Flask session cookies so clients cannot tamper with user_id.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Threading mode runs WebSockets (via simple-websocket) and HTTP on top of TCP
# using OS threads, working reliably out of the box on both Windows and Linux.
socketio = SocketIO(
    app,
    async_mode="threading",
    cors_allowed_origins="*",
)

# Thread-safe tracking of connected Socket.IO session IDs (sids) per user.
# A user with 2 open browser tabs has 2 sids in online_users[username]; they
# only appear offline when their final tab disconnects.
clients_lock = Lock()
online_users: Dict[str, Set[str]] = {}
sid_to_user: Dict[str, str] = {}


def _is_usable_lan_ipv4(ip_str: str) -> bool:
    """Return True if ip_str is a valid non-loopback, non-link-local IPv4."""
    try:
        ip_obj = ipaddress.IPv4Address(ip_str)
    except ipaddress.AddressValueError:
        return False
    return not (ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_unspecified)


def _ip_priority(ip_str: str) -> tuple:
    """Rank hotspot and local LAN subnets highest for auto-detection."""
    if ip_str.startswith("192.168.43."):
        return (0, ip_str)  # Android hotspot
    if ip_str.startswith("172.20.10."):
        return (1, ip_str)  # iPhone hotspot
    if ip_str.startswith("192.168.137."):
        return (2, ip_str)  # Windows Mobile Hotspot
    if ip_str.startswith("192.168."):
        return (3, ip_str)  # Wi-Fi router / hotspot
    if ip_str.startswith("10."):
        return (4, ip_str)  # Lab / campus Ethernet
    if ip_str.startswith("172."):
        return (5, ip_str)  # Private 172.16.0.0/12 range
    return (6, ip_str)


def detect_lan_ips() -> List[str]:
    """
    Auto-detect all usable local IPv4 addresses without Internet access.

    Connecting a UDP socket does NOT send any packet over the network; it simply
    asks the operating system's routing table which local network interface
    would reach a given subnet. Combined with hostname resolution, this detects
    Android hotspots, iPhone hotspots, Windows hotspots, Wi-Fi routers, and
    wired Ethernet LANs.
    """
    found_ips: Set[str] = set()

    # Probe routing table for common LAN/hotspot gateways (zero network traffic).
    probe_targets = [
        ("192.168.43.1", 80),   # Android hotspot gateway
        ("172.20.10.1", 80),    # iPhone hotspot gateway
        ("192.168.137.1", 80),  # Windows Mobile Hotspot gateway
        ("192.168.1.1", 80),    # Common Wi-Fi router gateway
        ("10.255.255.255", 1),  # General default-route lookup
    ]
    for target_ip, target_port in probe_targets:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((target_ip, target_port))
            local_ip = sock.getsockname()[0]
            if _is_usable_lan_ipv4(local_ip):
                found_ips.add(local_ip)
        except OSError:
            pass
        finally:
            sock.close()

    # Also inspect all IPv4 addresses bound to the machine's hostname.
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            candidate = info[4][0]
            if _is_usable_lan_ipv4(candidate):
                found_ips.add(candidate)
    except OSError:
        pass

    if not found_ips:
        return ["127.0.0.1"]

    return sorted(found_ips, key=_ip_priority)


def generate_qr_svg(url: str) -> str:
    """
    Generate a crisp, self-contained inline SVG QR code for offline rendering.

    Uses pure Python (`qrcode` matrix) with zero external JS libraries or CDNs.
    """
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=1,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = len(matrix)

    path_parts = []
    for y, row in enumerate(matrix):
        for x, cell in enumerate(row):
            if cell:
                path_parts.append(f"M{x},{y}h1v1h-1z")

    path_data = "".join(path_parts)
    safe_url = escape(url)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'width="220" height="220" role="img" '
        f'aria-label="QR code for {safe_url}" shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="#ffffff"/>'
        f'<path d="{path_data}" fill="#0f172a"/>'
        f"</svg>"
    )


def user_room(user_id: int) -> str:
    """Private Socket.IO room scoped exclusively to one authenticated user."""
    return f"user:{user_id}"


def _broadcast_user_directory() -> None:
    """Push current online users and all registered usernames to all clients."""
    with clients_lock:
        current_online = sorted(online_users.keys(), key=str.lower)
    all_users = database.get_all_usernames()
    socketio.emit("online_users", {"users": current_online, "all_users": all_users})


def _validate_message_content(data):
    """Validate incoming message payload and return (content, error_message)."""
    if not isinstance(data, dict):
        return None, "Invalid message payload."
    raw_content = data.get("content", "")
    if not isinstance(raw_content, str):
        return None, "Message content must be text."
    content = raw_content.strip()
    if not content:
        return None, "Cannot send an empty message."
    if len(content) > MAX_MESSAGE_LENGTH:
        return None, f"Message cannot exceed {MAX_MESSAGE_LENGTH} characters."
    return content, None


def get_current_user():
    """Return the logged-in user dict from SQLite, or None if not logged in."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    user = database.get_user_by_id(user_id)
    if user is None:
        session.clear()
        return None
    return user


# ---------------------------------------------------------------------------
# HTTP Routes (Authentication, Chat UI, and /connect QR Page)
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    """Serve the main group chat page for authenticated users."""
    user = get_current_user()
    if user is None:
        return redirect(url_for("login"))
    return render_template(
        "chat.html",
        username=user["username"],
        max_length=MAX_MESSAGE_LENGTH,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an existing user and create an HTTP session."""
    if get_current_user() is not None:
        return redirect(url_for("index"))

    error = None
    username_input = ""

    if request.method == "POST":
        username_input = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username_input or not password:
            error = "Please enter both your username and password."
        else:
            user = database.get_user_by_username(username_input)
            if user is None or not check_password_hash(user["password_hash"], password):
                error = "Invalid username or password."
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                return redirect(url_for("index"))

    return render_template("login.html", error=error, username=username_input)


@app.route("/register", methods=["GET", "POST"])
def register():
    """Register a new user account with a salted Werkzeug password hash."""
    if get_current_user() is not None:
        return redirect(url_for("index"))

    error = None
    username_input = ""

    if request.method == "POST":
        username_input = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not USERNAME_PATTERN.match(username_input):
            error = (
                "Username must be 2–30 characters and contain only letters, "
                "numbers, underscores (_), hyphens (-), or dots (.)."
            )
        elif len(password) < 4 or len(password) > 128:
            error = "Password must be between 4 and 128 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            password_hash = generate_password_hash(password)
            created, db_error = database.create_user(username_input, password_hash)
            if not created:
                error = db_error or "Could not create account."
            else:
                _broadcast_user_directory()
                flash("Account created successfully! Please log in.", "success")
                return redirect(url_for("login"))

    return render_template("register.html", error=error, username=username_input)


@app.route("/logout")
def logout():
    """Clear the user's session cookie and redirect to the login page."""
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/connect")
def connect_page():
    """
    Serve an offline QR code and ready-to-type LAN URLs so classmates can join.

    Always prefers a real detected LAN IP over 127.0.0.1 so even if the host
    opened http://localhost:5000/connect, the QR code points to the network IP.
    """
    detected_ips = detect_lan_ips()
    urls = [f"http://{ip}:{PORT}" for ip in detected_ips]

    # If the page itself was opened via a non-loopback host IP, feature it first.
    host_only = request.host.split(":")[0]
    if _is_usable_lan_ipv4(host_only):
        primary_url = f"http://{host_only}:{PORT}"
        if primary_url not in urls:
            urls.insert(0, primary_url)
    else:
        primary_url = urls[0]

    qr_svg = generate_qr_svg(primary_url)
    return render_template(
        "connect.html",
        primary_url=primary_url,
        all_urls=urls,
        qr_svg=qr_svg,
        port=PORT,
        is_logged_in=(get_current_user() is not None),
    )


# ---------------------------------------------------------------------------
# Socket.IO Real-Time Events (WebSockets over TCP)
# ---------------------------------------------------------------------------


@socketio.on("connect")
def handle_connect():
    """Verify the user session, join personal room, load history, update presence."""
    user = get_current_user()
    if user is None:
        # Reject unauthenticated WebSocket connections.
        return False

    username = user["username"]
    sid = request.sid

    # Join a private Socket.IO room scoped exclusively to this user ID so
    # 1-to-1 private messages can be delivered to all of their open tabs
    # without ever broadcasting to other users.
    join_room(user_room(user["id"]))

    with clients_lock:
        was_offline = username not in online_users or len(online_users[username]) == 0
        online_users.setdefault(username, set()).add(sid)
        sid_to_user[sid] = username
        current_online = sorted(online_users.keys(), key=str.lower)

    all_users = database.get_all_usernames()

    # Load the last 100 group messages from SQLite only for this tab.
    recent_messages = database.get_recent_messages(HISTORY_LIMIT)
    emit("chat_history", {"messages": recent_messages}, to=sid)

    # Broadcast the updated online + registered user directory to all clients.
    emit(
        "online_users",
        {"users": current_online, "all_users": all_users},
        broadcast=True,
    )

    # Only announce "joined" when the user transitions from offline to online,
    # avoiding duplicate notices when opening multiple browser tabs.
    if was_offline:
        emit(
            "system_notice",
            {
                "message": f"{username} joined the chat",
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            },
            broadcast=True,
        )


@socketio.on("disconnect")
def handle_disconnect():
    """Remove this tab's sid and announce departure only on the user's last tab."""
    sid = request.sid
    left_username = None
    current_online: List[str] = []

    with clients_lock:
        username = sid_to_user.pop(sid, None)
        if username is not None and username in online_users:
            online_users[username].discard(sid)
            if len(online_users[username]) == 0:
                del online_users[username]
                left_username = username
            current_online = sorted(online_users.keys(), key=str.lower)

    if left_username is not None:
        all_users = database.get_all_usernames()
        emit(
            "online_users",
            {"users": current_online, "all_users": all_users},
            broadcast=True,
        )
        emit(
            "system_notice",
            {
                "message": f"{left_username} left the chat",
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            },
            broadcast=True,
        )


@socketio.on("load_group_history")
def handle_load_group_history():
    """Send the latest 100 group messages to the requesting tab."""
    user = get_current_user()
    if user is None:
        emit("error_notice", {"message": "Session expired. Please log in again."}, to=request.sid)
        return
    recent_messages = database.get_recent_messages(HISTORY_LIMIT)
    emit("chat_history", {"messages": recent_messages}, to=request.sid)


@socketio.on("load_private_history")
def handle_load_private_history(data):
    """Send the latest 100 private messages strictly between current user and peer."""
    user = get_current_user()
    if user is None:
        emit("error_notice", {"message": "Session expired. Please log in again."}, to=request.sid)
        return

    peer_username = data.get("peer", "").strip() if isinstance(data, dict) and isinstance(data.get("peer"), str) else ""
    if not peer_username:
        emit("error_notice", {"message": "Invalid recipient selected."}, to=request.sid)
        return

    peer = database.get_user_by_username(peer_username)
    if peer is None or peer["id"] == user["id"]:
        emit("error_notice", {"message": "Selected user not found."}, to=request.sid)
        return

    messages = database.get_private_messages(user["id"], peer["id"], HISTORY_LIMIT)
    emit(
        "private_history",
        {"peer": peer["username"], "messages": messages},
        to=request.sid,
    )


@socketio.on("send_message")
def handle_send_message(data):
    """Validate, persist, and broadcast a new group chat message in real time."""
    user = get_current_user()
    if user is None:
        emit("error_notice", {"message": "Session expired. Please log in again."}, to=request.sid)
        return

    content, validation_error = _validate_message_content(data)
    if validation_error:
        emit("error_notice", {"message": validation_error}, to=request.sid)
        return

    saved_msg = database.save_message(user["id"], content)
    # Broadcast to every connected client; clients HTML-escape before rendering.
    emit("new_message", saved_msg, broadcast=True)


@socketio.on("send_private_message")
def handle_send_private_message(data):
    """Validate, persist, and deliver a private message ONLY to sender and recipient."""
    user = get_current_user()
    if user is None:
        emit("error_notice", {"message": "Session expired. Please log in again."}, to=request.sid)
        return

    content, validation_error = _validate_message_content(data)
    if validation_error:
        emit("error_notice", {"message": validation_error}, to=request.sid)
        return

    raw_recipient = data.get("recipient", "")
    recipient_username = raw_recipient.strip() if isinstance(raw_recipient, str) else ""
    if not recipient_username:
        emit("error_notice", {"message": "Please select a recipient."}, to=request.sid)
        return

    recipient = database.get_user_by_username(recipient_username)
    if recipient is None:
        emit("error_notice", {"message": "Recipient user not found."}, to=request.sid)
        return

    if recipient["id"] == user["id"]:
        emit("error_notice", {"message": "Cannot send a private message to yourself."}, to=request.sid)
        return

    saved_pm = database.save_private_message(user["id"], recipient["id"], content)

    # Deliver ONLY to the sender's private room and the recipient's private room.
    # No other connected user receives this event.
    emit("new_private_message", saved_pm, to=user_room(user["id"]))
    emit("new_private_message", saved_pm, to=user_room(recipient["id"]))


def print_startup_banner() -> None:
    """Print detected LAN URLs and connection instructions to the terminal."""
    detected_ips = detect_lan_ips()
    primary_ip = detected_ips[0]

    print("\n" + "=" * 64)
    print("  LAN-Based Chat Application for a Computer Laboratory")
    print("=" * 64)
    print(f"  Listening on   : {HOST}:{PORT} (all network interfaces)")
    print(f"  Primary URL    : http://{primary_ip}:{PORT}")
    print(f"  QR Connect Page: http://{primary_ip}:{PORT}/connect")
    if len(detected_ips) > 1:
        print("  Other Detected Interfaces:")
        for extra_ip in detected_ips[1:]:
            print(f"                 - http://{extra_ip}:{PORT}")
    if primary_ip == "127.0.0.1":
        print("  [!] No external LAN/hotspot IP detected yet.")
        print("      Connect to a Mobile Hotspot, Wi-Fi, or Ethernet and restart.")
    print("-" * 64)
    print("  Share the Primary URL or open /connect for a scannable QR code.")
    print("  Press Ctrl+C to stop the server.")
    print("=" * 64 + "\n")


if __name__ == "__main__":
    database.init_db()
    print_startup_banner()
    socketio.run(
        app,
        host=HOST,
        port=PORT,
        debug=False,
        allow_unsafe_werkzeug=True,
    )
