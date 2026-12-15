"use strict";

(() => {
  const display = document.body.dataset.display;
  const QUESTION_ANIMATION_DURATION_MS = 1000 / 1.3;
  const connectionState = document.getElementById("connection-state");
  const seenEventIds = new Set();
  let stateVersion = -1;
  let reconnectDelay = 250;
  let reconnectTimer = null;
  let socket = null;
  let currentState = null;
  let animatedAnswerQuestionId = null;

  function setConnectionMessage(message) {
    if (connectionState) connectionState.textContent = message;
  }

  function connect() {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(`${protocol}//${window.location.host}/ws/${display}`);

    socket.addEventListener("open", () => {
      reconnectDelay = 250;
      setConnectionMessage("Connected");
    });

    socket.addEventListener("message", (message) => {
      let event;
      try {
        event = JSON.parse(message.data);
      } catch (error) {
        console.error("Invalid Vabanque event JSON:", error);
        socket.close(1002, "Invalid event JSON");
        return;
      }

      if (event && event.type === "BUZZ_REJECTED") {
        setConnectionMessage(event.reason || "Buzz was not accepted.");
        return;
      }
      if (!isValidEvent(event)) {
        console.error("Ignoring invalid Vabanque event:", event);
        return;
      }
      if (seenEventIds.has(event.event_id)) return;
      if (event.state_version < stateVersion) return;
      if (event.type !== "STATE_SYNC" && event.state_version <= stateVersion) {
        return;
      }

      seenEventIds.add(event.event_id);
      if (seenEventIds.size > 100) {
        seenEventIds.delete(seenEventIds.values().next().value);
      }
      stateVersion = event.state_version;
      const state = event.payload.state;
      currentState = state;
      if (display === "question") {
        if (event.type === "DISPLAY_MODE_CHANGED") {
          setFullscreenClass(
            "question-fullscreen",
            state.question_display_full_screen,
          );
        } else if (event.type !== "SCORE_UPDATED") {
          renderQuestionDisplay(state, event.type);
        }
      }
      if (display === "scoreboard") {
        if (event.type === "DISPLAY_MODE_CHANGED") {
          setFullscreenClass(
            "scoreboard-fullscreen",
            state.scoreboard_display_full_screen,
          );
        } else if (
          event.type === "SCORE_UPDATED" ||
          event.type === "STATE_SYNC" ||
          event.type === "GAME_STARTED" ||
          event.type === "GAME_RESET" ||
          event.type === "GAME_FINISHED"
        ) {
          renderScoreboard(state);
        }
      }
      if (display === "controller") notifyController(stateVersion);
    });

    socket.addEventListener("close", () => {
      setConnectionMessage("Reconnecting");
      scheduleReconnect();
    });
    socket.addEventListener("error", () => socket.close());
  }

  function isValidEvent(event) {
    return (
      event !== null &&
      typeof event === "object" &&
      typeof event.event_id === "string" &&
      typeof event.type === "string" &&
      Number.isInteger(event.state_version) &&
      event.payload !== null &&
      typeof event.payload === "object" &&
      event.payload.state !== null &&
      typeof event.payload.state === "object" &&
      event.payload.state.state_version === event.state_version
    );
  }

  function scheduleReconnect() {
    if (reconnectTimer !== null) return;
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null;
      reconnectDelay = Math.min(reconnectDelay * 2, 5000);
      connect();
    }, reconnectDelay);
  }

  function notifyController(version) {
    const windowState = window.parent;
    windowState.__vabanqueObservedVersion = Math.max(
      windowState.__vabanqueObservedVersion || 0,
      version,
    );
    if (version <= (windowState.__vabanqueRenderedVersion || 0)) return;
    const button = windowState.document.querySelector(
      ".st-key-vabanque-event-sync button",
    );
    if (button && !button.disabled) button.click();
  }

  function renderQuestionDisplay(state, eventType) {
    setFullscreenClass("question-fullscreen", state.question_display_full_screen);
    const welcome = document.getElementById("welcome-screen");
    const questionScreen = document.getElementById("question-screen");
    const finishedScreen = document.getElementById("finished-screen");
    if (state.selected_question_id === null) {
      animatedAnswerQuestionId = null;
    } else if (eventType === "QUESTION_SELECTED") {
      animatedAnswerQuestionId = state.selected_question_id;
    }

    if (state.status === "not_started") {
      welcome.classList.remove("hidden");
      questionScreen.classList.add("hidden");
      finishedScreen.classList.add("hidden");
      return;
    }

    welcome.classList.add("hidden");
    if (state.status === "finished") {
      questionScreen.classList.add("hidden");
      finishedScreen.classList.remove("hidden");
      renderFinalScores(state.teams);
      return;
    }

    finishedScreen.classList.add("hidden");
    questionScreen.classList.remove("hidden");
    if (state.selected_question_id === null) {
      renderBoard(state);
      document.getElementById("question-board").classList.remove("hidden");
      document.getElementById("selected-question").classList.add("hidden");
      return;
    }

    const board = document.getElementById("question-board");
    const sourceTile =
      eventType === "QUESTION_SELECTED"
        ? Array.from(board.children).find(
            (cell) => cell.dataset.questionId === state.selected_question_id,
          )
        : null;
    const sourceRect = sourceTile ? sourceTile.getBoundingClientRect() : null;
    board.classList.add("hidden");
    const selected = document.getElementById("selected-question");
    selected.classList.remove("hidden");
    document.getElementById("selected-category").textContent =
      state.selected_category || "";
    document.getElementById("selected-label").textContent =
      `${state.selected_question.label} — ${state.selected_question.points}`;
    const questionText = document.getElementById("question-text");
    questionText.textContent = state.question_text;
    questionText.classList.toggle("hidden", !state.question_revealed);
    const answerText = document.getElementById("answer-text");
    answerText.textContent = state.answer_text;
    answerText.classList.toggle(
      "hidden",
      !state.answer_revealed &&
        animatedAnswerQuestionId !== state.selected_question_id,
    );
    document.getElementById("question-feedback").textContent =
      state.feedback || "";
    if (sourceRect) {
      animateQuestionFromTile(selected, sourceRect);
    }
  }

  function renderBoard(state) {
    const board = document.getElementById("question-board");
    const used = new Set(state.used_question_ids);
    const cells = [];
    for (let category = 1; category <= 6; category += 1) {
      const cell = document.createElement("div");
      cell.className = "board-cell board-category";
      cell.textContent = `Category ${category}`;
      cells.push(cell);
    }
    for (let question = 1; question <= 5; question += 1) {
      for (let category = 1; category <= 6; category += 1) {
        const id =
          `round_${state.current_round}_category_${category}_question_${question}`;
        const cell = document.createElement("div");
        cell.className = "board-cell board-question";
        cell.dataset.questionId = id;
        cell.classList.toggle("used", used.has(id));
        cell.textContent = used.has(id) ? "" : `${question * 100}`;
        cells.push(cell);
      }
    }
    board.replaceChildren(...cells);
  }

  function renderScoreboard(state) {
    setFullscreenClass(
      "scoreboard-fullscreen",
      state.scoreboard_display_full_screen,
    );
    const welcome = document.getElementById("welcome-screen");
    const scoreboard = document.getElementById("scoreboard-screen");
    if (state.status === "not_started") {
      welcome.classList.remove("hidden");
      scoreboard.classList.add("hidden");
      return;
    }

    welcome.classList.add("hidden");
    scoreboard.classList.remove("hidden");
    const container = document.getElementById("team-scores");
    for (const team of state.teams) {
      let card = container.querySelector(`[data-team-id="${team.team_id}"]`);
      if (!card) {
        card = createTeamCard(team);
        container.appendChild(card);
      }
      const name = card.querySelector(".team-name");
      if (name.textContent !== team.name) name.textContent = team.name;
      const score = card.querySelector(".team-score");
      const formattedScore = Number(team.score).toLocaleString();
      if (score.textContent !== formattedScore) {
        score.textContent = formattedScore;
      }
    }
    const rankedTeams = [...state.teams].sort(
      (left, right) => right.score - left.score,
    );
    rankedTeams.forEach((team, rank) => {
      const card = container.querySelector(`[data-team-id="${team.team_id}"]`);
      card.style.order = String(rank);
    });
  }

  function createTeamCard(team) {
    const card = document.createElement("article");
    card.className = "team-card";
    card.dataset.teamId = team.team_id;
    const score = document.createElement("div");
    score.className = "team-score";
    const divider = document.createElement("div");
    divider.className = "team-divider";
    const name = document.createElement("div");
    name.className = "team-name";
    card.append(score, divider, name);
    return card;
  }

  function renderFinalScores(teams) {
    const finalScores = document.getElementById("final-scores");
    finalScores.replaceChildren();
    [...teams]
      .sort((left, right) => right.score - left.score)
      .forEach((team) => {
        const line = document.createElement("p");
        line.textContent = `${team.name}: ${Number(team.score).toLocaleString()}`;
        finalScores.appendChild(line);
      });
  }

  function animateQuestionFromTile(element, sourceRect) {
    if (typeof element.animate !== "function") return;

    const scaleX = sourceRect.width / window.innerWidth;
    const scaleY = sourceRect.height / window.innerHeight;
    element.style.transformOrigin = "top left";
    element.animate(
      [
        {
          transform:
            `translate3d(${sourceRect.left}px, ${sourceRect.top}px, 0) ` +
            `scale(${scaleX}, ${scaleY})`,
          borderRadius: "2px",
        },
        {
          transform: "translate3d(0, 0, 0) scale(1, 1)",
          borderRadius: "0",
        },
      ],
      {
        duration: QUESTION_ANIMATION_DURATION_MS,
        easing: "cubic-bezier(0.22, 0.61, 0.36, 1)",
      },
    );
  }

  function setFullscreenClass(className, enabled) {
    document.body.classList.toggle(className, Boolean(enabled));
  }

  function installFullscreenToggle() {
    const button = document.getElementById("fullscreen-toggle");
    if (!button) return;

    document.addEventListener("fullscreenchange", () => {
      const active = Boolean(document.fullscreenElement);
      const label = active ? "Exit fullscreen" : "Enter fullscreen";
      button.setAttribute("aria-label", label);
      button.title = label;
    });
    button.addEventListener("click", () => {
      if (!document.fullscreenEnabled) {
        setConnectionMessage("Fullscreen is unavailable in this browser.");
        return;
      }
      const action = document.fullscreenElement
        ? document.exitFullscreen()
        : document.documentElement.requestFullscreen();
      action.catch((error) => {
        console.error("Could not change fullscreen mode:", error);
        setConnectionMessage("Fullscreen could not be changed.");
      });
    });
  }

  function playerIndexForKey(event) {
    if (event.code === "ControlLeft") return 0;
    if (event.code === "Space") return 1;
    if (
      event.code === "NumpadEnter" ||
      (event.key === "Enter" && event.location === 3)
    ) {
      return 2;
    }
    return null;
  }

  function handlePlayerBuzz(event) {
    if (
      display !== "question" ||
      !currentState ||
      currentState.phase !== "buzz_open" ||
      event.repeat
    ) {
      return;
    }
    const playerIndex = playerIndexForKey(event);
    if (
      playerIndex === null ||
      !currentState.eligible_player_indices.includes(playerIndex) ||
      !socket ||
      socket.readyState !== WebSocket.OPEN
    ) {
      return;
    }

    event.preventDefault();
    event.stopPropagation();
    socket.send(JSON.stringify({ type: "BUZZ", player_index: playerIndex }));
  }

  installFullscreenToggle();
  document.addEventListener("keydown", handlePlayerBuzz, true);
  connect();
})();
