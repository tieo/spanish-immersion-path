let disposeDaily = () => {};
let youtubeApi;

function youtube() {
  if (window.YT?.Player) return Promise.resolve();
  youtubeApi ||= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    const timer = setTimeout(() => failed(), 10000);
    function failed() {
      clearTimeout(timer);
      script.remove();
      reject(new Error("YouTube player unavailable"));
    }
    window.onYouTubeIframeAPIReady = () => { clearTimeout(timer); resolve(); };
    script.onerror = failed;
    script.src = "https://www.youtube.com/iframe_api";
    document.head.append(script);
  }).catch(error => { youtubeApi = null; throw error; });
  return youtubeApi;
}

function dailyClock(seconds) {
  const count = Math.floor(seconds);
  return Math.floor(count / 60) + ":" + String(count % 60).padStart(2, "0");
}

async function dailyView() {
  let alive = true, player, ticker, playerTimeout;
  disposeDaily = () => {
    alive = false;
    clearInterval(ticker);
    clearTimeout(playerTimeout);
    player?.destroy();
  };
  const data = await api("/api/daily");
  if (!alive) return;
  let index = 0, listened = 0, done = data.done, saving = false;

  function render() {
    const clip = data.clips[index];
    app.innerHTML = `<header class="daily-head"><h1>Daily listening</h1></header>
      ${clip ? `<article class="card"><div id="daily-player"><div id="daily-player-slot"></div></div>
        <div class="daily-body"><h2>${esc(clip.title)}</h2><p class="meta">${esc(clip.channel)} · ${dailyClock(clip.duration)}</p>
          <div id="daily-goal" role="status">${done ? "✓ Done for today" : ""}</div>
          <progress id="daily-progress" max="${data.seconds}" value="${done ? data.seconds : 0}" aria-label="Daily listening progress"></progress>
          <div class="daily-clock"><span id="daily-elapsed">${dailyClock(listened)}</span><span>${dailyClock(data.seconds)} today</span></div>
          <div class="actions"><button class="primary" id="daily-play">Start listening</button></div>
          <p id="daily-error" role="status" hidden></p>
        </div></article>` : '<div class="empty">No listening clip available</div>'}`;
    if (clip) document.getElementById("daily-play").onclick = play;
  }

  function showError(message) {
    const status = document.getElementById("daily-error");
    status.textContent = message;
    status.hidden = false;
  }

  function badClip(error) {
    if (!alive) return;
    report("daily-player", String(error));
    clearTimeout(playerTimeout);
    clearInterval(ticker);
    player?.destroy();
    player = null;
    if (index + 1 < data.clips.length) {
      index++;
      render();
      showError("That clip is unavailable. Try this one.");
    } else {
      render();
      showError("This clip is unavailable.");
    }
  }

  async function complete() {
    if (done || saving) return;
    saving = true;
    const playButton = document.getElementById("daily-play");
    player.pauseVideo();
    playButton.disabled = true;
    document.getElementById("daily-goal").textContent = "Saving…";
    const result = await api("/api/daily/finish", { day: data.day, video: data.clips[index].id });
    if (!alive) return;
    saving = false;
    playButton.disabled = false;
    if (!result.done) {
      showError(result.error || "Could not save listening");
      return;
    }
    done = true;
    document.getElementById("daily-goal").textContent = "✓ Done for today";
    playButton.textContent = "Keep listening";
  }

  async function play() {
    const button = document.getElementById("daily-play");
    if (player) {
      if (player.getPlayerState() === YT.PlayerState.PLAYING) player.pauseVideo();
      else player.playVideo();
      return;
    }
    button.disabled = true;
    button.textContent = "Loading…";
    try {
      await youtube();
      if (!alive) return;
      const slot = document.getElementById("daily-player-slot");
      playerTimeout = setTimeout(() => badClip("Player did not respond"), 12000);
      player = new YT.Player(slot, {
        videoId: data.clips[index].id,
        playerVars: { autoplay: 1, playsinline: 1, origin: location.origin, rel: 0 },
        events: {
          onReady(event) {
            clearTimeout(playerTimeout);
            button.disabled = false;
            button.textContent = "Play";
            event.target.getIframe().title = data.clips[index].title;
            let position = event.target.getCurrentTime(), previous = performance.now(), played = false;
            ticker = setInterval(() => {
              const now = performance.now(), current = player.getCurrentTime();
              const playing = player.getPlayerState() === YT.PlayerState.PLAYING;
              const elapsed = (now - previous) / 1000, advanced = current - position;
              if (playing && played && elapsed <= 2 && advanced > 0 && advanced <= elapsed * 2.2 + 0.1) {
                listened += Math.min(elapsed, advanced);
                document.getElementById("daily-elapsed").textContent = dailyClock(listened);
                if (!done) document.getElementById("daily-progress").value = listened;
                if (listened >= data.seconds) complete();
              }
              position = current;
              previous = now;
              played = playing;
            }, 250);
          },
          onStateChange(event) {
            if (event.data === YT.PlayerState.ENDED && !done && !saving) {
              if (index + 1 < data.clips.length) {
                clearInterval(ticker);
                player.destroy();
                player = null;
                index++;
                render();
              } else button.textContent = "Play again";
            } else if (!saving) {
              button.textContent = event.data === YT.PlayerState.PLAYING ? "Pause" : done ? "Keep listening" : "Play";
            }
          },
          onError: event => badClip(`YouTube error ${event.data}`),
        },
      });
    } catch (error) { badClip(error); }
  }
  render();
}

