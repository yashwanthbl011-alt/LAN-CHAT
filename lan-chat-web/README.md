# LAN-Based Chat Application for a Computer Laboratory

A real-time, offline-capable web chat application designed for a college Computer Networks laboratory. Any laptop or phone connected to the **same local network** (mobile phone hotspot, Wi-Fi router, or wired Ethernet LAN) can open the chat in a standard web browser and exchange messages in real time **without Internet access or mobile data**.

---

## Architecture & Networking Concepts

- **Client-Server Architecture:** One laptop runs the Python server (`app.py`). All other laptops/phones act as clients using any web browser (no client software installation required).
- **TCP Transport (Port 5000):** Both HTTP (serving HTML/CSS/JS) and WebSockets run on top of **TCP** (`SOCK_STREAM`), which provides reliable, ordered, connection-oriented delivery via a 3-way handshake (`SYN`, `SYN-ACK`, `ACK`).
- **WebSockets over TCP (`Flask-SocketIO`):** When the browser loads the chat page, Socket.IO performs an HTTP/1.1 `Upgrade: websocket` handshake over the TCP socket. Once upgraded, messages flow in full duplex with low latency without repeated HTTP polling.
- **Threading Mode:** `Flask-SocketIO` runs with `async_mode="threading"` so the server handles multiple concurrent client TCP/WebSocket connections via OS threads.
- **`0.0.0.0` Wildcard Binding:** The server binds to `0.0.0.0:5000`, telling the OS to accept connections on every active network interface (hotspot Wi-Fi, Ethernet, and `127.0.0.1` loopback).
- **Zero Internet Dependencies:** All CSS, JavaScript (`static/js/socket.io.min.js`), inline favicons, and inline SVG QR code generation (`/connect`) are bundled locally—the app works completely offline on any hotspot, router, Ethernet LAN, or `127.0.0.1` loopback.
- **Private 1-to-1 Messaging:** In addition to `# Lab Group Chat`, clicking any user in the sidebar opens a private conversation stored in `private_messages` and delivered exclusively via user-scoped Socket.IO rooms (`user:<id>`), so third parties never receive or see those messages.
- **Security & Validation:** Passwords are salted and hashed with `werkzeug.security`, SQL queries use parameterized `?` placeholders in SQLite (`chat.db`), messages are capped at 500 characters, empty messages are blocked, and all rendered output is HTML-escaped to prevent XSS.

---

## Folder Structure

```text
lan-chat-web/
  app.py
  database.py
  requirements.txt
  chat.db                  # Auto-created on first server startup
  templates/
    login.html
    register.html
    chat.html
    connect.html
  static/
    css/
      style.css
    js/
      chat.js
      socket.io.min.js
  README.md
```

---

## Installation & Running the Server

### Prerequisites
- Python **3.10+** installed on the server laptop (`python --version` or `python3 --version`)
- Client laptops/phones only need a modern web browser (Chrome, Edge, Firefox, Safari)

### 1. Install Dependencies
Open a terminal inside `lan-chat-web/`:

```bash
pip install -r requirements.txt
```
*(On Linux, use `pip3 install -r requirements.txt` or a virtual environment if required by your distro.)*

### 2. Start the Server
```bash
python app.py
```
On startup, the server creates `chat.db` automatically, detects its current LAN IPv4 address, and prints a ready-to-type URL:

```text
================================================================
  LAN-Based Chat Application for a Computer Laboratory
================================================================
  Listening on   : 0.0.0.0:5000 (all network interfaces)
  Primary URL    : http://192.168.43.12:5000
  QR Connect Page: http://192.168.43.12:5000/connect
----------------------------------------------------------------
  Share the Primary URL or open /connect for a scannable QR code.
  Press Ctrl+C to stop the server.
================================================================
```

Open `http://<server-IP>:5000/connect` on the server laptop to display a **QR code** that classmates can scan with their phones, or type the printed URL into any client laptop's browser.

---

## Finding the Server IP Manually

If the server laptop has multiple network adapters (for example, both Ethernet and Wi-Fi), verify which IP belongs to your shared lab network:

### Windows (`ipconfig`)
1. Open **Command Prompt** or **PowerShell** and run:
   ```cmd
   ipconfig
   ```
2. Look under **Wireless LAN adapter Wi-Fi** (for hotspot/Wi-Fi) or **Ethernet adapter** (for wired LAN) and find the **IPv4 Address**:
   - Android hotspot: typically `192.168.43.x`
   - iPhone hotspot: typically `172.20.10.x`
   - Wi-Fi router / Windows hotspot: typically `192.168.x.x` or `10.x.x.x`

### Linux (`ip a`)
1. Open a terminal and run:
   ```bash
   ip a
   ```
2. Look for your active wireless interface (`wlan0`, `wlp2s0`, etc.) or wired interface (`eth0`, `enp3s0`, etc.) and check the `inet` IPv4 address (for example `inet 192.168.43.12/24`).

---

## Network Connection Guides (Offline)

### Option A: Mobile Phone Hotspot (Primary Lab Scenario — No Internet Needed)
1. **Turn OFF Mobile Data** on the phone (optional, proves the chat works 100% offline) and turn **ON Portable Hotspot / Personal Hotspot**.
2. Connect the **server laptop** and all **client laptops** to that same phone hotspot Wi-Fi.
3. On the server laptop, run `python app.py` and note the printed URL (for example `http://192.168.43.12:5000` on Android or `http://172.20.10.3:5000` on iPhone).
4. On each client laptop, open a browser and visit `http://<server-IP>:5000` (or scan `/connect`).
5. Register an account, log in, and chat in real time.

