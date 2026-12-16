// The app's links look like /#/login or /#/s/<token>. The server never sees the part after #, so a
// signed-out visitor following one gets this page: send them on to the app, keeping the link.
(function () {
  function forward() {
    if (location.hash.startsWith("#/") && location.hash !== "#/") location.replace("/app" + location.hash);
  }
  forward();
  window.addEventListener("hashchange", forward);
})();
