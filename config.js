// Backend URL: local server when developing, the Render service otherwise.
window.STUDYBUDDY_API =
  ["localhost", "127.0.0.1", ""].includes(location.hostname)
    ? "http://127.0.0.1:8000"
    : "https://studybuddy-api-2b5o.onrender.com";