async function reminderDialog() {
  const dialog = document.createElement("dialog");
  dialog.className = "daily-dialog";
  dialog.innerHTML = `<form method="dialog"><header class="daily-head"><h2>Reminders</h2>
    <button aria-label="Close">×</button></header></form>
    <div class="reminder-time-row">
      <label for="reminder-time">Time</label>
      <input id="reminder-time" type="time" value="18:00" required disabled>
    </div>
    <p id="reminder-status" role="status">Loading…</p>
    <p id="reminder-error" role="alert" hidden></p>
    <div class="actions"><button id="reminder-save" class="primary" disabled>Enable</button>
    <button id="reminder-off" hidden>Turn off</button></div>`;
  document.body.append(dialog);
  dialog.addEventListener("close", () => dialog.remove(), { once: true });
  dialog.showModal();
  const field = dialog.querySelector("input"), save = dialog.querySelector("#reminder-save");
  const off = dialog.querySelector("#reminder-off"), status = dialog.querySelector("#reminder-status");
  const feedback = dialog.querySelector("#reminder-error");
  let enabled = false;

  function fail(error, message) {
    report("reminders", error.message);
    status.textContent = enabled ? "On" : "Off";
    feedback.textContent = message;
    feedback.hidden = false;
  }
  if (!("serviceWorker" in navigator && "PushManager" in window && "Notification" in window)) {
    status.textContent = "Phone notifications are unavailable in this browser.";
    return;
  }
  let device = localStorage.getItem("sip:reminder-device");
  if (!device) localStorage.setItem("sip:reminder-device", device = crypto.randomUUID());
  const path = "/api/reminder?device=" + encodeURIComponent(device);
  const settings = await api(path);
  if (!dialog.open) return;
  function show(settings) {
    enabled = settings.enabled;
    feedback.hidden = true;
    field.value = settings.time;
    field.disabled = false;
    save.disabled = false;
    save.textContent = settings.enabled ? "Save" : "Enable";
    off.hidden = !settings.enabled;
    status.textContent = Notification.permission === "denied" ? "Notifications are blocked on this device." :
      settings.enabled ? "On" : "Off";
  }
  if (settings.error) {
    fail(new Error(settings.error), "Couldn’t load reminder settings.");
    return;
  }
  show(settings);
  const worker = await Promise.race([navigator.serviceWorker.ready,
    new Promise(resolve => setTimeout(() => resolve(null), 8000))]);
  if (!worker) { status.textContent = "Notification service unavailable."; save.disabled = true; return; }
  save.onclick = async () => {
    if (!field.reportValidity()) return;
    save.disabled = off.disabled = true;
    status.textContent = "Saving…";
    feedback.hidden = true;
    try {
      if (await Notification.requestPermission() !== "granted") {
        fail(new Error("Notification permission denied"), "Allow notifications in your browser settings.");
        return;
      }
      const base = settings.key.replace(/-/g, "+").replace(/_/g, "/");
      const key = Uint8Array.from(atob(base), character => character.charCodeAt(0));
      const subscription = await worker.pushManager.getSubscription() ||
        await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
      const result = await api(path, { enabled: true, time: field.value,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, subscription: subscription.toJSON() });
      if (result.error) throw new Error(result.error);
      show(result);
    } catch (error) {
      fail(error, "Couldn’t set up notifications.");
      save.textContent = "Retry";
    } finally {
      save.disabled = off.disabled = false;
    }
  };
  off.onclick = async () => {
    save.disabled = off.disabled = true;
    const result = await api(path, { enabled: false });
    off.disabled = save.disabled = false;
    if (result.error) {
      fail(new Error(result.error), "Couldn’t turn off the reminder.");
      return;
    }
    show(result);
    try { await (await worker.pushManager.getSubscription())?.unsubscribe(); }
    catch (error) { report("reminders", error.message); }
  };
}
