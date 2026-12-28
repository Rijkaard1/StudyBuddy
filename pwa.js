(() => {
  let prompt;
  window.addEventListener("beforeinstallprompt", event => {
    event.preventDefault();
    prompt = event;
  });

  window.setupDevice = ({ api, disconnect, navigate }) => {
    const $ = id => document.getElementById(id);
    const installButtons = document.querySelectorAll(".install-app");
    const installed = () => navigator.standalone || matchMedia("(display-mode: standalone)").matches;
    const apple = /iPhone|iPad|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

    function hideInstall() {
      for (const button of installButtons) button.classList.add("hidden");
      document.querySelectorAll(".install-help").forEach(el => el.classList.add("hidden"));
    }
    if (installed()) hideInstall();
    window.addEventListener("appinstalled", hideInstall);
    for (const button of installButtons) {
      button.onclick = async () => {
        if (prompt) {
          const current = prompt;
          prompt = null;
          try {
            await current.prompt();
            if ((await current.userChoice).outcome === "accepted") hideInstall();
            return;
          } catch { /* fall back to the browser menu */ }
        }
        const help = button.closest(".auth-card, .app-settings").querySelector(".install-help");
        help.textContent = apple
          ? "Open StudyBuddy in Safari, tap Share, then Add to Home Screen. Choose Open as Web App if shown."
          : "Open your browser menu and choose Install StudyBuddy or Add to Home screen. If neither appears, try Chrome or Edge.";
        help.classList.toggle("hidden");
      };
    }

    const network = () => $("offline-notice").classList.toggle("hidden", navigator.onLine);
    network();
    window.addEventListener("online", network);
    window.addEventListener("offline", network);
    const supported = window.isSecureContext && "serviceWorker" in navigator;
    const registration = supported ? navigator.serviceWorker.register("./sw.js", { scope: "./" })
      .then(() => navigator.serviceWorker.ready).catch(() => null) : Promise.resolve(null);
    let destination = location.hash.slice(1);
    if (!["study", "chats"].includes(destination)) destination = "";
    function openPending() {
      if (destination && navigate(destination)) {
        destination = "";
        if (["#study", "#chats"].includes(location.hash)) history.replaceState(null, "", location.pathname + location.search);
      }
    }
    if (supported) navigator.serviceWorker.addEventListener("message", event => {
      if (event.data?.type !== "open-section" || !["study", "chats"].includes(event.data.section)) return;
      destination = event.data.section;
      openPending();
    });

    const button = $("push-toggle"), status = $("push-status");
    const available = supported && "Notification" in window && "PushManager" in window;
    let subscription, version = 0;
    function display(text, disabled = false) {
      button.disabled = disabled;
      button.textContent = subscription ? "Turn off notifications" : "Enable notifications";
      status.textContent = text;
    }

    async function inspect() {
      const request = ++version;
      subscription = null;
      if (apple && !installed()) return display("Add StudyBuddy to your Home Screen and open it there to enable notifications.", true);
      if (!available) return display("This browser does not support device notifications here.", true);
      if (Notification.permission === "denied") return display("Notifications are blocked. Allow them in browser settings to reconnect.", true);
      display("Checking this device…", true);
      try {
        const reg = await registration;
        if (!reg) return display("Reload while online to finish setting up this device.", true);
        const sub = await reg.pushManager.getSubscription();
        if (request !== version) return;
        if (sub) {
          const result = await api("/push/status", { method: "POST", body: { endpoint: sub.endpoint } });
          if (request !== version) return;
          if (result.enabled) subscription = sub;
          else await sub.unsubscribe();
        }
        if (request === version) display(subscription ? "Notifications are on for this device." : "");
      } catch (err) {
        if (request === version) display(err.message, true);
      }
    }

    button.onclick = async () => {
      const request = ++version;
      button.disabled = true;
      let fresh;
      try {
        if (subscription) {
          const old = subscription;
          await api("/push/subscription", { method: "DELETE", body: { endpoint: old.endpoint } });
          if (request !== version) return;
          subscription = null;
          await old.unsubscribe().catch(() => {});
          return display("Notifications are off.");
        }
        const permission = await Notification.requestPermission();
        if (request !== version) return;
        if (permission !== "granted") return display("Notifications remain off. You can change permission in browser settings.", permission === "denied");
        const reg = await registration;
        const { key } = await api("/push/key");
        if (request !== version) return;
        const bytes = Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
        fresh = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes });
        if (request !== version) return await fresh.unsubscribe();
        await api("/push/subscription", { method: "PUT", body: fresh.toJSON() });
        if (request !== version) return await fresh.unsubscribe();
        subscription = fresh;
        display("Notifications are on for this device.");
      } catch (err) {
        if (fresh) await fresh.unsubscribe().catch(() => {});
        if (request === version) display(err.message);
      }
    };

    function signOut(token) {
      version++;
      subscription = null;
      destination = "";
      if (!available) return;
      registration.then(async reg => {
        const old = await reg?.pushManager.getSubscription();
        if (!old) return;
        if (token) disconnect(token, old.endpoint).catch(() => {});
        await old.unsubscribe();
        const notices = await reg.getNotifications();
        notices.forEach(notice => notice.close());
      }).catch(() => {});
    }
    return { inspect, signOut, openPending };
  };
})();
