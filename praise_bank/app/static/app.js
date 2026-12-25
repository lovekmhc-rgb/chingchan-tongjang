// 칭찬통장 화면 (뼈대). 꾸밈 없이 동작만 한다.
// 서버가 내려 주는 상태(state)를 받아 화면 조각(section)별로 그린다.
"use strict";

const app = document.getElementById("app");
const who = document.getElementById("who");
const banner = document.getElementById("banner");
const toastBox = document.getElementById("toast");

let state = null;          // 서버에서 받은 최신 상태
let sections = {};         // 화면 조각: 내용이 바뀐 조각만 다시 그린다
let viewKey = "";          // 누구 화면인지 (바뀌면 전부 새로 그림)
let reasonsOpen = false;   // "항목 고치기"를 펼쳐 두었는지
let shopOpen = false;      // "이용권 고치기"를 펼쳐 두었는지
let eventsOpen = false;    // "이벤트 고치기"를 펼쳐 두었는지
const eventEnd = {};       // 하는 중인 이벤트가 끝나는 때 (ms): 이벤트 번호 → 시각. 남은 시간을 1초마다 다시 계산하려고
let viewAs = null;         // 엄마 아빠가 보고 있는 아이 화면 (아이 id). 없으면 내 화면
let coolUntil = { preset: 0, custom: 0 };   // 다시 보낼 수 있는 때 (칭찬 단추 / 직접 쓰기)
const tickers = {};        // 1초마다 다시 계산해 보여 줄 것들 (남은 시간)
let historyPage = 0;       // 내역의 몇 번째 쪽을 보고 있는지 (0 = 가장 새 것)
const PAGE_SIZE = 10;      // 내역 한 쪽에 보이는 줄 수
const form = {             // 입력하던 값은 화면이 다시 그려져도 남도록 따로 보관
  give: { child: null, points: 1, reason: "", picked: [] },   // picked: 고른 칭찬 단추의 id 들
  ask: { points: 1, reason: "", picked: [] },   // picked: 고른 칭찬 단추의 id 들
  exchange: { points: 1 },
  newReason: { label: "", points: 1, emoji: "" },
  editReason: null,        // 고치는 중인 항목 { id, label, points, emoji }
  newEvent: { name: "", points: 1, minutes: 5, emoji: "" },
  editEvent: null,         // 고치는 중인 이벤트 { id, name, points, minutes, emoji }
  newItem: { name: "", price: 5, emoji: "" },
  editItem: null,          // 고치는 중인 이용권 { key, name, price, emoji }
  hunt: { minutes: 30 },   // 보물찾기 시간(분)
};
let morningUntil = 0;      // 아침 미션을 끝낼 수 있게 되는 때 (ms)
const morningForm = { answers: [], wrong: [], busy: false, auto: false };   // 퀴즈에서 고른 답 (화면이 다시 그려져도 남도록)
let huntUntil = 0;         // 보물찾기가 끝나는 때 (남은 시간을 1초마다 다시 계산하려고)
let lastMiss = null;       // 마지막으로 보여 준 "이미 찾은 보물" 번호 (처음 켤 때는 옛 것을 건너뜀)
let huntExpired = false;   // 시간이 다 된 뒤 화면을 한 번만 새로 받으려고

// ---------------------------------------------------------------- 도구
function el(tag, props, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node[key] = value;
  }
  for (const kid of kids.flat()) {
    if (kid != null && kid !== false) node.append(kid);   // 글자는 그대로 글자로만 들어간다
  }
  return node;
}

async function api(path, body) {
  const res = await fetch(path, body === undefined ? { cache: "no-store" } : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.error || "문제가 생겼어요."), { data, status: res.status });
  return data;
}

let toastTimer = null;
function toast(text, isError) {
  toastBox.textContent = text;
  toastBox.className = isError ? "error" : "";
  toastBox.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toastBox.hidden = true; }, 3000);
}

async function act(path, body, doneText) {
  try {
    const data = await api(path, body);
    if (doneText) toast(doneText);
    if (data.state) { state = data.state; render(); } else { await refresh(); }
    return true;
  } catch (err) {
    if (err.data && err.data.error === "unregistered") { showUnregistered(err.data); return false; }
    toast(err.message, true);
    return false;
  }
}