### Option B: Wi-Fi Router (No Internet Required)
1. Connect all laptops to the **same Wi-Fi SSID** on the lab router (the router does not need an Internet/WAN cable).
2. Run `python app.py` on the server laptop.
3. Clients open `http://<server-IP>:5000` (typically `192.168.0.x` or `192.168.1.x`).

### Option C: Wired Ethernet LAN
1. Connect all laptops via Ethernet cables to the **same Ethernet switch/router** (or a direct Ethernet cable between two laptops with static IPs on the same subnet, such as `192.168.100.1` and `192.168.100.2` with mask `255.255.255.0`).
2. Start `python app.py` on the server laptop.
3. Clients open `http://<server-IP>:5000`.

---

## Troubleshooting

1. **Client cannot reach `http://<server-IP>:5000` — Test with `ping` first:**
   On a client laptop, run:
   ```bash
   ping <server-IP>
   ```
   - If `ping` fails with *Request timed out* or *Destination host unreachable*, check the firewall, Windows network profile, and hotspot isolation items below.

2. **Firewall blocking TCP Port 5000:**
   - **Windows (PowerShell as Administrator):**
     ```powershell
     New-NetFirewallRule -DisplayName "LAN Lab Chat Port 5000" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow
     ```
   - **Linux (`ufw`):**
     ```bash
     sudo ufw allow 5000/tcp
     ```

3. **Windows Network Profile set to "Public":**
   Windows blocks incoming connections by default on **Public** Wi-Fi/hotspot networks.
   - Open **Settings → Network & internet → Wi-Fi → (Hotspot name)** and change **Network profile type** from **Public** to **Private**.

4. **Hotspot AP / Client Isolation:**
   Some phone hotspots or campus Wi-Fi networks enable **AP Isolation / Client Isolation**, which prevents devices on the same Wi-Fi from talking directly to each other.
   - If `ping <server-IP>` fails even with the firewall disabled, check the phone's hotspot settings (or switch to a different phone hotspot / Wi-Fi router without client isolation, or run the server on a Windows Mobile Hotspot).

5. **Different Subnets or Guest Wi-Fi:**
   All laptops must share the **same subnet** (for example `192.168.43.12` and `192.168.43.45` with mask `255.255.255.0`). Guest Wi-Fi networks usually block peer-to-peer LAN traffic and isolate clients onto separate VLANs/subnets.

6. **Hotspot Reconnected and IP Changed:**
   DHCP leases on mobile hotspots often assign a new IP when a hotspot restarts or a laptop reconnects.
   - Restart `python app.py` (or run `ipconfig` / `ip a`) to view the newly assigned IP, and have clients open the updated URL. (If the network briefly drops without changing the server IP, the browser client displays a **"Reconnecting..."** banner and automatically resumes.)

---

## Manual Test Plan (1 Phone Hotspot + 3 Laptops, Offline)

**Hardware:** 1 smartphone (mobile data OFF, Wi-Fi hotspot ON) + 3 laptops (Laptop A = Server, Laptop B = Client 1, Laptop C = Client 2).

1. **Offline Network Setup:**
   - Turn **OFF** mobile data and Wi-Fi-calling/Internet on the phone; turn **ON** its Wi-Fi hotspot.
   - Connect Laptop A, Laptop B, and Laptop C to the phone hotspot. Confirm no browser can load external websites.
2. **Server Startup:**
   - On Laptop A, run `python app.py`. Verify `chat.db` is created and a hotspot IP URL (e.g., `http://192.168.43.x:5000`) is printed.
   - Open `http://<server-IP>:5000/connect` on Laptop A and verify the QR code renders cleanly.
3. **Registration & Authentication:**
   - On Laptop A, Laptop B, and Laptop C, open `http://<server-IP>:5000`.
   - Register 3 distinct users (`alice`, `bob`, `carol`). Verify duplicate username registration is rejected and mismatched passwords are blocked.
   - Log in with all 3 users.
4. **Real-Time Group Messaging & Presence:**
   - Verify all 3 users appear in the **Online Users** sidebar and `"joined the chat"` system notices appear.
   - Send messages simultaneously from Laptops A, B, and C. Confirm instant delivery, correct sender names, timestamps, right-alignment for own messages, and left-alignment for others.
5. **Private 1-to-1 Messaging Isolation:**
   - On Laptop A (`alice`), click `bob` under **Private Chat** in the sidebar and send a private message.
   - Confirm `bob` (Laptop B) receives it under his private chat with `alice` (or sees an unread badge if he is viewing `# Lab Group Chat`), and confirm `carol` (Laptop C) does **not** receive or see the private message anywhere.
6. **Multi-Tab & Reconnect Behavior:**
   - Open a second tab on Laptop B logged in as `bob`. Close one tab and confirm `bob` stays online with **no** premature `"left the chat"` notice; close the second tab and confirm `bob` disappears and `"bob left the chat"` appears.
   - Briefly toggle Wi-Fi off/on on Laptop C (keeping the same IP): confirm the `"Reconnecting..."` banner appears and disappears automatically once reconnected.
7. **Validation & Persistence:**
   - Try sending spaces only (blocked), > 500 characters (blocked), and `<script>alert(1)</script>` (rendered safely as literal text).
   - Refresh Laptop B or log out and back in: verify the last 100 group and private messages reload from `chat.db`.

---

## Future Enhancements

- **Read Receipts & Typing Indicators:** Real-time "typing..." and "seen" indicators for group and private chats.
- **LAN File & Code Snippet Sharing:** Upload and share lab assignments, screenshots, or `.py`/`.txt` files over local HTTP with size/type validation.
- **HTTPS / WSS Encryption:** Self-signed local TLS certificate (`ssl_context`) so traffic on shared lab Wi-Fi is encrypted end-to-end.
- **Admin / Moderator Panel:** Instructor controls to mute/kick users, clear rooms, export chat logs, or manage registered accounts.
