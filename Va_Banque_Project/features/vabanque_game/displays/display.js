"use strict";

(() => {
  const display = document.body.dataset.display;
  const BOARD_INTRO_STORAGE_KEY = "vabanque-animation-display-intro-id";
  const QUESTION_REVEAL_GROUPS = [
    [
      [1, 2], [1, 4], [2, 5], [2, 6], [3, 1],
      [3, 4], [4, 2], [4, 3], [5, 1], [5, 6],
    ],
    [[1, 1], [3, 2], [2, 3], [5, 4], [4, 5]],
    [[4, 1], [2, 2], [5, 3], [3, 5], [1, 6]],
    [[1, 3], [3, 3], [5, 5], [4, 6]],
  ];
  const INTRO_COVER_DURATION_MS = 1400;
  const CATEGORY_FADE_DURATION_MS = 1650;
  const CATEGORY_DISPLAY_DURATION_MS = 3000;
  const BUZZER_KEY_CODES = new Set([
    "ControlLeft",
    "Space",
    "NumpadEnter",
  ]);
  const ANIMATION_FONT_SIZE_PRESETS = Object.freeze({
    opening_title: {
      cssVariable: "--animation-opening-title-font-size",
      basePixelSize: 240,
      minimumRem: 4.5,
      preferredVw: 16.5,
      maximumRem: 15,
    },
    sliding_title: {
      cssVariable: "--animation-sliding-title-font-size",
      basePixelSize: 60,
      minimumRem: 1.125,
      preferredVw: 4.125,
      maximumRem: 3.75,
    },
    sliding_category: {
      cssVariable: "--animation-sliding-category-font-size",
      basePixelSize: 32,
      minimumRem: 1,
      preferredVw: 3,
      maximumRem: 2,
    },
    board_values: {
      cssVariable: "--animation-board-values-font-size",
      basePixelSize: 80,
      minimumRem: 2.2,
      preferredVw: 5,
      maximumRem: 5,
    },
    board_categories: {
      cssVariable: "--animation-board-categories-font-size",
      basePixelSize: 32,
      minimumRem: 1,
      preferredVw: 1.8,
      maximumRem: 2,
    },
    selected_question: {
      cssVariable: "--animation-selected-question-font-size",
      basePixelSize: 32,
      minimumRem: 1,
      preferredVw: 3,
      maximumRem: 2,
    },
  });
  const connectionState = document.getElementById("connection-state");
  const seenEventIds = new Set();
  let stateVersion = -1;
  let reconnectDelay = 250;
  let reconnectTimer = null;
  let socket = null;
  let currentState = null;
  let introGameId = "";
  let introRunToken = 0;
  let introAnimationStarted = false;
  let animationSelectedQuestionId = null;
  let completedBoardIntroId = "";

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
          renderQuestionDisplay(state);
        }
      }
      if (display === "scoreboard") {
        if (event.type === "DISPLAY_MODE_CHANGED") {
          setFullscreenClass(
            "scoreboard-fullscreen",
            state.scoreboard_display_full_screen,
          );
        }
        renderScoreboard(
          state,
          event.type === "PLAYER_BUZZED" ||
            event.type === "PREMIA_TIME_STARTED",
        );
      }
      if (display === "animation") {
        renderAnimationDisplay(state);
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

  function renderQuestionDisplay(state) {
    setFullscreenClass("question-fullscreen", state.question_display_full_screen);
    const welcome = document.getElementById("welcome-screen");
    const questionScreen = document.getElementById("question-screen");
    const finishedScreen = document.getElementById("finished-screen");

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
    const finalPlaceholder = document.getElementById("final-placeholder");
    if (state.current_round === 3 && state.selected_question_id === null) {
      document.getElementById("question-board").classList.add("hidden");
      document.getElementById("selected-question").classList.add("hidden");
      finalPlaceholder.classList.remove("hidden");
      questionScreen.classList.remove("hidden");
      return;
    }
    finalPlaceholder.classList.add("hidden");
    if (state.selected_question_id === null) {
      document.getElementById("selected-question").classList.add("hidden");
      renderBoard(state);
      document.getElementById("question-board").classList.remove("hidden");
      questionScreen.classList.remove("hidden");
      return;
    }

    const board = document.getElementById("question-board");
    board.classList.add("hidden");
    questionScreen.classList.remove("hidden");
    const selected = document.getElementById("selected-question");
    const isPremia = Boolean(state.is_premia_question);
    selected.classList.toggle("is-premia", isPremia);
    selected.classList.remove("hidden");
    document.getElementById("selected-category").textContent =
      state.selected_category || "";
    document.getElementById("selected-label").textContent =
      state.current_round === 3
        ? "Final Question"
        : `${state.selected_question.label} — ${state.selected_question.points}`;
    const questionText = document.getElementById("question-text");
    questionText.textContent = state.question_text;
    questionText.classList.toggle("hidden", !state.question_revealed);
    document.getElementById("question-feedback").textContent =
      state.feedback || "";
  }

  function renderAnimationDisplay(state) {
    applyAnimationFontSettings(state.animation_font_settings);
    const welcome = document.getElementById("welcome-screen");
    const questionScreen = document.getElementById("question-screen");
    const board = document.getElementById("question-board");
    const intro = document.getElementById("board-intro");

    if (state.status === "not_started") {
      cancelBoardIntro();
      introGameId = "";
      animationSelectedQuestionId = null;
      document.getElementById("selected-question").classList.add("hidden");
      welcome.classList.remove("hidden");
      questionScreen.classList.add("hidden");
      intro.classList.add("hidden");
      board.classList.add("hidden");
      return;
    }

    function applyAnimationFontSettings(settings) {
      for (const [settingName, preset] of Object.entries(
        ANIMATION_FONT_SIZE_PRESETS,
      )) {
        const sizePx = settings && settings[settingName];
        const minimumPx = preset.basePixelSize * 0.5;
        const maximumPx = preset.basePixelSize * 4;
        const scale =
          Number.isInteger(sizePx) &&
          sizePx >= minimumPx &&
          sizePx <= maximumPx
            ? sizePx / preset.basePixelSize
            : 1;
        document.body.style.setProperty(
          preset.cssVariable,
          `clamp(${preset.minimumRem * scale}rem, ` +
            `${preset.preferredVw * scale}vw, ` +
            `${preset.maximumRem * scale}rem)`,
        );
      }
    }

    if (state.current_round === 3) {
      renderAnimationFinalStage(state);
      return;
    }

    if (state.selected_question_id !== null) {
      renderAnimationSelectedQuestion(state);
      return;
    }

    animationSelectedQuestionId = null;
    document.getElementById("selected-question").classList.add("hidden");
    if (!state.board_animation_id) {
      if (introGameId !== state.game_id) {
        cancelBoardIntro();
        introGameId = "";
        intro.classList.add("hidden");
        board.classList.add("hidden");
      }
      welcome.classList.remove("hidden");
      questionScreen.classList.add("hidden");
      return;
    }

    welcome.classList.add("hidden");
    questionScreen.classList.remove("hidden");
    if (hasCompletedBoardIntro(state.board_animation_id)) {
      if (introGameId !== state.game_id) {
        cancelBoardIntro();
        introGameId = state.game_id;
      }
      intro.classList.add("hidden");
      renderBoard(state);
      board.classList.remove("hidden");
      return;
    }

    prepareBoardIntro(state);
    if (!introAnimationStarted) startBoardIntro();
  }

  function renderAnimationSelectedQuestion(state) {
    const welcome = document.getElementById("welcome-screen");
    const questionScreen = document.getElementById("question-screen");
    const board = document.getElementById("question-board");
    const intro = document.getElementById("board-intro");
    const selected = document.getElementById("selected-question");
    const questionId = state.selected_question_id;
    const isPremia = Boolean(state.is_premia_question);
    selected.classList.toggle("is-premia", isPremia);
    selected.classList.remove("is-final");

    welcome.classList.add("hidden");
    questionScreen.classList.remove("hidden");
    intro.classList.add("hidden");

    if (animationSelectedQuestionId !== questionId) {
      cancelBoardIntro();
      if (state.board_animation_id) {
        rememberBoardIntro(state.board_animation_id);
      }

      renderBoard(state);
      board.classList.remove("hidden");
      selected.classList.remove("hidden", "is-popping");
      const selectedCell = [...board.querySelectorAll(".board-question")].find(
        (cell) => cell.dataset.questionId === questionId,
      );
      if (selectedCell) {
        const cellBounds = selectedCell.getBoundingClientRect();
        const viewportWidth = window.innerWidth;
        const viewportHeight = window.innerHeight;
        if (
          cellBounds.width > 0 &&
          cellBounds.height > 0 &&
          viewportWidth > 0 &&
          viewportHeight > 0
        ) {
          selected.style.setProperty(
            "--question-pop-origin-x",
            `${cellBounds.left + cellBounds.width / 2}px`,
          );
          selected.style.setProperty(
            "--question-pop-origin-y",
            `${cellBounds.top + cellBounds.height / 2}px`,
          );
          selected.style.setProperty(
            "--question-pop-scale-x",
            String(cellBounds.width / viewportWidth),
          );
          selected.style.setProperty(
            "--question-pop-scale-y",
            String(cellBounds.height / viewportHeight),
          );
          void selected.offsetWidth;
          selected.classList.add("is-popping");
        } else {
          console.error("The selected question tile has no visible bounds.");
          setConnectionMessage(
            "The selected question could not be animated from its board cell.",
          );
        }
      } else {
        console.error("Could not find the selected Vabanque question tile:", {
          questionId,
        });
        setConnectionMessage(
          "The selected question could not be animated from its board cell.",
        );
      }
      animationSelectedQuestionId = questionId;
    }

    const questionText = document.getElementById("question-text");
    questionText.textContent = state.question_text;
    document.getElementById("selected-category").textContent =
      state.selected_category || "";
    document.getElementById("selected-label").textContent =
      `${state.selected_question.label} — ${state.selected_question.points}`;
    if (isPremia) {
      const premiaTitle = document.getElementById("premia-title");
      premiaTitle.classList.remove("hidden");
      premiaTitle.classList.toggle("is-fading", state.question_revealed);
      selected.classList.toggle(
        "premia-question-revealed",
        state.question_revealed,
      );
      questionText.classList.toggle("hidden", !state.question_revealed);
    } else {
      document.getElementById("premia-title").classList.add("hidden");
      selected.classList.remove("premia-question-revealed");
      questionText.classList.toggle("hidden", !state.question_revealed);
    }
  }

  function renderAnimationFinalStage(state) {
    cancelBoardIntro();
    animationSelectedQuestionId = null;
    introGameId = state.game_id || "";
    const welcome = document.getElementById("welcome-screen");
    const questionScreen = document.getElementById("question-screen");
    const board = document.getElementById("question-board");
    const intro = document.getElementById("board-intro");
    const finalScreen = document.getElementById("final-screen");
    const selected = document.getElementById("selected-question");
    const questionId = state.selected_question_id;

    welcome.classList.add("hidden");
    questionScreen.classList.remove("hidden");
    board.classList.add("hidden");
    intro.classList.add("hidden");
    document.getElementById("premia-title").classList.add("hidden");

    if (questionId === "final_question") {
      finalScreen.classList.add("hidden");
      selected.classList.remove("hidden", "is-popping", "is-premia");
      selected.classList.add("is-final");
      document.getElementById("selected-category").textContent =
        state.selected_category || "";
      document.getElementById("selected-label").textContent = "Final Question";
      const questionText = document.getElementById("question-text");
      questionText.textContent = state.question_text || "";
      questionText.classList.toggle("hidden", !state.question_revealed);
      return;
    }

    selected.classList.add("hidden");
    selected.classList.remove("is-final", "is-premia", "is-popping");
    const finalTitle = document.getElementById("final-title");
    const finalCategory = document.getElementById("final-category");
    finalTitle.textContent = "FINAL";
    finalCategory.textContent = state.final_category?.category || "";
    finalScreen.classList.remove("hidden");
    finalScreen.classList.toggle(
      "is-revealed",
      Boolean(state.final_category_revealed),
    );
  }

  function hasCompletedBoardIntro(animationId) {
    if (typeof animationId !== "string" || !animationId) return false;
    if (completedBoardIntroId === animationId) return true;
    try {
      const completed =
        window.localStorage.getItem(BOARD_INTRO_STORAGE_KEY) === animationId;
      if (completed) completedBoardIntroId = animationId;
      return completed;
    } catch (error) {
      console.error("Could not read the Vabanque intro state:", error);
      setConnectionMessage("The question-board intro could not be remembered.");
      return false;
    }
  }

  function rememberBoardIntro(animationId) {
    if (typeof animationId !== "string" || !animationId) return;
    completedBoardIntroId = animationId;
    try {
      window.localStorage.setItem(BOARD_INTRO_STORAGE_KEY, animationId);
    } catch (error) {
      console.error("Could not save the Vabanque intro state:", error);
      setConnectionMessage("The question-board intro could not be remembered.");
    }
  }

  function prepareBoardIntro(state) {
    const gameId =
      typeof state.game_id === "string" && state.game_id
        ? state.game_id
        : null;
    if (introGameId !== gameId) {
      cancelBoardIntro();
      introGameId = gameId;
      introAnimationStarted = false;
      const intro = document.getElementById("board-intro");
      const currentPanel = document.getElementById("board-intro-current");
      const nextPanel = document.getElementById("board-intro-next");
      intro.classList.remove("is-pushing");
      currentPanel.classList.remove("is-category");
      nextPanel.classList.remove("is-category");
      currentPanel.style.transform = "translate3d(0, 0, 0)";
      nextPanel.style.transform = "translate3d(100%, 0, 0)";
      currentPanel.setAttribute("aria-hidden", "false");
      nextPanel.setAttribute("aria-hidden", "true");
      const introTitle = currentPanel.querySelector(".board-intro-title");
      const introCategory = currentPanel.querySelector(".board-intro-category");
      introTitle.textContent = "VA BANQUE!";
      introTitle.setAttribute("aria-hidden", "false");
      introCategory.textContent = "";
      introCategory.setAttribute("aria-hidden", "true");
      renderBoard(state, {
        categoryLabels: Array(6).fill("Va Banque!"),
        concealedQuestionIds: allQuestionIds(state.current_round),
      });
    }

    document.getElementById("question-board").classList.add("hidden");
    document.getElementById("selected-question")?.classList.add("hidden");
    document.getElementById("board-intro").classList.remove("hidden");
  }

  function cancelBoardIntro() {
    introRunToken += 1;
    introAnimationStarted = false;
  }

  function allQuestionIds(roundNumber) {
    const questionIds = new Set();
    for (let question = 1; question <= 5; question += 1) {
      for (let category = 1; category <= 6; category += 1) {
        questionIds.add(
          `round_${roundNumber}_category_${category}_question_${question}`,
        );
      }
    }
    return questionIds;
  }

  function renderBoard(
    state,
    { categoryLabels = null, concealedQuestionIds = new Set() } = {},
  ) {
    const board = document.getElementById("question-board");
    const used = new Set(state.used_question_ids);
    const cells = [];
    for (let category = 1; category <= 6; category += 1) {
      const cell = document.createElement("div");
      cell.className = "board-cell board-category";
      cell.textContent = categoryLabels
        ? categoryLabels[category - 1]
        : categoryName(state, category);
      cells.push(cell);
    }
    for (let question = 1; question <= 5; question += 1) {
      for (let category = 1; category <= 6; category += 1) {
        const id =
          `round_${state.current_round}_category_${category}_question_${question}`;
        const cell = document.createElement("div");
        cell.className = "board-cell board-question";
        cell.dataset.questionId = id;
        cell.dataset.points = `${question * 100 * (state.current_round === 2 ? 2 : 1)}`;
        cell.classList.toggle("used", used.has(id));
        cell.textContent =
          used.has(id) || concealedQuestionIds.has(id)
            ? ""
            : cell.dataset.points;
        cells.push(cell);
      }
    }
    board.replaceChildren(...cells);
  }

  function categoryName(state, categoryNumber) {
    const category = state.quiz_categories?.[categoryNumber - 1]?.category;
    return typeof category === "string" && category.trim()
      ? category
      : `Category ${categoryNumber}`;
  }

  function revealQuestionCoordinates(coordinates) {
    const board = document.getElementById("question-board");
    for (const [question, category] of coordinates) {
      const cellIndex = 6 + (question - 1) * 6 + (category - 1);
      const cell = board.children[cellIndex];
      if (!cell) {
        console.error("Could not find a Vabanque question tile:", {
          question,
          category,
        });
        setConnectionMessage("The question-board animation could not continue.");
        return;
      }
      if (!cell.classList.contains("used")) {
        cell.textContent = cell.dataset.points || "";
      }
    }
  }

  function introIsCurrent(gameId, runToken) {
    return (
      introRunToken === runToken &&
      currentState !== null &&
      (currentState.status === "active" ||
        currentState.status === "finished") &&
      currentState.game_id === gameId
    );
  }

  function delay(milliseconds) {
    return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
  }

  async function runBoardIntro(gameId, runToken, state) {
    const intro = document.getElementById("board-intro");
    const board = document.getElementById("question-board");
    let currentPanel = document.getElementById("board-intro-current");
    let incomingPanel = document.getElementById("board-intro-next");

    await delay(500);
    if (!introIsCurrent(gameId, runToken)) return;
    intro.classList.add("hidden");
    board.classList.remove("hidden");
    revealQuestionCoordinates(QUESTION_REVEAL_GROUPS[0]);

    for (let groupIndex = 1; groupIndex < QUESTION_REVEAL_GROUPS.length; groupIndex += 1) {
      await delay(500);
      if (!introIsCurrent(gameId, runToken)) return;
      revealQuestionCoordinates(QUESTION_REVEAL_GROUPS[groupIndex]);
    }

    const alreadyRevealed = new Set(
      QUESTION_REVEAL_GROUPS.flat().map(
        ([question, category]) => `${question},${category}`,
      ),
    );
    const remainingCoordinates = [];
    for (let question = 1; question <= 5; question += 1) {
      for (let category = 1; category <= 6; category += 1) {
        if (!alreadyRevealed.has(`${question},${category}`)) {
          remainingCoordinates.push([question, category]);
        }
      }
    }

    await delay(500);
    if (!introIsCurrent(gameId, runToken)) return;
    revealQuestionCoordinates(remainingCoordinates);

    await delay(1000);
    if (!introIsCurrent(gameId, runToken)) return;
    board.classList.add("hidden");
    intro.classList.remove("hidden");

    await delay(1500);
    if (!introIsCurrent(gameId, runToken)) return;
    let introTitle = currentPanel.querySelector(".board-intro-title");
    let introCategory = currentPanel.querySelector(".board-intro-category");
    introCategory.textContent = categoryName(state, 1);
    introCategory.setAttribute("aria-hidden", "false");
    introTitle.setAttribute("aria-hidden", "true");
    currentPanel.classList.add("is-category");
    await delay(CATEGORY_FADE_DURATION_MS);
    if (!introIsCurrent(gameId, runToken)) return;
    await delay(CATEGORY_DISPLAY_DURATION_MS);

    for (let category = 2; category <= 6; category += 1) {
      if (!introIsCurrent(gameId, runToken)) return;
      intro.classList.remove("is-pushing");
      incomingPanel.classList.add("is-resetting");
      incomingPanel.classList.remove("is-category");
      incomingPanel.style.transform = "translate3d(100%, 0, 0)";
      incomingPanel.querySelector(".board-intro-title").setAttribute(
        "aria-hidden",
        "false",
      );
      const incomingCategory = incomingPanel.querySelector(
        ".board-intro-category",
      );
      incomingCategory.textContent = "";
      incomingCategory.setAttribute("aria-hidden", "true");
      incomingPanel.setAttribute("aria-hidden", "false");
      currentPanel.setAttribute("aria-hidden", "true");
      void incomingPanel.offsetWidth;
      incomingPanel.classList.remove("is-resetting");
      intro.classList.add("is-pushing");
      void currentPanel.offsetWidth;
      currentPanel.style.transform = "translate3d(-100%, 0, 0)";
      incomingPanel.style.transform = "translate3d(0, 0, 0)";
      await delay(INTRO_COVER_DURATION_MS);
      if (!introIsCurrent(gameId, runToken)) return;
      intro.classList.remove("is-pushing");
      [currentPanel, incomingPanel] = [incomingPanel, currentPanel];
      introTitle = currentPanel.querySelector(".board-intro-title");
      introCategory = currentPanel.querySelector(".board-intro-category");
      introCategory.textContent = categoryName(state, category);
      introCategory.setAttribute("aria-hidden", "false");
      introTitle.setAttribute("aria-hidden", "true");
      currentPanel.classList.add("is-category");
      await delay(CATEGORY_FADE_DURATION_MS);
      if (!introIsCurrent(gameId, runToken)) return;
      await delay(CATEGORY_DISPLAY_DURATION_MS);
    }

    if (!introIsCurrent(gameId, runToken)) return;
    intro.classList.add("hidden");
    renderBoard(currentState);
    board.classList.remove("hidden");
    rememberBoardIntro(currentState.board_animation_id);
  }

  function startBoardIntro() {
    if (
      display !== "animation" ||
      introAnimationStarted ||
      !currentState ||
      (currentState.status !== "active" &&
        currentState.status !== "finished") ||
      !currentState.board_animation_id
    ) {
      return;
    }
    const gameId =
      typeof currentState.game_id === "string" && currentState.game_id
        ? currentState.game_id
        : null;
    if (introGameId !== gameId) return;

    introAnimationStarted = true;
    const runToken = ++introRunToken;
    void runBoardIntro(gameId, runToken, currentState);
  }

  function renderScoreboard(state, shouldFlashBuzzedPlayer = false) {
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
    updateAnswerTimers();
    if (shouldFlashBuzzedPlayer) flashBuzzedPlayer(state);
  }

  function createTeamCard(team) {
    const card = document.createElement("article");
    card.className = "team-card";
    card.dataset.teamId = team.team_id;
    const timer = document.createElement("div");
    timer.className = "answer-timer";
    timer.setAttribute("aria-hidden", "true");
    for (let index = 0; index < 10; index += 1) {
      const box = document.createElement("span");
      box.className = "answer-timer-box";
      timer.appendChild(box);
    }
    const score = document.createElement("div");
    score.className = "team-score";
    const divider = document.createElement("div");
    divider.className = "team-divider";
    const name = document.createElement("div");
    name.className = "team-name";
    card.append(timer, score, divider, name);
    return card;
  }

  function updateAnswerTimers() {
    if (display !== "scoreboard" || !currentState) return;
    const state = currentState;
    const startedAt = state.timer_started_at;
    const deadline = state.timer_deadline;
    const now = Date.now() / 1000;
    const timerActive =
      state.phase === "answering" &&
      Number.isFinite(startedAt) &&
      Number.isFinite(deadline) &&
      now < deadline;
    const totalDuration =
      Number.isFinite(startedAt) && Number.isFinite(deadline)
        ? deadline - startedAt
        : 0;
    const answererTeam =
      Number.isInteger(state.buzzed_player_index)
        ? state.teams[state.buzzed_player_index]
        : null;
    document.querySelectorAll(".team-card").forEach((card) => {
      const playerTimerActive =
        timerActive &&
        answererTeam !== null &&
        card.dataset.teamId === answererTeam.team_id;
      const timer = card.querySelector(".answer-timer");
      timer.classList.toggle("is-active", playerTimerActive);
      timer.querySelectorAll(".answer-timer-box").forEach((box, index) => {
        const distanceFromEdge = Math.min(index, 9 - index);
        const clearsAt =
          distanceFromEdge === 4 ? totalDuration : distanceFromEdge + 1;
        const isLit =
          playerTimerActive &&
          now < startedAt + clearsAt &&
          now < deadline;
        box.classList.toggle("is-lit", isLit);
      });
    });
  }

  function flashBuzzedPlayer(state) {
    const playerIndex = state.buzzed_player_index;
    if (!Number.isInteger(playerIndex) || !state.teams[playerIndex]) return;
    const card = document.querySelector(
      `[data-team-id="${state.teams[playerIndex].team_id}"]`,
    );
    if (!card) return;
    card.classList.remove("buzz-flash");
    void card.offsetWidth;
    card.classList.add("buzz-flash");
    window.setTimeout(() => card.classList.remove("buzz-flash"), 350);
  }

  function renderFinalScores(teams) {
    const finalScores = document.getElementById("final-scores");
    finalScores.replaceChildren();
    teams.forEach((team) => {
      const line = document.createElement("p");
      line.textContent = `${team.name}: ${Number(team.score).toLocaleString()}`;
      finalScores.appendChild(line);
    });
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

  function handlePlayerBuzz(event) {
    const isBuzzerKey = BUZZER_KEY_CODES.has(event.code);
    const isEnterKey = event.code === "Enter" || event.key === "Enter";
    if (!isBuzzerKey && !isEnterKey) return;
    event.preventDefault();
    event.stopPropagation();
    if (
      display !== "question" ||
      !isBuzzerKey ||
      event.repeat ||
      !socket ||
      socket.readyState !== WebSocket.OPEN
    ) return;
    socket.send(JSON.stringify({ type: "buzz", key: event.code }));
  }

  function preventCtrlWheelZoom(event) {
    if (!event.ctrlKey) return;
    event.preventDefault();
    event.stopPropagation();
  }

  installFullscreenToggle();
  if (display === "scoreboard") {
    window.setInterval(updateAnswerTimers, 100);
  }
  window.addEventListener("keydown", handlePlayerBuzz, true);
  window.addEventListener(
    "wheel",
    preventCtrlWheelZoom,
    { capture: true, passive: false },
  );
  connect();
})();
