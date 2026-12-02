/* Shared auth helpers + login modal for the dashboard and chat pages. */
(function () {
  "use strict";

  var TOKEN_KEY = "mcp_gateway_token";
  var USER_KEY = "mcp_gateway_user";
  var modalDismissed = false;
  var modal = null;
  var modalMode = "login";

  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  var auth = {
    token: function () {
      return localStorage.getItem(TOKEN_KEY) || "";
    },
    username: function () {
      return localStorage.getItem(USER_KEY) || "";
    },
    headers: function (extra) {
      var headers = Object.assign({}, extra || {});
      var token = auth.token();
      if (token) headers["Authorization"] = "Bearer " + token;
      return headers;
    },
    clear: function () {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
    },
    signOut: function () {
      auth.clear();
      location.reload();
    },
  };
  window.auth = auth;

  async function apiFetch(url, options) {
    var opts = Object.assign({}, options || {});
    opts.headers = auth.headers(opts.headers || {});
    var response = await fetch(url, opts);
    if (response.status === 401 && url.indexOf("/api/auth/") === -1) {
      showModal(false);
    }
    return response;
  }
  window.apiFetch = apiFetch;

  function injectStyles() {
    if (document.getElementById("auth-styles")) return;
    var style = document.createElement("style");
    style.id = "auth-styles";
    style.textContent = [
      ".auth-slot{display:flex;align-items:center;gap:8px;margin-left:auto}",
      ".auth-user{color:#9fb3c8;font-size:13px}",
      ".auth-btn{background:#1f6feb;color:#fff;border:0;border-radius:8px;padding:7px 14px;font-size:13px;font-weight:600;cursor:pointer}",
      ".auth-btn:hover{background:#2f81f7}",
      ".auth-btn.ghost{background:transparent;border:1px solid #30475e;color:#c9d6e2}",
      ".auth-btn.ghost:hover{background:#16283a}",
      ".auth-overlay{position:fixed;inset:0;background:rgba(3,10,18,.72);backdrop-filter:blur(4px);display:none;align-items:center;justify-content:center;z-index:2000;padding:20px}",
      ".auth-overlay.open{display:flex}",
      ".auth-card{width:100%;max-width:380px;background:#0e1b28;border:1px solid #22364a;border-radius:16px;padding:26px;box-shadow:0 24px 80px rgba(0,0,0,.55);color:#e6edf3;position:relative}",
      ".auth-card h2{margin:0 0 6px;font-size:20px}",
      ".auth-card p.sub{margin:0 0 18px;color:#8ba3b8;font-size:13px}",
      ".auth-close{position:absolute;top:10px;right:12px;background:transparent;border:0;color:#8ba3b8;font-size:22px;cursor:pointer;line-height:1}",
      ".auth-tabs{display:flex;gap:6px;background:#0a1520;border-radius:10px;padding:4px;margin-bottom:18px}",
      ".auth-tab{flex:1;background:transparent;border:0;color:#8ba3b8;padding:8px;border-radius:7px;font-size:13px;font-weight:600;cursor:pointer}",
      ".auth-tab.active{background:#1f6feb;color:#fff}",
      ".auth-field{margin-bottom:12px}",
      ".auth-field label{display:block;font-size:12px;color:#8ba3b8;margin-bottom:5px}",
      ".auth-field input{width:100%;box-sizing:border-box;background:#08121c;border:1px solid #22364a;border-radius:8px;color:#e6edf3;padding:10px 12px;font-size:14px;outline:none}",
      ".auth-field input:focus{border-color:#1f6feb}",
      ".auth-error{min-height:18px;color:#f85149;font-size:12px;margin:4px 0 10px}",
      ".auth-submit{width:100%;background:#1f6feb;border:0;border-radius:9px;color:#fff;padding:11px;font-size:14px;font-weight:700;cursor:pointer}",
      ".auth-submit:hover{background:#2f81f7}",
      ".auth-submit:disabled{opacity:.6;cursor:default}",
      ".auth-hint{margin-top:14px;font-size:12px;color:#6e879c;text-align:center}",
    ].join("\n");
    document.head.appendChild(style);
  }

  function buildModal() {
    if (modal) return modal;
    injectStyles();
    modal = document.createElement("div");
    modal.className = "auth-overlay";
    modal.id = "auth-overlay";
    modal.innerHTML =
      '<div class="auth-card" role="dialog" aria-modal="true">' +
      '<button class="auth-close" id="auth-close" aria-label="Close">&times;</button>' +
      '<h2 id="auth-title">Welcome back</h2>' +
      '<p class="sub" id="auth-subtitle">Sign in to use the gateway.</p>' +
      '<div class="auth-tabs">' +
      '<button class="auth-tab active" id="auth-tab-login" type="button">Sign in</button>' +
      '<button class="auth-tab" id="auth-tab-signup" type="button">Create account</button>' +
      "</div>" +
      '<form id="auth-form">' +
      '<div class="auth-field"><label for="auth-username">Username</label>' +
      '<input id="auth-username" autocomplete="username" required></div>' +
      '<div class="auth-field" id="auth-email-field" style="display:none"><label for="auth-email">Email</label>' +
      '<input id="auth-email" type="email" autocomplete="email"></div>' +
      '<div class="auth-field"><label for="auth-password">Password</label>' +
      '<input id="auth-password" type="password" autocomplete="current-password" required></div>' +
      '<div class="auth-error" id="auth-error"></div>' +
      '<button class="auth-submit" id="auth-submit" type="submit">Sign in</button>' +
      "</form>" +
      '<div class="auth-hint" id="auth-hint">Auth is optional locally. Set MONGO_URI + JWT_SECRET to enable it.</div>' +
      "</div>";
    document.body.appendChild(modal);

    modal.querySelector("#auth-close").addEventListener("click", function () {
      hideModal(true);
    });
    modal.addEventListener("click", function (event) {
      if (event.target === modal) hideModal(true);
    });
    modal.querySelector("#auth-tab-login").addEventListener("click", function () {
      setMode("login");
    });
    modal.querySelector("#auth-tab-signup").addEventListener("click", function () {
      setMode("signup");
    });
    modal.querySelector("#auth-form").addEventListener("submit", submit);
    return modal;
  }

  function setMode(mode) {
    modalMode = mode;
    if (!modal) return;
    var signup = mode === "signup";
    modal.querySelector("#auth-tab-login").classList.toggle("active", !signup);
    modal.querySelector("#auth-tab-signup").classList.toggle("active", signup);
    modal.querySelector("#auth-email-field").style.display = signup ? "block" : "none";
    modal.querySelector("#auth-email").required = signup;
    modal.querySelector("#auth-title").textContent = signup ? "Create your account" : "Welcome back";
    modal.querySelector("#auth-subtitle").textContent = signup
      ? "Sign up to save chat history and notes."
      : "Sign in to use the gateway.";
    modal.querySelector("#auth-submit").textContent = signup ? "Create account" : "Sign in";
    var password = modal.querySelector("#auth-password");
    password.autocomplete = signup ? "new-password" : "current-password";
    modal.querySelector("#auth-error").textContent = "";
  }

  function showModal(force) {
    if (modalDismissed && !force) return;
    buildModal();
    modal.classList.add("open");
    setTimeout(function () {
      var input = modal.querySelector("#auth-username");
      if (input) input.focus();
    }, 30);
  }

  function hideModal(dismissed) {
    if (modal) modal.classList.remove("open");
    if (dismissed) modalDismissed = true;
  }

  async function submit(event) {
    event.preventDefault();
    if (!modal) return;
    var username = modal.querySelector("#auth-username").value.trim();
    var email = modal.querySelector("#auth-email").value.trim();
    var password = modal.querySelector("#auth-password").value;
    var error = modal.querySelector("#auth-error");
    var button = modal.querySelector("#auth-submit");
    error.textContent = "";

    if (!username || !password) {
      error.textContent = "Username and password are required.";
      return;
    }
    if (modalMode === "signup" && !email) {
      error.textContent = "Email is required to sign up.";
      return;
    }

    button.disabled = true;
    button.textContent = "Please wait...";
    try {
      var path = modalMode === "signup" ? "/api/auth/signup" : "/api/auth/login";
      var payload = { username: username, password: password };
      if (modalMode === "signup") payload.email = email;
      var response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      var data = {};
      try {
        data = await response.json();
      } catch (ignored) {}
      if (!response.ok) {
        error.textContent = data.error || data.detail || "Request failed (" + response.status + ")";
        return;
      }
      localStorage.setItem(TOKEN_KEY, data.token);
      localStorage.setItem(USER_KEY, data.username || username);
      location.reload();
    } catch (exc) {
      error.textContent = "Network error. Is the gateway running?";
    } finally {
      button.disabled = false;
      button.textContent = modalMode === "signup" ? "Create account" : "Sign in";
    }
  }

  function renderSlot() {
    var slot = document.querySelector(".auth-slot");
    if (!slot) return;
    var token = auth.token();
    if (token) {
      slot.innerHTML =
        '<span class="auth-user">@' + escapeHtml(auth.username() || "user") + "</span>" +
        '<button class="auth-btn ghost" id="auth-signout" type="button">Sign out</button>';
      var signOut = slot.querySelector("#auth-signout");
      if (signOut) signOut.addEventListener("click", auth.signOut);
    } else if (window.AUTH_ENABLED) {
      slot.innerHTML = '<button class="auth-btn" id="auth-open" type="button">Sign in</button>';
      var open = slot.querySelector("#auth-open");
      if (open) {
        open.addEventListener("click", function () {
          modalDismissed = false;
          showModal(true);
        });
      }
    } else {
      slot.innerHTML = "";
    }
  }

  async function loadHealth() {
    var health = { auth: false, ai: false };
    try {
      var response = await fetch("/health");
      if (response.ok) {
        var data = await response.json();
        health.auth = !!data.auth_enabled;
        health.ai = !!data.ai_enabled;
      }
    } catch (ignored) {}
    window.AUTH_ENABLED = health.auth;
    window.AI_ENABLED = health.ai;
    window.GATEWAY_HEALTH = health;
    renderSlot();
    window.dispatchEvent(new CustomEvent("gateway:health", { detail: health }));
    if (health.auth && !auth.token()) showModal(false);
  }

  document.addEventListener("DOMContentLoaded", loadHealth);
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") hideModal(true);
  });
})();