const won = (points) => (points * state.point_value).toLocaleString("ko-KR") + "원";
const nameOf = (id) => (state.names && state.names[id]) || id;
function when(iso) {
  return new Date(iso).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
// 아이의 캐릭터 고양이 그림. kind 는 "yellow" 또는 "black", 없으면 아무것도 그리지 않는다.
function cat(kind, size) {
  if (kind !== "yellow" && kind !== "black") return null;
  const span = el("span", { class: "cat" });
  span.innerHTML = '<svg viewBox="0 0 80 80" width="' + size + '" height="' + size + '" aria-hidden="true"><use href="#cat-' + kind + '"/></svg>';
  return span;
}
// 남은 시간을 읽기 쉬운 말로. 예: 45초, 12분 30초
function waitText(seconds) {
  const m = Math.floor(seconds / 60), r = seconds % 60;
  return m ? m + "분" + (r ? " " + r + "초" : "") : r + "초";
}
const secondsLeft = (kind) => Math.max(0, Math.ceil((coolUntil[kind] - Date.now()) / 1000));
function signed(points) {
  return el("span", { class: points >= 0 ? "plus" : "minus" }, (points > 0 ? "+" : "") + points + "점");
}

// 내용이 바뀐 조각만 다시 그린다. (5초마다 새로 받아도 입력 중인 칸이 지워지지 않게)
// 엄마 아빠 화면은 칸들을 묶음(그룹)으로 나누어, 필요한 묶음만 펼쳐 본다.
// 어느 묶음을 펼쳤는지는 이 폰에 기억해 둔다 (기억이 안 되는 곳이면 처음 모양으로 돌아간다).
let groups = {};           // 묶음: { key → { node, body, badge } }
let curGroup = null;       // 지금 그리는 칸이 들어갈 묶음 (없으면 화면 바로 아래)
const GROUP_STORE = "praise-bank-groups";
function groupMemory() {
  try { return JSON.parse(localStorage.getItem(GROUP_STORE) || "{}") || {}; } catch (e) { return {}; }
}
function rememberGroup(key, open) {
  try { localStorage.setItem(GROUP_STORE, JSON.stringify({ ...groupMemory(), [key]: open })); } catch (e) { /* 기억 못 해도 괜찮다 */ }
}
function group(key, title, defaultOpen) {
  let g = groups[key];
  if (!g) {
    const saved = groupMemory()[key];
    const badge = el("span", { class: "badge", hidden: true });
    const body = el("div", { class: "gbody" });
    const node = el("details", { class: "group", id: "grp-" + key, open: saved === undefined ? !!defaultOpen : !!saved },
      el("summary", { onclick: () => setTimeout(() => rememberGroup(key, node.open), 0) },
        el("span", { class: "gtitle" }, title), badge),
      body);
    g = groups[key] = { node, body, badge };
    app.append(node);
  }
  return g;
}
// 묶음 이름 옆의 작은 알림 (예: 확인할 것 3). 비우면 감춘다.
function groupBadge(key, text, hot) {
  const b = groups[key].badge;
  b.textContent = text || "";
  b.hidden = !text;
  b.classList.toggle("hot", !!hot);
}

function section(key, title, signature, build) {
  let sec = sections[key];
  if (!sec) {
    sec = sections[key] = { node: el("section", { id: "sec-" + key }), sig: null };
    (curGroup ? groups[curGroup].body : app).append(sec.node);
  }
  const sig = JSON.stringify(signature);
  if (sec.sig === sig) return;
  sec.sig = sig;
  sec.node.replaceChildren(el("h2", {}, title), ...[build()].flat().filter((n) => n != null && n !== false));
}

function stepper(target, key, min, max, unit = "점") {
  const input = el("input", {
    type: "number", min, max, value: target[key], inputMode: "numeric",
    oninput: () => { target[key] = parseInt(input.value, 10) || 0; },
    // 칸을 누르면 적혀 있던 숫자가 모두 선택되어, 지우지 않고 바로 새 숫자를 쓸 수 있다.
    // (폰에서는 누른 직후에 선택이 풀리기도 해서 한 박자 늦게 고른다.)
    onfocus: () => setTimeout(() => input.select(), 0),
    onclick: () => input.select(),
    // 비워 둔 채로 나가면 가장 작은 점수로 되돌린다.
    onblur: () => { if (input.value === "") { const v = Math.max(min, 1); input.value = v; target[key] = v; } },
  });
  const bump = (delta) => {
    const next = Math.min(max, Math.max(min, (parseInt(input.value, 10) || 0) + delta));
    input.value = next;
    target[key] = next;
  };
  const node = el("span", { class: "row" },
    el("button", { type: "button", onclick: () => bump(-1), ariaLabel: "1" + unit + " 줄이기" }, "−"),
    input,
    el("button", { type: "button", onclick: () => bump(1), ariaLabel: "1" + unit + " 늘리기" }, "+"),
    unit);
  node.setValue = (value) => { input.value = value; target[key] = value; };
  return node;
}


// 내역은 한 쪽에 PAGE_SIZE 줄만 보여 주고, 더 있으면 아래 단추로 넘겨 본다.
function historyList(showChild, canRevoke) {
  const all = state.history;
  if (!all.length) return el("p", { class: "muted" }, "아직 적힌 게 없어요.");
  const pages = Math.ceil(all.length / PAGE_SIZE);
  historyPage = Math.min(Math.max(historyPage, 0), pages - 1);
  const go = (delta) => { historyPage += delta; render(); };
  const rows = all.slice(historyPage * PAGE_SIZE, (historyPage + 1) * PAGE_SIZE);
  return [
    el("ul", { class: "list" }, rows.map((h) => el("li", { class: h.revoked ? "revoked" : "" },
      signed(h.points),
      el("span", { class: "what" }, (showChild ? nameOf(h.child) + " · " : "") + h.reason + (h.revoked ? " (취소됨)" : "")),
      el("span", { class: "when" }, nameOf(h.actor) + " · " + when(h.created_at)),
      canRevoke && !h.revoked && h.points > 0 && (h.kind === "request" || h.kind === "give") && el("button", {
        type: "button", class: "small",
        onclick: () => { if (confirm(nameOf(h.child) + "의 \"" + h.reason + "\" " + h.points + "점을 취소할까요?")) act("api/revoke", { id: h.id }, h.points + "점을 취소했어요."); },
      }, "취소")))),
    pages > 1 && el("div", { class: "pager" },
      el("button", { type: "button", class: "small", disabled: historyPage === 0, onclick: () => go(-1) }, "◀ 앞으로"),
      el("span", { class: "muted" }, (historyPage + 1) + " / " + pages),
      el("button", { type: "button", class: "small", disabled: historyPage === pages - 1, onclick: () => go(1) }, "뒤로 ▶")),
  ];
}

// ---------------------------------------------------------------- 아침 미션
function morningChild(mo) {
  if (!mo.open) return null;
  if (mo.done) return el("p", { class: "label allfound" }, "🎉 오늘 아침 미션 성공! 일찍 일어나서 멋져요. (+" + (mo.points || 1) + "점)");
  const move = mo.mission.move;
  if (!mo.started) {
    return [
      el("p", {}, "일찍 일어났구나! 👏 퀴즈를 풀고, " + (mo.tag_enabled
        ? "휴대폰을 들고 " + (mo.tag_place ? mo.tag_place + "에 있는 " : "") + "스티커에 폰을 대고, " + (mo.steps_needed || 50) + "걸음을 걸으면 "
        : "휴대폰을 가지고 " + (mo.steps_needed || 50) + "걸음을 걸으면 ") + (mo.points || 1) + "점을 받아요."),
      el("p", { class: "muted" }, "오늘 미션: " + move.emoji + " " + move.title),
      el("button", { type: "button", class: "primary", onclick: () => { morningForm.answers = []; morningForm.wrong = []; morningForm.auto = false; act("api/morning/start", {}, "좋아요! 몸을 깨워 봐요 💪"); } }, "미션 시작!"),
    ];
  }
  const quiz = mo.mission.quiz;
  const status = el("p", { class: "label" });
  const need = mo.steps_needed || 50;
  const tagNeed = !!mo.tag_required;                 // 스티커를 찍어야 하는 설정인지
  const tagUnread = tagNeed && mo.tag_ok === false;  // 스티커를 읽을 수 없는지
  const unread = mo.steps_ok === false || tagUnread; // 걸음 수나 스티커를 읽을 수 없으면 엄마 아빠에게 확인을 부탁한다
  const place = mo.tag_place ? mo.tag_place + "에 있는 " : "";
  const steps = mo.steps || 0;
  const stepBox = unread
    ? el("p", { class: "label" }, (tagUnread ? "📍 스티커나 " : "") + "👣 걸음 수를 읽을 수 없어요. 퀴즈를 다 맞히면 엄마 아빠에게 확인을 부탁할 수 있어요.")
    : el("div", {}, ...[
      el("p", { class: "label" }, "👣 걸음 수 " + Math.min(steps, need) + " / " + need + (steps >= need ? " ✅" : "")),
      tagNeed ? el("p", { class: "label" }, "📍 " + place + "스티커에 폰 대기 " + (mo.tag_scanned ? "✅" : "— 아직이에요")) : null,
    ].filter(Boolean));
  const tagDone = !tagNeed || mo.tag_scanned;
  const done = el("button", { type: "button", class: "primary" }, unread ? "엄마 아빠에게 확인 부탁하기" : "다 했어요!");
  const refreshButton = () => {
    const left = Math.max(0, Math.ceil((morningUntil - Date.now()) / 1000));
    const all = quiz.every((_, i) => morningForm.answers[i] != null);
    status.textContent = left > 0
      ? "몸을 움직이는 중! " + clock(left) + " 뒤에 끝낼 수 있어요"
      : (all ? (unread ? "다 골랐어요. 아래 단추를 눌러요"
                 : !tagDone ? "퀴즈를 다 골랐어요! 이제 " + place + "스티커에 폰을 대 봐요 📍"
                 : steps >= need ? "다 됐어요! 바로 확인할게요" : "퀴즈를 다 골랐어요! 이제 " + (need - steps) + "걸음 더 걸어요. (걸음 숫자는 1분쯤마다 올라와요)")
             : "퀴즈를 풀어요");
    done.disabled = left > 0 || !all || morningForm.busy;
    // 걸음 수가 채워지면 단추를 누르지 않아도 한 번 자동으로 확인한다. (안 되면 아이가 직접 누른다)
    if (all && left <= 0 && !unread && tagDone && steps >= need && !morningForm.busy && !morningForm.auto) {
      morningForm.auto = true;
      done.click();
    }
  };
  tickers.morning = refreshButton;
  done.onclick = async () => {
    morningForm.busy = true; refreshButton();
    try {
      const ask = unread;
      const data = await api(ask ? "api/morning/ask" : "api/morning/finish", { answers: morningForm.answers });
      if (data.result && data.result.asked) {
        toast("엄마 아빠에게 확인을 부탁했어요! 🙏");
        state = data.state; render();
      } else if (data.result && data.result.ok) {
        morningForm.answers = []; morningForm.wrong = [];
        toast("🎉 아침 미션 성공! +" + data.result.points + "점");
        state = data.state; render();
      } else if (data.result && data.result.notag) {
        toast("스티커를 아직 안 찍었어요! " + place + "스티커에 폰을 대 봐요 📍", true);
        state = data.state || state; render();
      } else if (data.result && (data.result.short || data.result.nosensor)) {
        toast(data.result.short ? "아직 " + data.result.short + "걸음 남았어요! 더 걸어요 👣 (숫자가 올라오는 데 1분쯤 걸려요. 잠깐 뒤에 다시 눌러 봐요)" : "걸음 수나 스티커를 읽을 수 없어요. 확인 단추가 나올 거예요.", true);
        state = data.state || state; render();
      } else {
        const wrong = (data.result && data.result.wrong) || [];
        morningForm.wrong = wrong;
        wrong.forEach((i) => { morningForm.answers[i] = null; });
        toast("틀린 문제가 있어요. 다시 골라 봐요! 🤔", true);
        state = data.state || state; render();
      }
    } catch (err) {
      toast(err.message, true);
    } finally {
      morningForm.busy = false; refreshButton();
    }
  };
  const quizBox = quiz.map((q, i) => el("div", { class: "quiz" + (morningForm.wrong.includes(i) ? " wrong" : "") },
    el("p", {}, (i + 1) + ". " + q.q),
    el("div", { class: "row" }, q.options.map((o, j) => el("button", {
      type: "button", class: "small" + (morningForm.answers[i] === j ? " primary" : ""),
      onclick: (e) => {
        morningForm.answers[i] = j;
        morningForm.auto = false;
        morningForm.wrong = morningForm.wrong.filter((w) => w !== i);
        e.currentTarget.parentNode.querySelectorAll("button").forEach((b) => b.classList.remove("primary"));
        e.currentTarget.classList.add("primary");
        refreshButton();
      },
    }, o)))));
  refreshButton();
  return [
    el("p", {}, move.emoji + " " + move.title),
    el("ol", { class: "steps" }, move.steps.map((t) => el("li", {}, t))),
    stepBox,
    status,
    el("h3", {}, "퀴즈"),
    ...quizBox,
    done,
  ];
}

function morningParent(mo) {
  const kids = state.children;
  const parts = kids.map((k) => k.name + (mo.done && mo.done[k.id] ? " ✅" : (mo.started || []).includes(k.id) ? " ⏳" : " —"));
  const forced = mo.forced_left || 0;
  return [
    el("p", {}, parts.join("   ")),
    el("p", { class: "muted" }, forced
      ? "엄마 아빠가 열어 두었어요. 앞으로 약 " + Math.ceil(forced / 60) + "분 동안 아이들이 할 수 있어요."
      : (mo.open ? "지금은 아침 미션 시간이에요 (토요일만 쉬어요, 6:00~7:30)."
                 : "지금은 닫혀 있어요. 아이들이 늦었다면 잠깐 열어 줄 수 있어요.")),
    el("div", { class: "row" },
      el("button", { type: "button", class: "small primary", onclick: () => act("api/morning/open", { minutes: 30 }, "아침 미션을 30분 동안 열었어요") },
        forced ? "30분 더 열기" : "30분 열어 주기"),
      forced ? el("button", { type: "button", class: "small", onclick: () => act("api/morning/close", {}, "아침 미션을 닫았어요") }, "닫기") : null),
  ];
}

// ---------------------------------------------------------------- 보물찾기
const huntLeft = () => Math.max(0, Math.ceil((huntUntil - Date.now()) / 1000));
const clock = (seconds) => Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
function treasureOf(tag) {
  return (state.hunt.treasures || []).find((t) => t.tag === tag) || { tag, name: tag, emoji: "🎁" };
}

// 엄마 아빠: 시작/끝 단추, 끝난 뒤 점수 확인, 이번 판에서 찍힌 기록
function tallyList(rows) {
  if (!rows.length) return el("p", { class: "muted" }, "아직 연 상자가 없어요.");
  return el("ul", { class: "list" }, rows.map((r) => el("li", {},
    el("span", { class: "what" }, nameOf(r.child) + " · 보물 " + r.count + "개"),
    el("span", { class: "plus" }, "+" + r.points + "점 (" + won(r.points) + ")"))));
}

function huntParent() {
  const h = state.hunt;
  if (!form.hunt.minutes) form.hunt.minutes = h.default_minutes;
  const status = el("p", { class: "label" });
  tickers.hunt = () => {
    if (!h.active) return;
    status.textContent = "🗺️ 보물찾기 중! 남은 시간 " + clock(huntLeft());
    if (huntLeft() === 0 && !huntExpired) { huntExpired = true; refresh(); }
  };
  const banner = h.everyone
    ? el("p", { class: "label allfound" }, "🎉 " + h.complete.join("·") + " 모두 모든 보물을 다 찾았어요!")
    : (h.complete.length ? el("p", { class: "label allfound" }, "🎉 " + h.complete.join("·") + "은(는) 모든 보물을 다 찾았어요!") : null);
  let control;
  if (h.active) {
    control = [status, el("p", { class: "label custom" }, "지금까지 연 상자 (보물 " + h.total + "개)"), tallyList(h.tally),
      el("div", { class: "row" },
        el("button", { type: "button", onclick: () => act("api/hunt/end", {}, "보물찾기를 끝냈어요. 점수를 확인해 주세요.") }, "끝내기"))];
  } else if (h.review) {
    const r = h.review;
    control = [el("p", { class: "label" }, "보물찾기가 끝났어요. 점수를 확인해 주세요!"),
      tallyList(r.children),
      r.unopened ? el("p", { class: "muted" }, "아직 안 연 상자 " + r.unopened + "개는 적용하면 사라져요.") : null,
      el("div", { class: "row" },
        el("button", {
          type: "button", class: "primary",
          onclick: () => act("api/hunt/settle", { apply: true }, "점수를 통장에 넣었어요!"),
        }, "이대로 적용하기"),
        el("button", {
          type: "button",
          onclick: () => { if (confirm("점수를 통장에 넣지 않고 닫을까요?")) act("api/hunt/settle", { apply: false }, "적용하지 않고 닫았어요."); },
        }, "적용 안 하기"))];
  } else {
    control = [el("p", { class: "muted" }, "시작을 누르면 아이들 폰에 알림이 가고, 그때부터 스티커를 찍으면 상자가 생겨요. 점수는 끝내기를 누른 뒤 확인하고 적용해요."),
      el("div", { class: "row" }, stepper(form.hunt, "minutes", h.shortest, h.longest, "분"),
        el("button", {
          type: "button", class: "primary",
          onclick: () => act("api/hunt/start", { minutes: form.hunt.minutes }, "보물찾기를 시작했어요!"),
        }, "보물찾기 시작!"))];
  }
  tickers.hunt();
  const rows = h.finds.map((f) => {
    const t = treasureOf(f.treasure);
    const who = f.child || f.owner;
    return el("li", {},
      el("span", { class: "what" }, t.emoji + " " + t.name + " · " + (who ? nameOf(who) : "누구인지 아직 몰라요")),
      f.opened_at ? el("span", { class: "plus" }, "+" + f.points + "점") : el("span", { class: "muted" }, "상자를 아직 안 열었어요"));
  });
  return [
    banner,
    ...control,
    el("p", { class: "label custom" }, "이번 판에서 찍은 스티커"),
    rows.length ? el("ul", { class: "list" }, rows) : el("p", { class: "muted" }, "아직 없어요."),
    h.devices > 0 && el("details", {},
      el("summary", {}, "누구 폰인지 기억 (" + h.devices + "개)"),
      el("p", { class: "muted" }, "처음 상자를 연 아이의 폰으로 기억해 둔 거예요. 잘못 기억했으면 지울 수 있어요."),
      el("button", { type: "button", onclick: () => act("api/hunt/forget", {}, "기억을 지웠어요.") }, "기억 지우기")),
  ];
}

// 아이: 남은 시간, 찾은 보물, 열어 볼 상자
function huntChild() {
  const h = state.hunt;
  const status = el("p", { class: "label" });
  tickers.hunt = () => {
    if (!h.active) return;
    status.textContent = "🗺️ 보물찾기 중! 남은 시간 " + clock(huntLeft());
    if (huntLeft() === 0 && !huntExpired) { huntExpired = true; refresh(); }
  };
  tickers.hunt();
  const chips = h.treasures.map((t) => {
    const done = h.opened.includes(t.tag);
    return el("span", { class: "chip" + (done ? " done" : "") }, (done ? "✅ " : "") + t.emoji + " " + t.name);
  });
  const boxes = h.boxes.map((b) => {
    const t = treasureOf(b.treasure);
    return el("button", { type: "button", class: "primary bigbox", onclick: () => openBox(b.id) },
      "🎁 " + t.emoji + " " + t.name + " 상자 열기");
  });
  return [
    h.all_found ? el("p", { class: "label allfound" }, "🎉 모든 보물을 찾았어요! 대단해요!") : null,
    h.active ? status : el("p", { class: "label" }, h.waiting ? "보물찾기가 끝났어요. 아빠가 점수를 확인하고 있어요!" : "보물찾기가 끝났어요. 찾은 상자를 열어 봐요!"),
    el("div", { class: "row" }, chips),
    h.pending_points ? el("p", { class: "muted" }, "모은 점수 " + h.pending_points + "점 · 아빠가 확인하면 통장에 들어가요") : null,
    boxes.length ? el("div", { class: "boxes" }, boxes)
      : (h.active && !h.all_found ? el("p", { class: "muted" }, "숨은 스티커에 폰을 대 보세요. 찾으면 상자가 와요!") : null),
  ];
}

async function openBox(findId) {
  try {
    const data = await api("api/hunt/open", { find: findId });
    state = data.state; render();
    showBox(data.result, treasureOf(data.result.treasure));
  } catch (err) {
    toast(err.message, true);
    refresh();
  }
}

// 상자가 흔들리다가 "펑!" 하고 열리며 점수가 나온다.
function showBox(result, treasure) {
  const chest = el("div", { class: "chest shake", ariaHidden: "true" }, "🎁");
  const text = el("p", { class: "boxtext" }, "두근두근…");
  const close = el("button", { type: "button", class: "primary", hidden: true, onclick: () => layer.remove() }, "좋아요!");
  const layer = el("div", { class: "boxlayer", role: "dialog", ariaModal: "true", ariaLabel: "보물 상자" },
    el("div", { class: "boxstage" }, chest, text, close));
  document.body.append(layer);
  setTimeout(() => {
    chest.className = "chest pop";
    chest.textContent = treasure.emoji;
    text.replaceChildren(el("span", { class: "boxpoints" }, "+" + result.points + "점!"),
      el("br"), treasure.name + "에서 나왔어요",
      el("br"), el("small", {}, "아빠가 확인하면 통장에 들어가요"),
      result.all_found ? el("br") : null,
      result.all_found ? el("span", { class: "allfound" }, "🎉 모든 보물을 다 찾았어요!") : null);
    close.hidden = false;
    close.focus();
  }, 1200);
}

// 이미 찾은 보물을 또 찍으면 안타까운 표정이 나온다.
function checkMisses(misses) {
  const newest = misses.length ? misses[misses.length - 1].id : 0;
  if (lastMiss === null) { lastMiss = newest; return; }
  if (newest <= lastMiss) return;
  const miss = misses[misses.length - 1];
  lastMiss = newest;
  if (document.querySelector(".boxlayer")) return;
  const treasure = treasureOf(miss.treasure);
  const face = el("div", { class: "chest sad", ariaHidden: "true" }, "😢");
  const close = el("button", { type: "button", class: "primary", onclick: () => layer.remove() }, "알겠어요");
  const layer = el("div", { class: "boxlayer", role: "dialog", ariaModal: "true", ariaLabel: "이미 찾은 보물" },
    el("div", { class: "boxstage" }, face,
      el("p", { class: "boxtext" }, treasure.emoji + " " + treasure.name + "은 이미 찾았어요…",
        el("br"), "다른 보물을 찾아 봐요!"),
      close));
  document.body.append(layer);
  close.focus();
  setTimeout(() => layer.remove(), 4000);
}

// 내 폰으로 찍은 게 확실한 상자는 버튼을 누르지 않아도 바로 열어 준다.
let opening = false;
function autoOpen(boxes) {
  const box = boxes.find((b) => b.mine);
  if (!box || opening || document.hidden || document.querySelector(".boxlayer")) return;
  opening = true;
  openBox(box.id).finally(() => { opening = false; });
}

async function openBox(findId) {
  try {
    const data = await api("api/hunt/open", { find: findId });
    state = data.state; render();
    showBox(data.result, treasureOf(data.result.treasure));
  } catch (err) {
    toast(err.message, true);
    refresh();
  }
}

// 상자가 흔들리다가 "펑!" 하고 열리며 점수가 나온다.
function showBox(result, treasure) {
  const chest = el("div", { class: "chest shake", ariaHidden: "true" }, "🎁");
  const text = el("p", { class: "boxtext" }, "두근두근…");
  const close = el("button", { type: "button", class: "primary", hidden: true, onclick: () => layer.remove() }, "좋아요!");
  const layer = el("div", { class: "boxlayer", role: "dialog", ariaModal: "true", ariaLabel: "보물 상자" },
    el("div", { class: "boxstage" }, chest, text, close));
  document.body.append(layer);
  setTimeout(() => {
    chest.className = "chest pop";
    chest.textContent = treasure.emoji;
    text.replaceChildren(el("span", { class: "boxpoints" }, "+" + result.points + "점!"),
      el("br"), treasure.name + "에서 나왔어요");
    close.hidden = false;
    close.focus();
  }, 1200);
}

// ---------------------------------------------------------------- 엄마 아빠 화면
function renderParent() {
  const kids = state.children;
  if (!kids.some((k) => k.id === form.give.child)) form.give.child = kids.length === 1 ? kids[0].id : null;

  const waiting = (state.pending || []).length;
  const askedCount = (state.tickets || []).filter((t) => t.state === "asked").length;
  const todo = waiting + askedCount;
  const mo0 = state.morning || {}, hu0 = state.hunt || {};
  curGroup = null;
  section("balances", "아이들 점수", kids, () =>
    [el("div", { class: "balances" }, kids.map((k) => {
      const open = () => { viewAs = k.id; historyPage = 0; refresh(); window.scrollTo(0, 0); };
      // 카드를 누르면 그 아이의 화면을 본다.
      return el("div", {
        class: "balance tap", role: "button", tabIndex: 0, ariaLabel: k.name + " 화면 보기",
        onclick: open, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } },
      },
        el("div", { class: "name" }, cat(k.character, 44), k.name),
        el("div", { class: "points" }, k.balance + "점"),
        el("div", { class: "muted" }, won(k.balance) + (k.reserved ? " · 돈으로 바꾸는 중 " + k.reserved + "점" : "")));
    })),
    el("p", { class: "muted hint" }, "카드를 누르면 아이 화면을 볼 수 있어요.")]);

  // 묶음은 정해진 순서로 한 번 만든다. 각 칸은 아래에서 자기 묶음을 골라 들어간다.
  group("todo", "📬 확인할 것", true);
  group("give", "⭐ 점수 주기", true);
  group("events", "🎯 미션·이벤트", false);
  group("history", "📒 점수 일기", false);
  group("manage", "⚙️ 관리", false);
  groupBadge("todo", todo ? todo + "개" : "", true);
  groupBadge("events", [mo0.open ? "아침 미션 열림" : "", hu0.active ? "보물찾기 중" : ""].filter(Boolean).join(" · "), false);

  curGroup = "give";
  section("give", "점수 주기",
    { kids: kids.map((k) => [k.id, k.name]), reasons: state.reasons, minus: state.allow_minus }, () => {
      const g = form.give;
      const kidButtons = kids.map((k) => el("button", {
        type: "button", class: "kid" + (g.child === k.id ? " selected" : ""),
        onclick: (e) => {
          g.child = k.id;
          kidButtons.forEach((b) => b.classList.remove("selected"));
          e.currentTarget.classList.add("selected");
        },
      }, cat(k.character, 40), k.name));
      // ① 칭찬 단추 고르기: 여러 개를 고를 수 있고, 고른 단추마다 한 줄씩 준다.
      g.picked = g.picked.filter((id) => state.reasons.some((r) => r.id === id));
      const total = () => state.reasons.filter((r) => g.picked.includes(r.id)).reduce((sum, r) => sum + r.points, 0);
      const givePicked = el("button", {
        type: "button", class: "primary", onclick: async () => {
          if (!g.child) return toast("누구에게 줄지 골라 주세요.", true);
          if (!g.picked.length) return toast("칭찬 단추를 먼저 골라요.", true);
          const label = nameOf(g.child) + "에게 " + total() + "점!";
          if (await act("api/give", { child: g.child, reason_ids: g.picked }, label)) {
            g.picked = [];
            pickButtons.forEach((b) => { b.classList.remove("picked"); b.ariaPressed = "false"; });
            relabel();
          }
        },
      });
      const relabel = () => {
        givePicked.textContent = g.picked.length ? "고른 " + g.picked.length + "개 주기 (+" + total() + "점)" : "골라서 주기";
      };
      const pickButtons = state.reasons.map((r) => {
        const b = el("button", {
          type: "button", class: "small reason" + (g.picked.includes(r.id) ? " picked" : ""),
          ariaPressed: g.picked.includes(r.id) ? "true" : "false",
          onclick: () => {
            const on = !g.picked.includes(r.id);
            g.picked = on ? g.picked.concat(r.id) : g.picked.filter((id) => id !== r.id);
            b.classList.toggle("picked", on);
            b.ariaPressed = on ? "true" : "false";
            relabel();
          },
        }, (r.emoji ? r.emoji + " " : "") + r.label + " +" + r.points);
        return b;
      });
      relabel();

      // ② 단추에 없는 일은 직접 써서 주기
      const reasonInput = el("input", {
        type: "text", maxLength: 60, placeholder: "무엇을 잘했나요?", value: g.reason,
        oninput: () => { g.reason = reasonInput.value; },
      });
      const points = stepper(g, "points", state.allow_minus ? -100 : 1, 100);
      return [
        el("p", { class: "label" }, "누구에게 줄까요?"),
        el("div", { class: "row kids" }, kidButtons),
        el("p", { class: "label" }, "잘한 일을 모두 골라요"),
        state.reasons.length ? el("div", { class: "row" }, pickButtons) : el("p", { class: "muted" }, "아직 칭찬 단추가 없어요."),
        el("div", { class: "row" }, givePicked),
        el("p", { class: "label custom" }, "단추에 없는 일은 직접 써요"),
        el("div", { class: "row" }, el("div", { class: "grow" }, reasonInput)),
        el("div", { class: "row" }, points,
          el("button", {
            type: "button", class: "primary", onclick: async () => {
              if (!g.child) return toast("누구에게 줄지 골라 주세요.", true);
              const label = nameOf(g.child) + "에게 " + g.points + "점!";
              if (await act("api/give", { child: g.child, points: g.points, reason: g.reason }, label)) {
                reasonInput.value = g.reason = "";
                points.setValue(1);
              }
            },
          }, "직접 써서 주기")),
      ];
    });

  curGroup = "events";
  const pm = state.morning || {};
  section("morning", "☀️ 아침 미션", { o: pm.open, d: pm.done, s: pm.started, f: Math.ceil((pm.forced_left || 0) / 60) }, () => morningParent(pm));

  const hp = state.hunt;
  section("hunt", "보물찾기", { a: hp.active, f: hp.finds, d: hp.devices, r: hp.review, t: hp.tally, c: hp.complete }, huntParent);


  // 시간 제한 이벤트: 부모가 틀을 만들어 두고, 아이를 골라 시작시킨다. 시간 안에 "다 했어요"를 누르면 확인 목록으로 온다.
  const evs = state.events || [], runs = state.event_runs || [];
  runs.forEach((r) => { if (!eventEnd[r.id]) eventEnd[r.id] = Date.now() + r.left * 1000; });
  if (form.editEvent && !evs.some((e) => e.id === form.editEvent.id)) form.editEvent = null;
  section("events", "⏱️ 시간 제한 이벤트",
    { evs, runs: runs.map((r) => r.id), kids: kids.map((k) => k.id), editing: form.editEvent && form.editEvent.id }, () => {
      const n = form.newEvent;
      const last = evs.length - 1;
      const running = runs.map((r) => {
        const left = el("span", { class: "plus" });
        const tick = () => { left.textContent = clock(Math.max(0, Math.ceil((eventEnd[r.id] - Date.now()) / 1000))); };
        tick(); tickers["event" + r.id] = tick;
        return el("li", {},
          el("span", { class: "what" }, nameOf(r.child) + " · " + (r.emoji ? r.emoji + " " : "") + r.name),
          left,
          el("button", { type: "button", class: "small", onclick: () => act("api/events/cancel", { id: r.id }, "이벤트를 그만두게 했어요.") }, "그만두기"));
      });
      Object.keys(tickers).filter((k) => k.startsWith("event") && !runs.some((r) => k === "event" + r.id)).forEach((k) => delete tickers[k]);

      const startRow = (e) => el("li", {},
        el("span", { class: "what" }, (e.emoji ? e.emoji + " " : "") + e.name + " · " + e.minutes + "분 · +" + e.points + "점"),
        ...kids.map((k) => el("button", {
          type: "button", class: "small primary",
          onclick: () => act("api/events/start", { id: e.id, children: [k.id] }, k.name + "에게 시작했어요! ⏱️"),
        }, k.name + " 시작")),
        kids.length > 1 ? el("button", {
          type: "button", class: "small primary",
          onclick: () => act("api/events/start", { id: e.id, children: kids.map((k) => k.id) }, "모두에게 시작했어요! ⏱️"),
        }, "모두 시작") : null);

      const rowOf = (e, i) => {
        const ed = form.editEvent;
        if (ed && ed.id === e.id) {
          const eName = el("input", { type: "text", maxLength: 60, placeholder: "이벤트 이름", value: ed.name, oninput: () => { ed.name = eName.value; } });
          const eEmoji = el("input", { type: "text", maxLength: 8, placeholder: "그림(선택)", value: ed.emoji, style: "width:110px", oninput: () => { ed.emoji = eEmoji.value; } });
          return el("li", { class: "editing" },
            el("div", { class: "row" }, el("div", { class: "grow" }, eName), eEmoji),
            el("div", { class: "row" }, stepper(ed, "points", 1, 100), stepper(ed, "minutes", 1, 120, "분")),
            el("div", { class: "row" },
              el("button", {
                type: "button", class: "primary", onclick: async () => {
                  if (await act("api/events/update", { id: ed.id, name: ed.name, points: ed.points, minutes: ed.minutes, emoji: ed.emoji }, "이벤트를 고쳤어요.")) {
                    form.editEvent = null; render();
                  }
                },
              }, "저장"),
              el("button", { type: "button", onclick: () => { form.editEvent = null; render(); } }, "그만두기")));
        }
        const move = (direction) => act("api/events/move", { id: e.id, direction });
        return el("li", {},
          el("span", { class: "moves" },
            el("button", { type: "button", class: "small move", disabled: i === 0, ariaLabel: "위로 올리기", onclick: () => move("up") }, "▲"),
            el("button", { type: "button", class: "small move", disabled: i === last, ariaLabel: "아래로 내리기", onclick: () => move("down") }, "▼")),
          el("span", { class: "what" }, (e.emoji ? e.emoji + " " : "") + e.name),
          el("span", { class: "plus" }, e.minutes + "분 · +" + e.points),
          el("button", {
            type: "button", class: "small",
            onclick: () => { form.editEvent = { id: e.id, name: e.name, points: e.points, minutes: e.minutes, emoji: e.emoji || "" }; render(); },
          }, "고치기"),
          el("button", { type: "button", class: "small", onclick: () => act("api/events/delete", { id: e.id }) }, "지우기"));
      };

      const name = el("input", { type: "text", maxLength: 60, placeholder: "새 이벤트 이름 (예: 양치하기)", value: n.name, oninput: () => { n.name = name.value; } });
      const emoji = el("input", { type: "text", maxLength: 8, placeholder: "그림(선택)", value: n.emoji, style: "width:110px", oninput: () => { n.emoji = emoji.value; } });
      return [
        running.length ? el("div", {}, el("h3", {}, "지금 하고 있어요"), el("ul", { class: "list" }, running)) : null,
        evs.length ? el("div", {}, el("h3", {}, "시작하기"), el("ul", { class: "list" }, evs.map(startRow)))
                   : el("p", { class: "muted" }, "아직 이벤트가 없어요. 아래에서 만들어 봐요."),
        el("details", { open: eventsOpen, ontoggle: (ev) => { eventsOpen = ev.currentTarget.open; } },
          el("summary", {}, "이벤트 고치기 (" + evs.length + "개)"),
          el("p", { class: "muted" }, "시간 안에 아이가 \"다 했어요\"를 누르면 확인할 것에 와요. 좋아요를 눌러야 점수가 들어가요."),
          evs.length ? el("ul", { class: "list" }, evs.map(rowOf)) : null,
          el("div", { class: "row", style: "margin-top:12px" }, el("div", { class: "grow" }, name), emoji),
          el("div", { class: "row" }, stepper(n, "points", 1, 100), stepper(n, "minutes", 1, 120, "분"),
            el("button", {
              type: "button", onclick: async () => {
                if (await act("api/events/add", { name: n.name, points: n.points, minutes: n.minutes, emoji: n.emoji }, "이벤트를 만들었어요.")) {
                  n.name = ""; n.emoji = ""; n.points = 1; n.minutes = 5;
                }
              },
            }, "이벤트 더하기"))),
      ];
    });

  curGroup = "todo";
  const asked = (state.tickets || []).filter((t) => t.state === "asked");
  const owned = (state.tickets || []).filter((t) => t.state === "owned");
  section("tickets", "이용권 확인", { a: asked, o: owned }, () => [
    asked.length ? el("ul", { class: "list" }, asked.map((t) => el("li", {},
      el("span", { class: "what" }, nameOf(t.child) + " · 🎟️ " + t.emoji + " " + t.name + " 쓰고 싶대요"),
      el("span", { class: "when" }, when(t.asked_at)),
      el("button", { type: "button", class: "small primary", onclick: () => act("api/ticket/decide", { id: t.id, ok: true }, "해도 좋다고 했어요.") }, "해도 좋아요"),
      el("button", { type: "button", class: "small", onclick: () => act("api/ticket/decide", { id: t.id, ok: false }, "다음에 하기로 했어요. 이용권은 그대로예요.") }, "다음에"))))
      : el("p", { class: "muted" }, "확인할 이용권이 없어요."),
    owned.length ? el("p", { class: "muted" }, "아이들이 가진 이용권: " +
      Object.entries(owned.reduce((m, t) => { const k = nameOf(t.child) + " " + t.name; m[k] = (m[k] || 0) + 1; return m; }, {}))
        .map(([k, n]) => k + " " + n + "장").join(", ")) : null,
  ]);

  section("pending", "아이들이 기다려요", state.pending, () => {
    if (!state.pending.length) return el("p", { class: "muted" }, "기다리는 게 없어요.");
    return el("ul", { class: "list" }, state.pending.map((p) => {
      const isExchange = p.kind === "exchange";
      return el("li", {},
        el("span", { class: "what" }, nameOf(p.child) + " · " +
          (isExchange ? "돈으로 바꾸기 " + p.points + "점 → " + won(p.points) : p.reason + " · " + p.points + "점")),
        el("span", { class: "when" }, when(p.created_at)),
        el("button", {
          type: "button", class: "small primary",
          onclick: () => act("api/decide", { id: p.id, approve: true }, isExchange ? "돈을 줬다고 적었어요." : "좋아요를 보냈어요."),
        }, isExchange ? "돈 줬어요" : "좋아요"),
        el("button", {
          type: "button", class: "small",
          onclick: () => act("api/decide", { id: p.id, approve: false }, "다음에 하기로 했어요."),
        }, "다음에"));
    }));
  });

  curGroup = "history";
  section("history", "점수 일기", { rows: state.history, page: historyPage }, () => historyList(true, true));

  curGroup = "manage";
  // 고치던 항목이 그사이 지워졌으면 고치기를 그만둔다.
  if (form.editReason && !state.reasons.some((r) => r.id === form.editReason.id)) form.editReason = null;

  section("reasons", "칭찬 단추",
    { reasons: state.reasons, editing: form.editReason && form.editReason.id }, () => {
      const n = form.newReason;
      const label = el("input", { type: "text", maxLength: 60, placeholder: "새 단추 이름", value: n.label, oninput: () => { n.label = label.value; } });
      const emoji = el("input", { type: "text", maxLength: 8, placeholder: "그림(선택)", value: n.emoji, style: "width:110px", oninput: () => { n.emoji = emoji.value; } });
      const points = stepper(n, "points", 1, 100);
      const last = state.reasons.length - 1;

      // 한 줄: 보통 때는 [▲][▼] 이름 +점수 [고치기][지우기], 고치는 중에는 입력 칸으로 바뀐다.
      const rowOf = (r, i) => {
        const e = form.editReason;
        if (e && e.id === r.id) {
          const eLabel = el("input", { type: "text", maxLength: 60, placeholder: "단추 이름", value: e.label, oninput: () => { e.label = eLabel.value; } });
          const eEmoji = el("input", { type: "text", maxLength: 8, placeholder: "그림(선택)", value: e.emoji, style: "width:110px", oninput: () => { e.emoji = eEmoji.value; } });
          return el("li", { class: "editing" },
            el("div", { class: "row" }, el("div", { class: "grow" }, eLabel), eEmoji),
            el("div", { class: "row" }, stepper(e, "points", 1, 100),
              el("button", {
                type: "button", class: "primary", onclick: async () => {
                  if (await act("api/reasons/update", { id: e.id, label: e.label, points: e.points, emoji: e.emoji }, "단추를 고쳤어요.")) {
                    form.editReason = null; render();
                  }
                },
              }, "저장"),
              el("button", { type: "button", onclick: () => { form.editReason = null; render(); } }, "그만두기")));
        }
        const move = (direction) => act("api/reasons/move", { id: r.id, direction });
        return el("li", {},
          el("span", { class: "moves" },
            el("button", { type: "button", class: "small move", disabled: i === 0, ariaLabel: "위로 올리기", onclick: () => move("up") }, "▲"),
            el("button", { type: "button", class: "small move", disabled: i === last, ariaLabel: "아래로 내리기", onclick: () => move("down") }, "▼")),
          el("span", { class: "what" }, (r.emoji ? r.emoji + " " : "") + r.label),
          el("span", { class: "plus" }, "+" + r.points + "점"),
          el("button", {
            type: "button", class: "small",
            onclick: () => { form.editReason = { id: r.id, label: r.label, points: r.points, emoji: r.emoji || "" }; render(); },
          }, "고치기"),
          el("button", { type: "button", class: "small", onclick: () => act("api/reasons/delete", { id: r.id }) }, "지우기"));
      };

      return el("details", { open: reasonsOpen, ontoggle: (ev) => { reasonsOpen = ev.currentTarget.open; } },
        el("summary", {}, "단추 고치기 (" + state.reasons.length + "개)"),
        el("ul", { class: "list" }, state.reasons.map(rowOf)),
        el("div", { class: "row", style: "margin-top:12px" }, el("div", { class: "grow" }, label), emoji),
        el("div", { class: "row" }, points,
          el("button", {
            type: "button", onclick: async () => {
              if (await act("api/reasons/add", { label: n.label, points: n.points, emoji: n.emoji }, "단추를 더했어요.")) {
                n.label = ""; n.emoji = ""; n.points = 1;
              }
            },
          }, "단추 더하기")));
    });

  // 이용권(칭찬 가게 물건)도 칭찬 단추처럼 이름·그림·점수를 고치고 더하고 지울 수 있다.
  if (form.editItem && !(state.shop || []).some((it) => it.key === form.editItem.key)) form.editItem = null;

  section("shopedit", "이용권 가게",
    { items: state.shop, editing: form.editItem && form.editItem.key }, () => {
      const shop = state.shop || [];
      const n = form.newItem;
      const name = el("input", { type: "text", maxLength: 60, placeholder: "새 이용권 이름", value: n.name, oninput: () => { n.name = name.value; } });
      const emoji = el("input", { type: "text", maxLength: 8, placeholder: "그림(선택)", value: n.emoji, style: "width:110px", oninput: () => { n.emoji = emoji.value; } });
      const price = stepper(n, "price", 1, 100);
      const last = shop.length - 1;

      const rowOf = (it, i) => {
        const e = form.editItem;
        if (e && e.key === it.key) {
          const eName = el("input", { type: "text", maxLength: 60, placeholder: "이용권 이름", value: e.name, oninput: () => { e.name = eName.value; } });
          const eEmoji = el("input", { type: "text", maxLength: 8, placeholder: "그림(선택)", value: e.emoji, style: "width:110px", oninput: () => { e.emoji = eEmoji.value; } });
          return el("li", { class: "editing" },
            el("div", { class: "row" }, el("div", { class: "grow" }, eName), eEmoji),
            el("div", { class: "row" }, stepper(e, "price", 1, 100),
              el("button", {
                type: "button", class: "primary", onclick: async () => {
                  if (await act("api/shop/update", { key: e.key, name: e.name, price: e.price, emoji: e.emoji }, "이용권을 고쳤어요.")) {
                    form.editItem = null; render();
                  }
                },
              }, "저장"),
              el("button", { type: "button", onclick: () => { form.editItem = null; render(); } }, "그만두기")));
        }
        const move = (direction) => act("api/shop/move", { key: it.key, direction });
        return el("li", {},
          el("span", { class: "moves" },
            el("button", { type: "button", class: "small move", disabled: i === 0, ariaLabel: "위로 올리기", onclick: () => move("up") }, "▲"),
            el("button", { type: "button", class: "small move", disabled: i === last, ariaLabel: "아래로 내리기", onclick: () => move("down") }, "▼")),
          el("span", { class: "what" }, (it.emoji ? it.emoji + " " : "") + it.name),
          el("span", { class: "plus" }, it.price + "점"),
          el("button", {
            type: "button", class: "small",
            onclick: () => { form.editItem = { key: it.key, name: it.name, price: it.price, emoji: it.emoji || "" }; render(); },
          }, "고치기"),
          el("button", { type: "button", class: "small", onclick: () => act("api/shop/delete", { key: it.key }) }, "지우기"));
      };

      return el("details", { open: shopOpen, ontoggle: (ev) => { shopOpen = ev.currentTarget.open; } },
        el("summary", {}, "이용권 고치기 (" + shop.length + "개)"),
        el("p", { class: "muted" }, "고치거나 지워도 아이가 이미 산 이용권과 점수 일기는 그대로예요."),
        shop.length ? el("ul", { class: "list" }, shop.map(rowOf)) : el("p", { class: "muted" }, "가게에 이용권이 없어요."),
        el("div", { class: "row", style: "margin-top:12px" }, el("div", { class: "grow" }, name), emoji),
        el("div", { class: "row" }, price,
          el("button", {
            type: "button", onclick: async () => {
              if (await act("api/shop/add", { name: n.name, price: n.price, emoji: n.emoji }, "이용권을 더했어요.")) {
                n.name = ""; n.emoji = ""; n.price = 5;
              }
            },
          }, "이용권 더하기")));
    });

  if (state.practice) {
    section("practice", "연습 모드", 1, () => [
      el("p", { class: "muted" }, "지금 누르는 것은 연습 기록으로만 남아요. 진짜 점수는 그대로예요."),
      el("button", {
        type: "button", onclick: (e) => {
          const btn = e.currentTarget;
          if (btn.dataset.sure) { delete btn.dataset.sure; btn.textContent = "연습 기록 모두 지우기"; act("api/practice/clear", {}, "연습 기록을 지웠어요."); }
          else { btn.dataset.sure = "1"; btn.textContent = "한 번 더 누르면 지워져요"; }
        },
      }, "연습 기록 모두 지우기"),
    ]);
  }
}

