/**
 * chat.js - Real-time WebSocket client for LAN Lab Chat (Group & Private 1-to-1)
 *
 * Connects to the same host and port that served this page (relative io()
 * connection, never a hard-coded IP), automatically handles reconnections when
 * mobile hotspots drop or renew IPs, routes private 1-to-1 messages strictly in
 * private conversations, and escapes all rendered text to prevent XSS.
 */

(function () {
  "use strict";

  const body = document.body;
  const currentUsername = body.dataset.username || "";
  const maxLength = parseInt(body.dataset.maxLength || "500", 10);

  const messagesContainer = document.getElementById("messages-container");
  const emptyState = document.getElementById("empty-state");
  const messageForm = document.getElementById("message-form");
  const messageInput = document.getElementById("message-input");
  const charCounter = document.getElementById("char-counter");
  const sendBtn = document.getElementById("send-btn");
  const onlineUsersList = document.getElementById("online-users-list");
  const onlineCount = document.getElementById("online-count");
  const mobileOnlineCount = document.getElementById("mobile-online-count");
  const connectionPill = document.getElementById("connection-pill");
  const reconnectBanner = document.getElementById("reconnect-banner");
  const errorToast = document.getElementById("error-toast");
  const toggleSidebarBtn = document.getElementById("toggle-sidebar-btn");
  const usersSidebar = document.getElementById("users-sidebar");
  const sidebarBackdrop = document.getElementById("sidebar-backdrop");

  const channelGroupBtn = document.getElementById("channel-group-btn");
  const groupUnreadBadge = document.getElementById("group-unread-badge");
  const chatModeBadge = document.getElementById("chat-mode-badge");
  const chatHeaderTitle = document.getElementById("chat-header-title");
  const chatHeaderSubtitle = document.getElementById("chat-header-subtitle");

  // null = public "# Lab Group Chat"; string = private 1-to-1 chat with that user
  let activePeer = null;
  let lastOnlineUsers = [];
  let lastAllUsers = [];
  let groupUnreadCount = 0;
  const unreadCounts = Object.create(null);
  let errorTimeoutId = null;

  /**
   * HTML-escape utility for defense-in-depth against Cross-Site Scripting (XSS).
   * In addition, all DOM text nodes below use .textContent rather than innerHTML.
   */
  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatTimestamp(ts) {
    if (!ts) return "";
    const parts = String(ts).split(" ");
    if (parts.length === 2 && parts[1].length >= 5) {
      return parts[1].slice(0, 5);
    }
    return String(ts);
  }

  function scrollToBottom() {
    messagesContainer.scrollTop = messagesContainer.scrollHeight;
  }

  function isNearBottom() {
    const threshold = 120;
    return (
      messagesContainer.scrollHeight -
        messagesContainer.scrollTop -
        messagesContainer.clientHeight <
      threshold
    );
  }

  function showError(message) {
    errorToast.textContent = message;
    errorToast.classList.remove("hidden");
    if (errorTimeoutId) {
      clearTimeout(errorTimeoutId);
    }
    errorTimeoutId = setTimeout(function () {
      errorToast.classList.add("hidden");
    }, 4000);
  }

  function updateEmptyState() {
    const hasItems = messagesContainer.querySelector(".message-row, .system-notice");
    if (emptyState) {
      emptyState.classList.toggle("hidden", Boolean(hasItems));
      if (!hasItems) {
        emptyState.textContent = activePeer
          ? "No private messages with " + activePeer + " yet. Say hello!"
          : "No messages yet. Say hello to the lab!";
      }
    }
  }

  function clearMessagesView() {
    const existing = messagesContainer.querySelectorAll(
      ".message-row, .system-notice"
    );
    existing.forEach(function (node) {
      node.remove();
    });
    updateEmptyState();
  }

  function createMessageElement(senderUsername, content, timestamp) {
    const isOwn = senderUsername === currentUsername;

    const row = document.createElement("div");
    row.className = "message-row " + (isOwn ? "own" : "other");

    const meta = document.createElement("div");
    meta.className = "message-meta";

    const senderEl = document.createElement("span");
    senderEl.className = "message-sender";
    senderEl.textContent = isOwn ? "You" : senderUsername;

    const timeEl = document.createElement("span");
    timeEl.className = "message-time";
    timeEl.textContent = formatTimestamp(timestamp);
    if (timestamp) {
      timeEl.title = timestamp;
    }

    meta.appendChild(senderEl);
    meta.appendChild(timeEl);

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    // Use textContent (plus escapeHtml parity) so raw HTML/JS never executes.
    bubble.textContent = content;
    bubble.dataset.escaped = escapeHtml(content);

    row.appendChild(meta);
    row.appendChild(bubble);
    return row;
  }

  function appendSystemNotice(text, timestamp) {
    const notice = document.createElement("div");
    notice.className = "system-notice";
    const timeLabel = formatTimestamp(timestamp);
    notice.textContent = timeLabel ? text + " · " + timeLabel : text;
    if (timestamp) {
      notice.title = timestamp;
    }

    const shouldScroll = isNearBottom();
    messagesContainer.appendChild(notice);
    updateEmptyState();
    if (shouldScroll) {
      scrollToBottom();
    }
  }

  function updateChatHeaderAndBadges() {
    if (groupUnreadBadge) {
      groupUnreadBadge.textContent = String(groupUnreadCount);
      groupUnreadBadge.classList.toggle("hidden", groupUnreadCount === 0);
    }

    if (channelGroupBtn) {
      channelGroupBtn.classList.toggle("active", activePeer === null);
    }

    if (activePeer === null) {
      chatModeBadge.textContent = "GROUP";
      chatModeBadge.classList.remove("mode-private");
      chatModeBadge.classList.add("mode-group");
      chatHeaderTitle.textContent = "# Lab Group Chat";
      chatHeaderSubtitle.textContent =
        "Messages here are visible to everyone in the laboratory";
      messageInput.placeholder =
        "Message # Lab Group Chat (Enter to send, Shift+Enter for new line)...";
    } else {
      const isPeerOnline = lastOnlineUsers.indexOf(activePeer) !== -1;
      chatModeBadge.textContent = "PRIVATE";
      chatModeBadge.classList.remove("mode-group");
      chatModeBadge.classList.add("mode-private");
      chatHeaderTitle.textContent = activePeer;
      chatHeaderSubtitle.textContent =
        "Private 1-to-1 chat — visible only to you and " +
        activePeer +
        (isPeerOnline ? " (online)" : " (offline)");
      messageInput.placeholder =
        "Private message to " + activePeer + " (Enter to send)...";
    }
  }

  function renderUserDirectory(onlineList, allList) {
    lastOnlineUsers = Array.isArray(onlineList) ? onlineList : [];
    const mergedSet = new Set(lastOnlineUsers);
    if (Array.isArray(allList)) {
      allList.forEach(function (u) {
        mergedSet.add(u);
      });
    }
    lastAllUsers = Array.from(mergedSet);

    const onlineSet = new Set(lastOnlineUsers);
    onlineCount.textContent = String(lastOnlineUsers.length);
    if (mobileOnlineCount) {
      mobileOnlineCount.textContent = String(lastOnlineUsers.length);
    }

    // Sort: online users first (alphabetical), then offline registered users.
    const sortedUsers = lastAllUsers.slice().sort(function (a, b) {
      const aOnline = onlineSet.has(a);
      const bOnline = onlineSet.has(b);
      if (aOnline !== bOnline) {
        return aOnline ? -1 : 1;
      }
      return a.toLowerCase().localeCompare(b.toLowerCase());
    });

    onlineUsersList.innerHTML = "";

    sortedUsers.forEach(function (username) {
      const li = document.createElement("li");
      const isSelf = username === currentUsername;
      const isOnline = onlineSet.has(username);

      if (isSelf) {
        li.className = "user-item is-self";

        const dot = document.createElement("span");
        dot.className = isOnline ? "online-dot" : "offline-dot";
        dot.setAttribute("aria-hidden", "true");

        const nameSpan = document.createElement("span");
        nameSpan.className = "user-name-text";
        nameSpan.textContent = username;

        const tag = document.createElement("span");
        tag.className = "self-tag";
        tag.textContent = "(you)";

        li.appendChild(dot);
        li.appendChild(nameSpan);
        li.appendChild(tag);
      } else {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "user-btn" + (activePeer === username ? " active" : "");
        btn.title = "Open private chat with " + username;

        const dot = document.createElement("span");
        dot.className = isOnline ? "online-dot" : "offline-dot";
        dot.setAttribute("aria-hidden", "true");

        const nameSpan = document.createElement("span");
        nameSpan.className = "user-name-text";
        nameSpan.textContent = username;

        btn.appendChild(dot);
        btn.appendChild(nameSpan);

        const unread = unreadCounts[username] || 0;
        if (unread > 0) {
          const badge = document.createElement("span");
          badge.className = "unread-badge";
          badge.textContent = String(unread);
          btn.appendChild(badge);
        } else if (!isOnline) {
          const statusLabel = document.createElement("span");
          statusLabel.className = "user-status-label";
          statusLabel.textContent = "offline";
          btn.appendChild(statusLabel);
        }

        btn.addEventListener("click", function () {
          switchToPrivateChat(username);
        });

        li.appendChild(btn);
      }

      onlineUsersList.appendChild(li);
    });

    updateChatHeaderAndBadges();
  }

  function switchToGroupChat() {
    activePeer = null;
    groupUnreadCount = 0;
    clearMessagesView();
    renderUserDirectory(lastOnlineUsers, lastAllUsers);
    setSidebarOpen(false);
    if (socket.connected) {
      socket.emit("load_group_history");
    }
    messageInput.focus();
  }

  function switchToPrivateChat(peerUsername) {
    if (!peerUsername || peerUsername === currentUsername) {
      return;
    }
    activePeer = peerUsername;
    unreadCounts[peerUsername] = 0;
    clearMessagesView();
    renderUserDirectory(lastOnlineUsers, lastAllUsers);
    setSidebarOpen(false);
    if (socket.connected) {
      socket.emit("load_private_history", { peer: peerUsername });
    }
    messageInput.focus();
  }

  function setConnectionState(state) {
    connectionPill.classList.remove(
      "status-connected",
      "status-connecting",
      "status-reconnecting"
    );

    if (state === "connected") {
      connectionPill.classList.add("status-connected");
      connectionPill.textContent = "Connected";
      reconnectBanner.classList.add("hidden");
      sendBtn.disabled = false;
    } else if (state === "reconnecting") {
      connectionPill.classList.add("status-reconnecting");
      connectionPill.textContent = "Reconnecting...";
      reconnectBanner.classList.remove("hidden");
      sendBtn.disabled = true;
    } else {
      connectionPill.classList.add("status-connecting");
      connectionPill.textContent = "Connecting...";
      sendBtn.disabled = true;
    }
  }

  // --------------------------------------------------------------------------
  // Relative Socket.IO Connection (connects to window.location.host automatically)
  // --------------------------------------------------------------------------
  const socket = io({
    transports: ["websocket", "polling"],
    reconnection: true,
    reconnectionAttempts: Infinity,
    reconnectionDelay: 1000,
    reconnectionDelayMax: 5000,
  });

  socket.on("connect", function () {
    setConnectionState("connected");
    // If reconnecting while inside a private chat, refresh that private history.
    if (activePeer !== null) {
      socket.emit("load_private_history", { peer: activePeer });
    }
  });

  socket.on("disconnect", function () {
    setConnectionState("reconnecting");
  });

  socket.on("connect_error", function () {
    setConnectionState("reconnecting");
  });

  socket.io.on("reconnect_attempt", function () {
    setConnectionState("reconnecting");
  });

  socket.on("chat_history", function (payload) {
    if (activePeer !== null) {
      return;
    }
    clearMessagesView();

    const messages = payload && Array.isArray(payload.messages) ? payload.messages : [];
    const fragment = document.createDocumentFragment();
    messages.forEach(function (msg) {
      fragment.appendChild(
        createMessageElement(msg.username, msg.content, msg.timestamp)
      );
    });
    messagesContainer.appendChild(fragment);
    updateEmptyState();
    scrollToBottom();
  });

  socket.on("private_history", function (payload) {
    if (!payload || payload.peer !== activePeer) {
      return;
    }
    clearMessagesView();

    const messages = Array.isArray(payload.messages) ? payload.messages : [];
    const fragment = document.createDocumentFragment();
    messages.forEach(function (msg) {
      fragment.appendChild(
        createMessageElement(msg.sender_username, msg.content, msg.timestamp)
      );
    });
    messagesContainer.appendChild(fragment);
    updateEmptyState();
    scrollToBottom();
  });

  socket.on("new_message", function (msg) {
    if (activePeer !== null) {
      groupUnreadCount += 1;
      updateChatHeaderAndBadges();
      return;
    }
    const shouldScroll = isNearBottom() || msg.username === currentUsername;
    messagesContainer.appendChild(
      createMessageElement(msg.username, msg.content, msg.timestamp)
    );
    updateEmptyState();
    if (shouldScroll) {
      scrollToBottom();
    }
  });

  socket.on("new_private_message", function (msg) {
    if (!msg) return;
    const peer =
      msg.sender_username === currentUsername
        ? msg.recipient_username
        : msg.sender_username;

    if (activePeer !== peer) {
      unreadCounts[peer] = (unreadCounts[peer] || 0) + 1;
      renderUserDirectory(lastOnlineUsers, lastAllUsers);
      return;
    }

    const shouldScroll = isNearBottom() || msg.sender_username === currentUsername;
    messagesContainer.appendChild(
      createMessageElement(msg.sender_username, msg.content, msg.timestamp)
    );
    updateEmptyState();
    if (shouldScroll) {
      scrollToBottom();
    }
  });

  socket.on("system_notice", function (payload) {
    if (activePeer !== null) {
      return;
    }
    if (payload && payload.message) {
      appendSystemNotice(payload.message, payload.timestamp);
    }
  });

  socket.on("online_users", function (payload) {
    renderUserDirectory(
      payload ? payload.users : [],
      payload ? payload.all_users : []
    );
  });

  socket.on("error_notice", function (payload) {
    if (payload && payload.message) {
      showError(payload.message);
    }
  });

  // --------------------------------------------------------------------------
  // Composer Validation & Submission
  // --------------------------------------------------------------------------
  function updateCharCounter() {
    const len = messageInput.value.length;
    charCounter.textContent = len + " / " + maxLength;
    charCounter.classList.toggle("near-limit", len >= maxLength - 50);

    messageInput.style.height = "auto";
    messageInput.style.height = Math.min(messageInput.scrollHeight, 120) + "px";
  }

  function submitCurrentMessage() {
    const trimmed = messageInput.value.trim();
    if (!trimmed) {
      showError("Cannot send an empty message.");
      return;
    }
    if (trimmed.length > maxLength) {
      showError("Message cannot exceed " + maxLength + " characters.");
      return;
    }
    if (!socket.connected) {
      showError("Still reconnecting to server...");
      return;
    }

    if (activePeer === null) {
      socket.emit("send_message", { content: trimmed });
    } else {
      socket.emit("send_private_message", {
        recipient: activePeer,
        content: trimmed,
      });
    }

    messageInput.value = "";
    updateCharCounter();
    messageInput.focus();
  }

  if (channelGroupBtn) {
    channelGroupBtn.addEventListener("click", switchToGroupChat);
  }

  messageForm.addEventListener("submit", function (event) {
    event.preventDefault();
    submitCurrentMessage();
  });

  messageInput.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submitCurrentMessage();
    }
  });

  messageInput.addEventListener("input", updateCharCounter);

  // --------------------------------------------------------------------------
  // Mobile Sidebar Drawer Toggle
  // --------------------------------------------------------------------------
  function setSidebarOpen(open) {
    usersSidebar.classList.toggle("open", open);
    sidebarBackdrop.classList.toggle("hidden", !open);
    if (toggleSidebarBtn) {
      toggleSidebarBtn.setAttribute("aria-expanded", open ? "true" : "false");
    }
  }

  if (toggleSidebarBtn) {
    toggleSidebarBtn.addEventListener("click", function () {
      const isOpen = usersSidebar.classList.contains("open");
      setSidebarOpen(!isOpen);
    });
  }

  if (sidebarBackdrop) {
    sidebarBackdrop.addEventListener("click", function () {
      setSidebarOpen(false);
    });
  }

  updateChatHeaderAndBadges();
  updateCharCounter();
})();
