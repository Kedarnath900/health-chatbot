(() => {
  const csrf = () => window.APP_CONFIG.csrfToken;
  const language = () => document.getElementById("languageSelect").value;
  const toast = document.getElementById("toast");
  let toastTimer;
  let lastAnswer = "";
  let map;
  let markers;
  let radiusCircle;
  let lastCoordinates = { lat: 12.9716, lon: 77.5946 };
  let lastWeatherData = null;
  let currentAuthMode = "login";
  let activeRecognition = null;
  let connectedWatch = null;
  let heartRateCharacteristic = null;
  let wearableRecordId = null;
  let lastWearableSaveAt = 0;
  let wearableSaveInProgress = false;
  let wearableSaveFailed = false;

  function showToast(message) {
    toast.textContent = message;
    toast.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("show"), 3600);
  }

  async function api(url, options = {}) {
    const { timeoutMs = 30000, ...fetchOptions } = options;
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), timeoutMs);
    let response;
    try {
      response = await fetch(url, {
      ...fetchOptions,
      headers: {
        ...(fetchOptions.body ? { "Content-Type": "application/json" } : {}),
        ...(fetchOptions.method && fetchOptions.method !== "GET" ? { "X-CSRF-Token": csrf() } : {}),
        ...fetchOptions.headers,
      },
        signal: controller.signal,
      });
    } catch (error) {
      if (error.name === "AbortError") throw new Error("The request took too long. Please try again.");
      throw error;
    } finally {
      window.clearTimeout(timer);
    }
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || `Request failed (${response.status}).`);
    return payload;
  }

  function navigate(viewName) {
    const target = document.getElementById(`view-${viewName}`);
    if (!target) return;
    document.querySelectorAll(".view").forEach((view) => view.classList.toggle("active", view === target));
    document.querySelectorAll(".nav-link").forEach((link) => link.classList.toggle("active", link.dataset.view === viewName));
    const activeLink = document.querySelector(`.nav-link[data-view="${viewName}"]`);
    document.getElementById("pageTitle").textContent = activeLink ? activeLink.textContent.trim() : "Overview";
    document.getElementById("sidebar").classList.remove("open");
    window.scrollTo({ top: 0, behavior: "smooth" });
    if (viewName === "hospitals" && map) window.setTimeout(() => map.invalidateSize(), 100);
    if (viewName === "alerts") renderAlerts(lastWeatherData);
    if (viewName === "account") loadAccountData();
  }

  document.querySelectorAll(".nav-link").forEach((link) => link.addEventListener("click", () => navigate(link.dataset.view)));
  document.querySelectorAll("[data-go]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.go)));
  document.getElementById("menuToggle").addEventListener("click", () => document.getElementById("sidebar").classList.toggle("open"));
  document.getElementById("todayDate").textContent = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short", day: "numeric" }).format(new Date());
  const languageSelect = document.getElementById("languageSelect");
  let savedLanguage = languageSelect.value;
  languageSelect.addEventListener("change", async () => {
    try {
      const result = await api("/api/account/profile", {
        method: "POST",
        body: JSON.stringify({ language: languageSelect.value }),
      });
      savedLanguage = result.language;
      showToast("Language preference saved to your account.");
    } catch (error) {
      languageSelect.value = savedLanguage;
      showToast(error.message);
    }
  });

  async function loadDashboard() {
    try {
      const data = await api("/api/dashboard");
      document.getElementById("updatedAt").textContent = `Source status checked ${new Date(data.updated_at).toLocaleTimeString()}.`;
      const diseases = data.diseases || [];
      document.getElementById("diseaseList").innerHTML = diseases.slice(0, 6).map((disease) =>
        `<div class="disease-item"><i class="disease-dot"></i><div><strong>${escapeHtml(disease.name)}</strong><p>${escapeHtml(disease.description)}</p></div></div>`
      ).join("") || '<p class="field-hint">No education topics are available.</p>';
      document.getElementById("diseaseCards").innerHTML = diseases.map((disease) =>
        `<article class="panel disease-card"><span class="metric-icon teal">♡</span><h2>${escapeHtml(disease.name)}</h2><p>${escapeHtml(disease.description)}</p></article>`
      ).join("");
      document.getElementById("libraryList").innerHTML = diseases.map((disease) =>
        `<article class="library-item"><strong>${escapeHtml(disease.name)}</strong><p>${escapeHtml(disease.description)}</p><small>Reference: ${escapeHtml(disease.source)}</small></article>`
      ).join("");
    } catch (error) {
      document.getElementById("diseaseList").textContent = "Health reference information could not be loaded.";
      showToast(error.message);
    }
  }

  async function loadAdminSummary() {
    if (!window.APP_CONFIG.adminEnabled) return;
    const count = document.getElementById("registeredUserCount");
    if (!count) return;
    try {
      const summary = await api("/api/admin/summary");
      count.textContent = Number(summary.registered_users).toLocaleString();
    } catch (error) {
      count.textContent = "Unavailable";
      showToast(error.message);
    }
  }

  document.getElementById("refreshAdminButton")?.addEventListener("click", loadAdminSummary);

  function aqiDescription(value) {
    if (value <= 50) return ["Good", "Air quality is good for most people."];
    if (value <= 100) return ["Moderate", "Sensitive people may consider reducing prolonged outdoor exertion."];
    if (value <= 150) return ["Unhealthy for sensitive groups", "Sensitive groups may reduce prolonged outdoor exertion."];
    if (value <= 200) return ["Unhealthy", "Consider limiting prolonged outdoor exertion."];
    if (value <= 300) return ["Very unhealthy", "Reduce outdoor exertion and follow local health guidance."];
    return ["Hazardous", "Avoid outdoor exertion and follow local emergency guidance."];
  }

  async function loadWeather(coords = lastCoordinates) {
    const params = new URLSearchParams({ lat: coords.lat, lon: coords.lon });
    try {
      const data = await api(`/api/weather?${params}`);
      lastWeatherData = data;
      const current = data.current;
      const units = data.units || {};
      const temp = current.temperature_2m;
      const tempUnit = units.temperature_2m || "°C";
      document.getElementById("temperatureValue").textContent = `${temp}${tempUnit}`;
      document.getElementById("weatherTemperature").textContent = `${temp}${tempUnit}`;
      document.getElementById("weatherNote").textContent = `Feels like ${current.apparent_temperature}${units.apparent_temperature || tempUnit}`;
      document.getElementById("feelsLike").textContent = `${current.apparent_temperature}${units.apparent_temperature || tempUnit}`;
      document.getElementById("humidity").textContent = `${current.relative_humidity_2m}${units.relative_humidity_2m || "%"}`;
      document.getElementById("weatherDescription").textContent = `Updated ${new Date(current.time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
      document.getElementById("weatherTime").textContent = current.time ? new Date(current.time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "—";
      document.getElementById("weatherIcon").textContent = Number(temp) >= 34 ? "☀" : "☼";
      const air = data.air_quality;
      if (air && air.us_aqi != null) {
        const [label, guidance] = aqiDescription(Number(air.us_aqi));
        document.getElementById("aqiValue").textContent = `${air.us_aqi} · ${label}`;
        document.getElementById("aqiNote").textContent = "US AQI · Open-Meteo";
        document.getElementById("pm25").textContent = air.pm2_5 == null ? "—" : `${air.pm2_5} μg/m³`;
        document.getElementById("aqiValue").dataset.guidance = guidance;
      } else {
        document.getElementById("aqiValue").textContent = "Unavailable";
        document.getElementById("aqiNote").textContent = "No live AQI reading";
        document.getElementById("pm25").textContent = "Unavailable";
      }
      renderAlerts(data);
      return data;
    } catch (error) {
      lastWeatherData = null;
      document.getElementById("temperatureValue").textContent = "Unavailable";
      document.getElementById("weatherTemperature").textContent = "—";
      document.getElementById("weatherNote").textContent = "Live weather unavailable";
      document.getElementById("weatherDescription").textContent = "Try refreshing in a moment.";
      document.getElementById("aqiValue").textContent = "Unavailable";
      document.getElementById("aqiNote").textContent = "Live air quality unavailable";
      document.getElementById("pm25").textContent = "Unavailable";
      showToast(error.message);
      renderAlerts(null);
      return null;
    }
  }

  function renderAlerts(weatherData) {
    const container = document.getElementById("alertList");
    if (weatherData === undefined) {
      container.innerHTML = '<div class="loading-line">Conditions update when live data is loaded.</div>';
      return;
    }
    if (!weatherData) {
      container.innerHTML = '<div class="advisory"><span class="advisory-icon">i</span><div><strong>Live conditions unavailable</strong><p>We could not retrieve current local readings. Please check your local public-health authority.</p></div></div>';
      return;
    }
    const current = weatherData.current || {};
    const temp = Number(current.temperature_2m);
    const aqi = Number(weatherData.air_quality && weatherData.air_quality.us_aqi);
    const alerts = [];
    if (Number.isFinite(temp) && temp >= 35) alerts.push(["warn", "☼", "High temperature awareness", `${temp}°C reported. Stay hydrated, seek shade and follow local heat advisories.`]);
    else if (Number.isFinite(temp)) alerts.push(["", "☼", "Weather conditions", `${temp}°C reported by Open-Meteo. Follow local forecasts for changing conditions.`]);
    if (Number.isFinite(aqi)) {
      const [label, guidance] = aqiDescription(aqi);
      alerts.push([aqi > 100 ? "warn" : "", "◉", `Air quality: ${label}`, `US AQI ${aqi}. ${guidance}`]);
    } else alerts.push(["", "◉", "Air quality reading unavailable", "No live AQI observation was returned for this location."]);
    container.innerHTML = alerts.map(([kind, icon, title, text]) =>
      `<div class="advisory ${kind}"><span class="advisory-icon">${icon}</span><div><strong>${escapeHtml(title)}</strong><p>${escapeHtml(text)}</p></div></div>`
    ).join("");
  }

  document.getElementById("refreshButton").addEventListener("click", () => {
    loadWeather();
    showToast("Refreshing current data…");
  });

  function appendMessage(text, sender) {
    const bubble = document.createElement("div");
    bubble.className = `chat-bubble ${sender === "user" ? "user-bubble" : "assistant-bubble"}`;
    bubble.textContent = text;
    document.getElementById("chatMessages").appendChild(bubble);
    bubble.scrollIntoView({ block: "nearest" });
    return bubble;
  }

  async function sendChat(text) {
    const question = text.trim();
    if (!question) return;
    appendMessage(question, "user");
    const pending = appendMessage("Preparing general health information…", "assistant");
    const input = document.getElementById("chatInput");
    input.disabled = true;
    try {
      const result = await api("/chat", {
        method: "POST",
        body: JSON.stringify({ message: question, language: language() }),
      });
      lastAnswer = result.response;
      pending.textContent = result.response;
    } catch (error) {
      pending.textContent = error.message;
    } finally {
      input.disabled = false;
      input.focus();
    }
  }

  document.getElementById("chatForm").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = document.getElementById("chatInput");
    const value = input.value;
    input.value = "";
    sendChat(value);
  });
  document.querySelectorAll("[data-prompt]").forEach((button) => button.addEventListener("click", () => {
    navigate("chat");
    sendChat(button.dataset.prompt);
  }));
  document.getElementById("clearChat").addEventListener("click", () => {
    document.getElementById("chatMessages").innerHTML = "";
    lastAnswer = "";
  });
  document.getElementById("speakButton").addEventListener("click", () => {
    if (!lastAnswer || !("speechSynthesis" in window)) return showToast("Text-to-speech is not available in this browser.");
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(lastAnswer);
    utterance.lang = { en: "en-US", hi: "hi-IN", kn: "kn-IN" }[language()];
    window.speechSynthesis.speak(utterance);
  });
  const voiceButton = document.getElementById("voiceButton");
  voiceButton.addEventListener("click", () => {
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) return showToast("Voice input is not supported in this browser.");
    if (activeRecognition) {
      activeRecognition.stop();
      return;
    }
    if (!window.isSecureContext) return showToast("Microphone access requires HTTPS or localhost.");
    const recognition = new Recognition();
    activeRecognition = recognition;
    recognition.lang = { en: "en-US", hi: "hi-IN", kn: "kn-IN" }[language()];
    recognition.interimResults = false;
    recognition.onstart = () => {
      voiceButton.classList.add("recording");
      voiceButton.setAttribute("aria-pressed", "true");
      voiceButton.setAttribute("aria-label", "Stop voice input");
      voiceButton.title = "Stop voice input";
    };
    recognition.onresult = (event) => {
      const transcript = event.results && event.results[0] && event.results[0][0]
        ? event.results[0][0].transcript.trim()
        : "";
      if (transcript) {
        document.getElementById("chatInput").value = transcript;
        document.getElementById("chatInput").focus();
      }
    };
    recognition.onerror = (event) => {
      const message = event.error === "not-allowed" || event.error === "service-not-allowed"
        ? "Microphone permission is blocked. Allow microphone access in your browser settings."
        : event.error === "no-speech"
          ? "No speech was detected. Try again and speak after the microphone starts."
          : "Voice input failed. Check your microphone and try again.";
      showToast(message);
    };
    recognition.onend = () => {
      if (activeRecognition === recognition) activeRecognition = null;
      voiceButton.classList.remove("recording");
      voiceButton.setAttribute("aria-pressed", "false");
      voiceButton.setAttribute("aria-label", "Start voice input");
      voiceButton.title = "Start voice input";
    };
    try {
      recognition.start();
    } catch (error) {
      activeRecognition = null;
      showToast("Microphone could not start. Check microphone permission and try again.");
    }
  });

  async function persistWearableReading(beatsPerMinute, force = false) {
    if (!document.getElementById("saveWearableReading").checked) return;
    const now = Date.now();
    if (!force && now - lastWearableSaveAt < 60000) return;
    if (wearableSaveInProgress) return;
    wearableSaveInProgress = true;
    lastWearableSaveAt = now;
    try {
      const payload = { heart_rate: beatsPerMinute };
      if (wearableRecordId !== null) payload.record_id = wearableRecordId;
      const result = await api("/api/account/wearable", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      wearableRecordId = result.id;
      lastWearableSaveAt = Date.now();
      wearableSaveFailed = false;
      if (connectedWatch) wearableStatus.textContent = `Live from ${connectedWatch.name || "connected device"} · saved to My Account`;
    } catch (error) {
      wearableSaveFailed = true;
      wearableStatus.textContent = "Reading is live, but could not be saved to your account";
      showToast(error.message);
    } finally {
      wearableSaveInProgress = false;
    }
  }

  const connectWatchButton = document.getElementById("connectWatchButton");
  const wearableStatus = document.getElementById("wearableStatus");
  const heartRateValue = document.getElementById("heartRateValue");
  const supportsBluetooth = window.isSecureContext && "bluetooth" in navigator;
  if (connectWatchButton && wearableStatus && heartRateValue) {
    if (!supportsBluetooth) {
      connectWatchButton.disabled = true;
      wearableStatus.textContent = window.isSecureContext
        ? "Web Bluetooth is unavailable in this browser. Try Chrome or Edge."
        : "Bluetooth access requires HTTPS or localhost.";
    }
    connectWatchButton.addEventListener("click", async () => {
      if (connectedWatch && connectedWatch.gatt && connectedWatch.gatt.connected) {
        connectedWatch.gatt.disconnect();
        return;
      }
      if (!supportsBluetooth) {
        showToast(wearableStatus.textContent);
        return;
      }
      connectWatchButton.disabled = true;
      wearableStatus.textContent = "Choose your watch or heart-rate sensor…";
      wearableSaveFailed = false;
      let deviceSelected = false;
      let connectionFailed = false;
      try {
        const device = await navigator.bluetooth.requestDevice({
          acceptAllDevices: true,
          optionalServices: ["heart_rate"],
        });
        deviceSelected = true;
        connectedWatch = device;
        device.addEventListener("gattserverdisconnected", async () => {
          const latestReading = Number(heartRateValue.textContent);
          if (Number.isFinite(latestReading) && latestReading > 0) {
            await persistWearableReading(latestReading, true);
          }
          heartRateCharacteristic = null;
          connectedWatch = null;
          wearableRecordId = null;
          lastWearableSaveAt = 0;
          connectWatchButton.disabled = false;
          connectWatchButton.textContent = "Connect smartwatch";
          heartRateValue.textContent = "—";
          if (!connectionFailed) wearableStatus.textContent = "Device disconnected";
        });
        if (!device.gatt) throw new Error("The selected device does not support Bluetooth GATT.");
        const server = await device.gatt.connect();
        const service = await server.getPrimaryService("heart_rate");
        heartRateCharacteristic = await service.getCharacteristic("heart_rate_measurement");
        heartRateCharacteristic.addEventListener("characteristicvaluechanged", (event) => {
          const value = event.target && event.target.value;
          if (!value || value.byteLength < 2) return;
          const flags = value.getUint8(0);
          if ((flags & 1) && value.byteLength < 3) return;
          const beatsPerMinute = flags & 1 ? value.getUint16(1, true) : value.getUint8(1);
          heartRateValue.textContent = String(beatsPerMinute);
          const accountStatus = wearableSaveFailed
            ? " · account save failed"
            : wearableRecordId !== null
              ? " · saved to My Account"
              : "";
          wearableStatus.textContent = `Live from ${device.name || "connected device"}${accountStatus}`;
          persistWearableReading(beatsPerMinute);
        });
        await heartRateCharacteristic.startNotifications();
        connectWatchButton.disabled = false;
        connectWatchButton.textContent = "Disconnect smartwatch";
        wearableStatus.textContent = `Connected to ${device.name || "heart-rate device"} · waiting for reading`;
      } catch (error) {
        connectionFailed = true;
        if (connectedWatch && connectedWatch.gatt && connectedWatch.gatt.connected) {
          connectedWatch.gatt.disconnect();
        }
        connectedWatch = null;
        heartRateCharacteristic = null;
        connectWatchButton.disabled = false;
        connectWatchButton.textContent = "Connect smartwatch";
        heartRateValue.textContent = "—";
        if (error.name === "NotFoundError" && !deviceSelected) {
          wearableStatus.textContent = "No device selected. Wake your watch, enable Bluetooth and try again.";
        } else if (error.name === "NotFoundError") {
          wearableStatus.textContent = "This device does not expose the standard Heart Rate service.";
        } else if (error.name === "SecurityError") {
          wearableStatus.textContent = "Bluetooth permission was blocked. Allow nearby-device access in browser settings.";
        } else {
          wearableStatus.textContent = "Connection failed. Keep the device nearby and try again.";
          showToast(error.message || "Could not connect to that heart-rate device.");
        }
      }
    });
  }

  document.getElementById("symptomForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const symptomText = document.getElementById("symptomInput").value.trim();
    const saveToAccount = document.getElementById("saveSymptomCheck").checked;
    const resultBox = document.getElementById("symptomResult");
    resultBox.innerHTML = '<div class="loading-line">Reviewing general warning signs…</div>';
    try {
      const result = await api("/api/symptom-check", {
        method: "POST",
        body: JSON.stringify({
          symptoms: symptomText,
          language: language(),
          duration: document.getElementById("symptomDuration").value,
          severity: document.getElementById("symptomSeverity").value,
          age_group: document.getElementById("symptomAge").value,
          save_to_account: saveToAccount,
        }),
      });
      const related = result.related_information.map((item) =>
        `<div class="related-info"><strong>${escapeHtml(item.name)} — reference information</strong><p>${escapeHtml(item.information)}<br><small>Source: ${escapeHtml(item.source)}</small></p></div>`
      ).join("");
      const levelLabel = result.level === "emergency" ? "Urgent warning" : result.level === "prompt" ? "Prompt medical assessment" : "Monitor at home";
      const savedMessage = !saveToAccount
        ? "This check was not saved."
        : result.history_saved
          ? "This check was saved privately to My Account."
          : result.history_save_error || "This check is complete, but could not be saved to your account.";
      resultBox.innerHTML = `<div class="result-content ${result.emergency ? "emergency" : ""}"><span class="eyebrow">${result.emergency ? "URGENT WARNING" : "GENERAL GUIDANCE"}</span><h2>${levelLabel}</h2><div class="level-banner ${escapeHtml(result.level)}">${escapeHtml(result.next_step)}</div><p>${escapeHtml(result.guidance)}</p>${related || '<p>No matching topic was found in the local reference library. This does not rule out a health condition.</p>'}<p class="source-foot">${escapeHtml(result.disclaimer)} ${escapeHtml(savedMessage)}</p></div>`;
      if (saveToAccount && result.history_save_error) showToast(result.history_save_error);
    } catch (error) {
      resultBox.innerHTML = `<div class="result-content"><h2>Could not check symptoms</h2><p>${escapeHtml(error.message)}</p></div>`;
    }
  });

  function setupMap() {
    if (!window.L) {
      document.getElementById("facilityMap").innerHTML = '<div class="empty-result compact">Map tiles are unavailable. Use the facility directions links below.</div>';
      return;
    }
    map = window.L.map("facilityMap").setView([lastCoordinates.lat, lastCoordinates.lon], 12);
    window.L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      maxZoom: 19,
    }).addTo(map);
    markers = window.L.layerGroup().addTo(map);
  }

  function hospitalOpeningStatus(schedule, now, timeZone) {
    if (typeof schedule !== "string" || !schedule.trim()) return null;
    if (schedule.trim() === "24/7") return "Open";
    const days = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
    const weekMinutes = 7 * 24 * 60;
    if (!timeZone) return null;
    let currentMinute;
    try {
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone,
        weekday: "short",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
      }).formatToParts(now || new Date());
      const value = (type) => parts.find((part) => part.type === type).value;
      const weekday = { Mon: "Mo", Tue: "Tu", Wed: "We", Thu: "Th", Fri: "Fr", Sat: "Sa", Sun: "Su" }[value("weekday")];
      const hour = Number(value("hour"));
      const minute = Number(value("minute"));
      const currentDay = days.indexOf(weekday);
      if (currentDay < 0 || hour > 23 || minute > 59) return null;
      currentMinute = currentDay * 1440 + hour * 60 + minute;
    } catch (error) {
      return null;
    }
    const intervals = [];
    const dayIndex = (day) => days.indexOf(day);

    for (const rule of schedule.split(";")) {
      const match = rule.trim().match(/^(?:(Mo|Tu|We|Th|Fr|Sa|Su)(?:-(Mo|Tu|We|Th|Fr|Sa|Su))?(?:,(Mo|Tu|We|Th|Fr|Sa|Su)(?:-(Mo|Tu|We|Th|Fr|Sa|Su))?)*\s+)?(\d{2}:\d{2}-\d{2}:\d{2}(?:,\d{2}:\d{2}-\d{2}:\d{2})*)$/);
      if (!match) return null;
      const dayTokens = rule.trim().split(/\s+/)[0].match(/Mo|Tu|We|Th|Fr|Sa|Su/g);
      let activeDays = days.map((_, index) => index);
      if (dayTokens) {
        activeDays = [];
        for (const token of rule.trim().split(/\s+/)[0].split(",")) {
          const range = token.split("-");
          const start = dayIndex(range[0]);
          const end = dayIndex(range[1] || range[0]);
          if (start < 0 || end < 0) return null;
          for (let index = start; ; index = (index + 1) % 7) {
            activeDays.push(index);
            if (index === end) break;
          }
        }
      }
      const timeText = rule.trim().split(/\s+/).slice(dayTokens ? 1 : 0).join(" ");
      for (const period of timeText.split(",")) {
        const times = period.match(/^(\d{2}):(\d{2})-(\d{2}):(\d{2})$/);
        if (!times) return null;
        const start = Number(times[1]) * 60 + Number(times[2]);
        const endHour = Number(times[3]);
        const endMinute = Number(times[4]);
        if (start >= 1440 || Number(times[2]) > 59 || endHour > 24 || endMinute > 59 || (endHour === 24 && endMinute !== 0)) return null;
        const end = endHour * 60 + endMinute;
        for (const day of activeDays) {
          const intervalStart = day * 1440 + start;
          let intervalEnd = day * 1440 + end;
          if (intervalEnd <= intervalStart) intervalEnd += 1440;
          intervals.push([intervalStart, intervalEnd]);
        }
      }
    }

    const isOpen = intervals.some(([start, end]) =>
      [currentMinute - weekMinutes, currentMinute, currentMinute + weekMinutes]
        .some((minute) => minute >= start && minute < end)
    );
    return isOpen ? "Open" : "Closed";
  }

  async function searchFacilities(coords) {
    lastCoordinates = coords;
    const weatherRequest = loadWeather(coords);
    document.getElementById("facilityList").innerHTML = '<div class="loading-line">Searching OpenStreetMap…</div>';
    document.getElementById("facilityCount").textContent = "Searching…";
    try {
      const params = new URLSearchParams({ lat: coords.lat, lon: coords.lon });
      const [result, weatherData] = await Promise.all([
        api(`/api/hospitals?${params}`),
        weatherRequest,
      ]);
      const facilities = (result.facilities || []).map((facility) => ({
        ...facility,
        status: hospitalOpeningStatus(facility.opening_hours || "", new Date(), weatherData && weatherData.timezone),
      })).map((facility) => ({ ...facility, status: facility.status || "Unknown" }));
      document.getElementById("facilityCount").textContent = `${facilities.length} found`;
      if (markers) {
        markers.clearLayers();
        facilities.forEach((facility) => window.L.marker([facility.lat, facility.lon]).bindPopup(escapeHtml(facility.name)).addTo(markers));
        if (radiusCircle) radiusCircle.setLatLng([coords.lat, coords.lon]);
        else radiusCircle = window.L.circle([coords.lat, coords.lon], { radius: 5000, color: "#5267cc", fillOpacity: 0.06 }).addTo(map);
        map.setView([coords.lat, coords.lon], 12);
      }
      document.getElementById("facilityList").innerHTML = facilities.length ? facilities.map((item) => {
        const phone = item.phone
          ? `<a href="tel:${escapeHtml(item.phone.replace(/[^\d+]/g, ""))}">${escapeHtml(item.phone)}</a>`
          : "Not listed";
        const hours = item.opening_hours ? escapeHtml(item.opening_hours) : "Not listed";
        return `<article class="facility-item"><div class="facility-title"><strong>${escapeHtml(item.name)}</strong><span class="hospital-status ${item.status.toLowerCase()}">${item.status}</span></div><p>${item.address ? `${escapeHtml(item.address)}<br>` : ""}Hours: ${hours}<br>Phone / helpline: ${phone}</p><a href="${escapeHtml(item.directions)}" target="_blank" rel="noopener noreferrer">Directions ↗</a></article>`;
      }).join("") : '<div class="empty-result compact"><p>No hospitals found within 5 km of this location. Try your current location or another area.</p></div>';
    } catch (error) {
      document.getElementById("facilityCount").textContent = "Unavailable";
      document.getElementById("facilityList").innerHTML = `<div class="empty-result compact"><p>${escapeHtml(error.message)}</p></div>`;
    }
  }

  async function geocodePlace(place) {
    const params = new URLSearchParams({ q: place });
    const result = await api(`/api/geocode?${params}`);
    const safeName = String(result.display_name || place).slice(0, 120);
    document.getElementById("placeInput").value = safeName;
    return { lat: Number(result.lat), lon: Number(result.lon) };
  }

  document.getElementById("findFacilities").addEventListener("click", async () => {
    const place = document.getElementById("placeInput").value.trim();
    if (!place) return showToast("Enter a city or area first.");
    try {
      const coords = await geocodePlace(place);
      await searchFacilities(coords);
    } catch (error) {
      showToast(error.message);
    }
  });
  document.getElementById("locateButton").addEventListener("click", () => {
    if (!navigator.geolocation) return showToast("Location is not available in this browser.");
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const coords = { lat: position.coords.latitude, lon: position.coords.longitude };
        document.getElementById("placeInput").value = `${coords.lat.toFixed(4)}, ${coords.lon.toFixed(4)}`;
        searchFacilities(coords);
      },
      () => showToast("Location permission was denied or unavailable. Search by city instead."),
      { timeout: 10000, maximumAge: 300000 },
    );
  });

  document.getElementById("subscribeForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const topics = [...document.querySelectorAll('input[name="topic"]:checked')].map((checkbox) => checkbox.value);
    try {
      await api("/api/subscribe", {
        method: "POST",
        body: JSON.stringify({ location: document.getElementById("alertLocation").value.trim(), topics }),
      });
      showToast("Alert preferences saved to your account.");
    } catch (error) {
      if (error.message.includes("Sign in")) openAccountModal();
      else showToast(error.message);
    }
  });

  function formatAccountDate(value) {
    const parsed = new Date(`${String(value).replace(" ", "T")}Z`);
    return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleString();
  }

  function renderAccountData(data) {
    const languages = { en: "English", hi: "Hindi", kn: "Kannada" };
    const topics = {
      weather: "Heat and weather",
      air: "Air quality",
      mosquito: "Mosquito prevention",
      outbreak: "Public health notices",
    };
    const durations = {
      "less-24h": "Less than 24 hours",
      "1-3-days": "1–3 days",
      "4-7-days": "4–7 days",
      "over-week": "More than a week",
      "not-sure": "Not sure",
    };
    const severity = { mild: "Mild", moderate: "Moderate", severe: "Severe" };
    const ages = { child: "Child", adult: "Adult", "older-adult": "Older adult", pregnant: "Pregnant person" };
    const alertItems = data.alert_preferences.map((item) =>
      `<li><strong>${escapeHtml(item.location)}</strong><span>${item.topics.map((topic) => escapeHtml(topics[topic] || topic)).join(", ")}</span><small>Updated ${escapeHtml(formatAccountDate(item.updated_at))}</small></li>`
    ).join("");
    const symptomItems = data.symptom_checks.map((item) => {
      const result = item.result || {};
      return `<details class="account-history-item"><summary><strong>${escapeHtml(formatAccountDate(item.created_at))}</strong><span>${escapeHtml(severity[item.severity] || item.severity)} · ${escapeHtml(item.symptoms)}</span></summary><div><p>${escapeHtml(result.next_step || result.guidance || "General guidance recorded.")}</p><small>${escapeHtml(durations[item.duration] || item.duration)} · ${escapeHtml(ages[item.age_group] || item.age_group)}</small></div></details>`;
    }).join("");
    const wearableItems = data.wearable_readings.map((item) =>
      `<li><strong>${escapeHtml(item.heart_rate)} bpm</strong><span>Saved ${escapeHtml(formatAccountDate(item.recorded_at))}</span></li>`
    ).join("");
    const symptomLimit = data.symptom_check_count > data.symptom_checks.length
      ? `<p class="field-hint">Showing the ${data.symptom_checks.length} most recent of ${data.symptom_check_count} saved checks.</p>`
      : "";
    const wearableLimit = data.wearable_reading_count > data.wearable_readings.length
      ? `<p class="field-hint">Showing the ${data.wearable_readings.length} most recent of ${data.wearable_reading_count} saved check-ins.</p>`
      : "";
    document.getElementById("accountDataContent").innerHTML = `
      <div class="account-data-grid">
        <section class="account-data-card"><h3>Language preference</h3><p>${escapeHtml(languages[data.profile.language] || data.profile.language)}</p></section>
        <section class="account-data-card"><h3>Alert preferences <span>${data.alert_preferences.length}</span></h3>${alertItems ? `<ul>${alertItems}</ul>` : '<p class="account-empty">No alert preferences saved.</p>'}</section>
        <section class="account-data-card"><h3>Symptom checks <span>${data.symptom_check_count}</span></h3>${symptomItems || '<p class="account-empty">No symptom checks saved.</p>'}${symptomLimit}</section>
        <section class="account-data-card"><h3>Wearable check-ins <span>${data.wearable_reading_count}</span></h3>${wearableItems ? `<ul>${wearableItems}</ul>` : '<p class="account-empty">No wearable readings saved.</p>'}${wearableLimit}</section>
      </div>`;
  }

  async function loadAccountData() {
    const content = document.getElementById("accountDataContent");
    content.innerHTML = '<div class="loading-line">Loading your saved information…</div>';
    try {
      renderAccountData(await api("/api/account/data"));
    } catch (error) {
      content.innerHTML = `<div class="empty-result compact"><p>${escapeHtml(error.message)}</p></div>`;
    }
  }

  document.getElementById("refreshAccountData").addEventListener("click", loadAccountData);
  document.getElementById("clearAccountData").addEventListener("click", async (event) => {
    if (!window.confirm("Clear all saved preferences, symptom checks, and wearable check-ins for this account? Your sign-in account will remain.")) return;
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await api("/api/account/data", { method: "DELETE", body: "{}" });
      languageSelect.value = "en";
      savedLanguage = "en";
      showToast("Saved account data cleared.");
      await loadAccountData();
    } catch (error) {
      showToast(error.message);
    } finally {
      button.disabled = false;
    }
  });

  const modal = document.getElementById("accountModal");
  const authRequired = !window.APP_CONFIG.signedIn;
  function openAccountModal() {
    modal.hidden = false;
    document.getElementById("authEmail").focus();
  }
  document.getElementById("accountButton")?.addEventListener("click", openAccountModal);
  document.getElementById("modalClose").addEventListener("click", () => { if (!authRequired) modal.hidden = true; });
  modal.addEventListener("click", (event) => { if (event.target === modal && !authRequired) modal.hidden = true; });
  document.querySelectorAll("[data-auth-mode]").forEach((button) => button.addEventListener("click", () => setAuthMode(button.dataset.authMode)));

  function setAuthMode(mode) {
    currentAuthMode = mode;
    document.querySelectorAll("[data-auth-mode]").forEach((button) => button.classList.toggle("active", button.dataset.authMode === mode));
    document.getElementById("nameField").hidden = mode !== "register";
    document.getElementById("authName").required = mode === "register";
    document.getElementById("authPassword").autocomplete = mode === "register" ? "new-password" : "current-password";
    document.querySelector(".auth-submit").textContent = mode === "register" ? "Create account" : "Sign in";
    document.getElementById("authMessage").textContent = "";
  }

  document.getElementById("authForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = {
      email: document.getElementById("authEmail").value.trim(),
      password: document.getElementById("authPassword").value,
    };
    if (currentAuthMode === "register") payload.name = document.getElementById("authName").value.trim();
    const message = document.getElementById("authMessage");
    try {
      const result = await api(`/api/${currentAuthMode}`, { method: "POST", body: JSON.stringify(payload) });
      if (result.csrf_token) window.APP_CONFIG.csrfToken = result.csrf_token;
      window.location.reload();
    } catch (error) {
      message.textContent = error.message;
    }
  });

  document.getElementById("logoutButton")?.addEventListener("click", async () => {
    try {
      await api("/api/logout", { method: "POST", body: "{}" });
      window.location.reload();
    } catch (error) { showToast(error.message); }
  });

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
  }

  if (authRequired) {
    openAccountModal();
  }
  loadDashboard();
  loadAdminSummary();
  loadWeather();
  setupMap();
  window.setInterval(() => {
    loadDashboard();
    loadWeather();
  }, 10 * 60 * 1000);
})();