// ---------------------------------------------------------------- 아이 화면
function renderChild() {
  curGroup = null;
  const me = state.children[0];
  const available = Math.max(0, me.balance - me.reserved);

  section("balances", "내 점수", me, () =>
    el("div", { class: "balance big" },
      cat(me.character, 96),
      el("div", { class: "name" }, me.name),
      el("div", { class: "points" }, me.balance + "점"),
      el("div", { class: "muted" }, "돈으로 바꾸면 " + won(me.balance) +
        (me.reserved ? " · 돈으로 바꾸는 중 " + me.reserved + "점" : ""))));

  // 아침 미션: 토요일만 빼고 아침 6시~7시 30분에만 보인다. 퀴즈를 풀고 50걸음을 걸으면 2점!
  const mo = state.morning || {};
  section("morning", "☀️ 아침 미션", { o: mo.open, s: mo.started, d: mo.done, m: mo.mission && mo.mission.move.title, st: mo.steps, so: mo.steps_ok, ts: mo.tag_scanned, to: mo.tag_ok,
                                      a: morningForm.answers, w: morningForm.wrong }, () => morningChild(mo));
  if (sections.morning) sections.morning.node.hidden = !mo.open;


  // 시간 제한 이벤트: 엄마 아빠가 시작시키면 남은 시간이 보이고, 시간 안에 "다 했어요"를 누르면 엄마 아빠가 확인해 줘요.
  const evt = state.event || {};
  const run = evt.run, recent = evt.recent;
  if (run && !eventEnd[run.id]) eventEnd[run.id] = Date.now() + run.left * 1000;
  section("event", "⏱️ 이벤트", { r: run && run.id, c: recent && [recent.id, recent.state] }, () => {
    if (run) {
      const left = el("p", { class: "label" });
      const done = el("button", { type: "button", class: "primary" }, "다 했어요!");
      const tick = () => {
        const sec = Math.max(0, Math.ceil((eventEnd[run.id] - Date.now()) / 1000));
        left.textContent = sec > 0 ? "⏳ 남은 시간 " + clock(sec) : "⏰ 시간이 끝났어요";
        done.disabled = sec <= 0;
      };
      tick(); tickers.event = tick;
      done.onclick = () => act("api/event/finish", { id: run.id }, "엄마 아빠에게 확인을 부탁했어요! 🙏");
      return [
        el("p", { class: "label" }, (run.emoji ? run.emoji + " " : "") + run.name + " (" + run.minutes + "분 안에 하면 " + run.points + "점!)"),
        left,
        el("div", { class: "row" }, done),
      ];
    }
    delete tickers.event;
    if (recent) {
      return recent.state === "done"
        ? el("p", { class: "label allfound" }, "👍 " + (recent.emoji ? recent.emoji + " " : "") + recent.name + " 다 했어요! 엄마 아빠가 확인하면 +" + recent.points + "점!")
        : el("p", { class: "muted" }, "⏰ " + (recent.emoji ? recent.emoji + " " : "") + recent.name + " 시간이 지났어요. 다음에 또 해 봐요!");
    }
    return null;
  });
  if (sections.event) sections.event.node.hidden = !(run || recent);

  const hc = state.hunt;
  section("hunt", "보물찾기", { a: hc.active, b: hc.boxes, o: hc.opened, p: hc.pending_points, w: hc.waiting, f: hc.all_found }, huntChild);
  // 아이 화면의 보물찾기 카드는 엄마 아빠가 시작했을 때(또는 아직 못 연 상자가 있을 때)만 보인다.
  if (sections.hunt) sections.hunt.node.hidden = !(hc.active || hc.boxes.length);
  autoOpen(hc.boxes);
  checkMisses(hc.misses || []);

  // 칭찬 가게: 점수로 이용권을 사고, 쓰고 싶을 때 "사용하기"를 누르면 아빠가 확인해 줘요.
  const tickets = state.tickets || [];
  section("shop", "⭐ 칭찬 가게", { items: state.shop, avail: available, t: tickets, u: state.used_tickets }, () => {
    const items = (state.shop || []).map((it) => el("li", {},
      el("span", { class: "what" }, it.emoji + " " + it.name + " · " + it.price + "점"),
      el("button", {
        type: "button", class: "small primary", disabled: available < it.price,
        onclick: () => act("api/shop/buy", { item: it.key }, it.name + "을 샀어요! 🎟️"),
      }, available < it.price ? "점수가 모자라요" : "사기")));
    const mine = tickets.map((t) => el("li", {},
      el("span", { class: "what" }, "🎟️ " + t.emoji + " " + t.name + (t.state === "asked" ? " · 아빠 확인을 기다려요" : "")),
      t.state === "asked"
        ? el("button", { type: "button", class: "small", onclick: () => act("api/ticket/undo", { id: t.id }, "사용하기를 취소했어요.") }, "취소")
        : el("button", { type: "button", class: "small primary", onclick: () => act("api/ticket/use", { id: t.id }, "아빠에게 알렸어요! 기다려 봐요.") }, "사용하기")));
    const used = (state.used_tickets || []).map((u) => el("li", {},
      el("span", { class: "what muted" }, "✅ " + u.emoji + " " + u.name + " 썼어요"),
      el("span", { class: "when" }, when(u.used_at))));
    return [
      el("p", { class: "muted" }, "쓸 수 있는 점수 " + available + "점 (이용권은 점수로 사요)"),
      el("ul", { class: "list" }, items),
      el("h3", {}, "내 이용권"),
      mine.length ? el("ul", { class: "list" }, mine) : el("p", { class: "muted" }, "아직 이용권이 없어요."),
      used.length ? el("ul", { class: "list" }, used) : null,
    ];
  });

  section("ask", "점수 주세요!", { reasons: state.reasons }, () => {
    const a = form.ask;
    a.picked = a.picked.filter((id) => state.reasons.some((r) => r.id === id));

    // ① 칭찬 단추 고르기: 여러 개를 고를 수 있고, 고른 단추마다 한 건씩 보낸다. (1분에 한 번)
    const pickButtons = state.reasons.map((r) => {
      const b = el("button", {
        type: "button", class: "small reason" + (a.picked.includes(r.id) ? " picked" : ""),
        ariaPressed: a.picked.includes(r.id) ? "true" : "false",
        onclick: () => {
          const on = !a.picked.includes(r.id);
          a.picked = on ? a.picked.concat(r.id) : a.picked.filter((id) => id !== r.id);
          b.classList.toggle("picked", on);
          b.ariaPressed = on ? "true" : "false";
          tickers.ask();
        },
      }, (r.emoji ? r.emoji + " " : "") + r.label + " +" + r.points);
      return b;
    });
    const sendPicked = el("button", {
      type: "button", class: "primary", onclick: async () => {
        const left = secondsLeft("preset");
        if (left) return toast(waitText(left) + " 뒤에 또 보낼 수 있어요.", true);
        if (!a.picked.length) return toast("칭찬 단추를 먼저 골라요.", true);
        const count = a.picked.length;
        if (await act("api/request", { kind: "points", reason_ids: a.picked }, count + "개를 엄마 아빠에게 보냈어요!")) {
          a.picked = [];
          pickButtons.forEach((b) => { b.classList.remove("picked"); b.ariaPressed = "false"; });
          tickers.ask();
        }
      },
    });
    const pickedWait = el("p", { class: "wait" });

    // ② 단추에 없는 일은 직접 써서 보내기 (30분에 한 번)
    const reasonInput = el("input", {
      type: "text", maxLength: 60, placeholder: "어떤 일을 했나요?", value: a.reason,
      oninput: () => { a.reason = reasonInput.value; },
    });
    const points = stepper(a, "points", 1, 100);
    const sendCustom = el("button", {
      type: "button", class: "primary", onclick: async () => {
        const left = secondsLeft("custom");
        if (left) return toast(waitText(left) + " 뒤에 또 보낼 수 있어요.", true);
        if (await act("api/request", { kind: "points", points: a.points, reason: a.reason }, "엄마 아빠에게 보냈어요!")) {
          reasonInput.value = a.reason = "";
          points.setValue(1);
          tickers.ask();
        }
      },
    }, "직접 써서 보내기");
    const customWait = el("p", { class: "wait" });

    // 남은 시간은 1초마다 다시 적는다.
    tickers.ask = () => {
      const p = secondsLeft("preset"), c = secondsLeft("custom"), n = a.picked.length;
      sendPicked.textContent = n ? "고른 " + n + "개 보내기" : "골라서 보내기";
      sendPicked.classList.toggle("waiting", p > 0);
      pickedWait.hidden = p === 0;
      pickedWait.textContent = "⏰ " + waitText(p) + " 뒤에 또 보낼 수 있어요.";
      sendCustom.classList.toggle("waiting", c > 0);
      customWait.hidden = c === 0;
      customWait.textContent = "⏰ " + waitText(c) + " 뒤에 또 보낼 수 있어요.";
    };
    tickers.ask();

    return [
      el("p", { class: "label" }, "한 일을 모두 골라요"),
      state.reasons.length ? el("div", { class: "row" }, pickButtons) : el("p", { class: "muted" }, "아직 칭찬 단추가 없어요."),
      el("div", { class: "row" }, sendPicked),
      pickedWait,
      el("p", { class: "muted rule" }, "한 번 보내면 1분 뒤에 또 보낼 수 있어요."),
      el("p", { class: "label custom" }, "단추에 없는 일은 직접 써요"),
      el("div", { class: "row" }, el("div", { class: "grow" }, reasonInput)),
      el("div", { class: "row" }, points, sendCustom),
      customWait,
      el("p", { class: "muted rule" }, "직접 쓰는 건 30분에 한 번만 보낼 수 있어요."),
    ];
  });

  section("exchange", "돈으로 바꾸기", { available, value: state.point_value }, () => {
    const x = form.exchange;
    if (available < 1) return el("p", { class: "muted" }, "바꿀 수 있는 점수가 아직 없어요.");
    if (x.points > available) x.points = available;
    const points = stepper(x, "points", 1, available);
    return [
      el("p", { class: "muted" }, "바꿀 수 있는 점수 " + available + "점 (1점 = " + state.point_value + "원)"),
      el("div", { class: "row" }, points,
        el("button", {
          type: "button", class: "primary",
          onclick: () => act("api/request", { kind: "exchange", points: x.points }, x.points + "점을 돈으로 바꿔 달라고 했어요!"),
        }, "돈으로 바꿔 주세요")),
    ];
  });

  section("pending", "엄마 아빠 답 기다리는 중", state.pending, () => {
    if (!state.pending.length) return el("p", { class: "muted" }, "기다리는 게 없어요.");
    return el("ul", { class: "list" }, state.pending.map((p) => el("li", {},
      el("span", { class: "what" }, p.kind === "exchange"
        ? "돈으로 바꾸기 " + p.points + "점 → " + won(p.points) : p.reason + " · " + p.points + "점"),
      el("span", { class: "when" }, when(p.created_at)),
      el("button", { type: "button", class: "small", onclick: () => act("api/cancel", { id: p.id }, "보낸 걸 지웠어요.") }, "안 보낼래요"))));
  });

  section("decisions", "받은 답", state.decisions || [], () => {
    const list = state.decisions || [];
    if (!list.length) return el("p", { class: "muted" }, "아직 받은 답이 없어요.");
    return el("ul", { class: "list" }, list.map((d) => el("li", {},
      el("span", { class: d.status === "approved" ? "plus" : "minus" }, d.status === "approved" ? "좋아요!" : "다음에"),
      el("span", { class: "what" }, (d.kind === "exchange" ? "돈으로 바꾸기 " + d.points + "점" : d.reason + " · " + d.points + "점") +
        (d.note ? " — " + d.note : "")),
      el("span", { class: "when" }, when(d.decided_at)))));
  });

  section("history", "점수 일기", { rows: state.history, page: historyPage }, () => historyList(false));
}

// ---------------------------------------------------------------- 공통
function render() {
  const key = state.me.id + "/" + state.me.role + (state.view_only ? "/view" : "");
  if (key !== viewKey) { viewKey = key; sections = {}; groups = {}; app.replaceChildren(); }

  document.getElementById("version").textContent = "칭찬통장 " + (state.version || "");
  if (state.cooldown) {
    coolUntil = { preset: Date.now() + state.cooldown.preset * 1000, custom: Date.now() + state.cooldown.custom * 1000 };
  }
  huntUntil = state.hunt && state.hunt.active ? Date.now() + state.hunt.left * 1000 : 0;
  const mo = state.morning;
  morningUntil = mo && mo.started && !mo.done ? Date.now() + mo.wait * 1000 : 0;
  if (state.hunt && state.hunt.active) huntExpired = false;
  document.body.dataset.bg = state.me.background || "";   // 사람마다 정한 바탕색
  banner.hidden = !state.practice;
  banner.textContent = "연습 모드 — 진짜 점수가 아니에요";

  const whoSig = JSON.stringify([state.me, state.members]);
  if (who.dataset.sig !== whoSig) {
    who.dataset.sig = whoSig;
    who.replaceChildren(state.me.name);
    if (state.dev && state.members) {
      // PC 에서 개발할 때만 보이는 "가족 바꾸기"
      const select = el("select", {
        ariaLabel: "가족 바꾸기",
        onchange: async () => { viewAs = null; await api("api/dev/login", { id: select.value }); await refresh(); },
      }, state.members.map((m) => el("option", { value: m.id, selected: m.id === state.me.id }, m.name)));
      who.replaceChildren(select);
    }
  }

  if (state.view_only) {
    section("viewing", state.me.name + " 화면 보는 중", state.me.id, () => [
      el("p", { class: "muted" }, state.me.name + "의 폰에 보이는 화면이에요. 여기서는 보기만 할 수 있어요."),
      el("button", {
        type: "button", class: "primary keep",
        onclick: () => { viewAs = null; historyPage = 0; refresh(); window.scrollTo(0, 0); },
      }, "◀ 내 화면으로 돌아가기"),
    ]);
  }
  if (state.me.role === "parent") renderParent(); else renderChild();
  if (state.view_only) {
    // 보기만: 돌아가기와 내역 넘기기 말고는 누를 수 없게 한다.
    app.querySelectorAll("button:not(.keep), input").forEach((n) => { if (!n.closest(".pager")) n.disabled = true; });
  }
}

function showUnregistered(info) {
  viewKey = ""; sections = {}; groups = {}; who.replaceChildren(); who.dataset.sig = ""; banner.hidden = true;
  if (info.dev) {
    app.replaceChildren(el("section", {},
      el("h2", {}, "누구로 들어갈까요? (PC 개발 모드)"),
      el("div", { class: "row" }, (info.members || []).map((m) => el("button", {
        type: "button", onclick: async () => { await api("api/dev/login", { id: m.id }); await refresh(); },
      }, m.name)))));
    return;
  }
  const u = info.ha_user || {};
  app.replaceChildren(el("section", {},
    el("h2", {}, "아직 등록되지 않은 사용자예요"),
    el("p", {}, "엄마 아빠에게 이 화면을 보여 주세요."),
    el("p", { class: "muted" },
      "칭찬통장 앱 설정의 members 에서, 이 사람의 ha_user 칸에 아래 로그인 아이디를 적고 앱을 다시 시작하면 됩니다."),
    el("ul", { class: "list" },
      el("li", {}, el("span", { class: "what" }, "로그인 아이디"), el("strong", {}, u.username || "(알 수 없음)")),
      el("li", {}, el("span", { class: "what" }, "표시 이름"), el("span", {}, u.display_name || "(알 수 없음)")),
      el("li", {}, el("span", { class: "what" }, "사용자 ID"), el("span", { class: "when" }, u.id || "(알 수 없음)")))));
}

async function refresh() {
  try {
    state = await api("api/state" + (viewAs ? "?as=" + encodeURIComponent(viewAs) : ""));
    render();
  } catch (err) {
    if (err.data && err.data.error === "unregistered") showUnregistered(err.data);
    else if (!state) app.replaceChildren(el("p", { class: "muted" }, "서버에 연결할 수 없어요. 잠시 뒤 다시 시도합니다."));
  }
}

refresh();
setInterval(() => { if (state) Object.values(tickers).forEach((tick) => tick()); }, 1000);
setInterval(() => { if (!document.hidden) refresh(); }, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
