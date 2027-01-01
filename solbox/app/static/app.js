/* 작은 화면 보강. 모두 선택 사항이라 스크립트가 없어도 화면은 쓸 수 있다. */
(function () {
  "use strict";

  // 앱으로 설치(PWA): 서비스 워커는 HTTPS(또는 localhost)에서만 등록된다. 안 돼도 화면은 그대로 쓴다 (routers/pwa.py)
  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () { /* 등록 실패는 무시: 설치만 못 할 뿐이다 */ });
    });
  }

  function hashId() {
    var h = location.hash.slice(1);
    try { h = decodeURIComponent(h); } catch (e) { /* 깨진 조각은 그대로 둔다 */ }
    return h;
  }

  // 글 칸 한도: 서버는 한 칸에 1MB(한글 약 30만 자)까지 받는다. 넘으면 보내지 않고 그 칸 옆에 알린다 (보내면 쓴 글을 잃는다, 베타 점검 2026-11-27)
  var FIELD_MAX_BYTES = 1000 * 1024;
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.querySelectorAll || (form.method || "").toLowerCase() !== "post") return;
    var big = Array.prototype.filter.call(form.querySelectorAll("textarea"), function (ta) {
      return ta.name && new Blob([ta.value]).size > FIELD_MAX_BYTES;
    })[0];
    if (!big) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    var note = big.parentNode.querySelector(".field-err.too-long");
    if (!note) {
      note = document.createElement("p");
      note.className = "field-err too-long";
      note.setAttribute("role", "alert");
      big.insertAdjacentElement("afterend", note);
    }
    note.textContent = "글이 너무 길어요 (한 칸에 한글 약 30만 자까지). 나누어 저장하거나 .txt 파일로 올려 주세요. 쓴 글은 그대로 있어요.";
    big.focus();
  }, true);

  // 고르면 그 주소로 가는 칸 (select[data-nav]: 목록 정렬 등, 5차 F2). 값은 같은 앱 안 주소만
  document.querySelectorAll("select[data-nav]").forEach(function (sel) {
    sel.addEventListener("change", function () {
      var v = sel.value || "";
      if (v.charAt(0) === "/" && v.charAt(1) !== "/") window.location.href = v;
    });
  });

  // 펼침 상태 기억 (홈 "그 밖의 현황" 등 details[data-remember]): 이 브라우저에만 남긴다. 저장이 막혀도 기본(접힘)으로 동작한다
  document.querySelectorAll("details[data-remember]").forEach(function (box) {
    var key = "solbox.open." + box.dataset.remember;
    try { if (localStorage.getItem(key) === "1") box.open = true; } catch (e) {}
    box.addEventListener("toggle", function () { try { localStorage.setItem(key, box.open ? "1" : "0"); } catch (e) {} });
  });

  // 주소 #아이디 가 접힌 details 안을 가리키면 펼치고 그 자리로 (관리 › 시스템 "정상·꺼짐 항목" 안의 #transcriber 등)
  var openHash = function () {
    var id = decodeURIComponent((window.location.hash || "").slice(1));
    var el = id && document.getElementById(id);
    var box = el && el.closest("details:not([open])");
    if (box) { box.open = true; el.scrollIntoView(); }
  };
  openHash();
  window.addEventListener("hashchange", openHash);

  // 휴대폰 "메뉴", 왼쪽 아래 이름, 위쪽 "AI 작업" 펼침: 바깥을 누르거나 Esc 를 누르면 닫는다 (스크립트 없으면 단추를 다시 눌러 닫는다)
  // "AI 작업"은 15초마다 새로 그려지므로 누를 때 찾는다. 펼친 메뉴 뒤의 가림막은 펼침 자신이라 함께 닫는다
  var FOLDS = "details.m-menu[open], details.who-menu[open], details.jobtray[open]";
  document.addEventListener("click", function (e) {
    document.querySelectorAll(FOLDS).forEach(function (box) { if (e.target === box || !box.contains(e.target)) box.open = false; });
  });
  document.addEventListener("keydown", function (e) {
    var box = e.key === "Escape" && document.querySelector(FOLDS);
    if (box) { box.open = false; box.querySelector("summary").focus(); }
  });

  // 사이드 메뉴: 현재 항목이 보이게 메뉴 안에서만 옮긴다 (좁은 화면은 가로 줄, 넓은 화면은 키가 모자라 세로로 밀릴 때). 가로 줄 끝에 닿으면 끝 표시를 감춘다
  var topNav = document.querySelector(".side-nav");
  if (topNav) {
    var syncNav = function () { topNav.classList.toggle("at-end", topNav.scrollLeft + topNav.clientWidth >= topNav.scrollWidth - 2); };
    var placeNav = function () {
      var curItem = topNav.querySelector('[aria-current="page"]');
      if (curItem && topNav.scrollWidth > topNav.clientWidth) {
        topNav.scrollLeft += curItem.getBoundingClientRect().left - topNav.getBoundingClientRect().left - (topNav.clientWidth - curItem.offsetWidth) / 2;
      }
      if (curItem && topNav.scrollHeight > topNav.clientHeight) {
        var top = curItem.getBoundingClientRect().top - topNav.getBoundingClientRect().top;
        if (top < 0 || top + curItem.offsetHeight > topNav.clientHeight) topNav.scrollTop += top - (topNav.clientHeight - curItem.offsetHeight) / 2;
      }
    };
    placeNav();
    topNav.addEventListener("scroll", syncNav);
    window.addEventListener("resize", syncNav);
    syncNav();
  }

  // 옆으로 미는 줄(단계 막대·제안 단계·구분 탭): 현재 항목이 보이게 그 줄 안에서만 옮기고, 더 밀 곳이 있는 쪽 가장자리를 흐리게 한다 (HTMX 로 바뀐 줄도)
  var SCROLLERS = ".stagebar .steps, .stepbar ol, .tools > .seg, .tool-more-body .seg, .tablewrap";
  function initScrollers(root) {
    (root || document).querySelectorAll(SCROLLERS).forEach(function (el) {
      if (el.dataset.sf) return;
      el.dataset.sf = "1";
      el.classList.add("fade-x");
      var sync = function () {
        el.classList.toggle("can-left", el.scrollLeft > 2);
        el.classList.toggle("can-right", el.scrollLeft + el.clientWidth < el.scrollWidth - 2);
      };
      var cur = el.querySelector('[aria-current], .current');
      if (cur && el.scrollWidth > el.clientWidth) {
        el.scrollLeft += cur.getBoundingClientRect().left - el.getBoundingClientRect().left - (el.clientWidth - cur.offsetWidth) / 2;
      }
      el.addEventListener("scroll", sync);
      window.addEventListener("resize", sync);
      sync();
    });
  }
  initScrollers();
  document.body.addEventListener("htmx:oobAfterSwap", function (e) { initScrollers(e.target.parentNode || document); });
  document.body.addEventListener("htmx:afterSwap", function (e) { initScrollers(e.target); });

  // 전체 검색: "/" 를 누르면 검색칸으로 (입력칸에 글을 쓰는 중에는 그냥 "/" 가 입력된다)
  var globalSearch = document.getElementById("global-search");
  var suggest = document.getElementById("search-suggest");
  if (globalSearch && suggest) {  // 미리보기 닫기: Esc, 바깥 누르기, 검색칸 비우기 (UX 2026-12-02 F18)
    var closeSuggest = function () { suggest.innerHTML = ""; };
    document.addEventListener("click", function (e) { if (!e.target.closest || !e.target.closest(".search")) closeSuggest(); });
    globalSearch.closest("form").addEventListener("keydown", function (e) {
      if (e.key === "Escape" && suggest.innerHTML) { e.preventDefault(); closeSuggest(); globalSearch.focus(); }
      if (e.key === "ArrowDown" && e.target === globalSearch) { var first = suggest.querySelector("a"); if (first) { e.preventDefault(); first.focus(); } }
    });
    globalSearch.addEventListener("input", function () { if (!globalSearch.value.trim()) closeSuggest(); });
  }
  if (globalSearch) {
    document.addEventListener("keydown", function (e) {
      var cmdK = (e.ctrlKey || e.metaKey) && !e.altKey && (e.key === "k" || e.key === "K"); // Ctrl+K(⌘K): 입력 중에도 검색칸으로 (UX 개선 2026-11-26)
      if (cmdK && !e.defaultPrevented) { e.preventDefault(); globalSearch.focus(); globalSearch.select(); return; }
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
      if (e.isComposing || e.keyCode === 229) return; // 한글 조합 중에는 가로채지 않는다
      var t = e.target, tag = t && t.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable)) return;
      e.preventDefault();
      globalSearch.focus();
      globalSearch.select();
    });
  }

  // 키보드 (4차 개선): 입력칸 밖에서 j·k 는 목록 줄 오가기(줄 제목 링크에 초점, Enter 로 열기), n 은 이 화면의 새로 만들기(제목 줄 주 버튼),
  // w 는 어디서든 활동 기록 쓰기. 한글 조합·수정 키가 눌린 때는 가로채지 않는다
  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.isComposing || e.keyCode === 229) return;
    var t = e.target, tag = t && t.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable)) return;
    var key = e.key;
    if (key === "j" || key === "k") {
      var links = Array.prototype.slice.call(document.querySelectorAll("table.list-table tbody tr td:first-child a, .fu-list .fu-task, ul.result-list a.row-title, .ov-board a.ov-item, .r-list a.r-row"))
        .filter(function (a) { return a.tagName === "A" && a.offsetParent !== null; });
      if (!links.length) return;
      e.preventDefault();
      var at = links.indexOf(document.activeElement);
      var next = at < 0 ? 0 : Math.min(links.length - 1, Math.max(0, at + (key === "j" ? 1 : -1)));
      links[next].focus();
      links[next].scrollIntoView({ block: "nearest" });
    } else if (key === "x") {  // 후속 조치 줄에서 x 는 완료 표시 (홈 비평 2026-12-04 F5)
      var row = document.activeElement && document.activeElement.closest && document.activeElement.closest("li.fu");
      var check = row && row.querySelector("[data-fu-toggle]");
      if (check) { e.preventDefault(); check.click(); }
    } else if (key === "n") {
      var primary = document.querySelector(".page-header:not(.detail) .actions a.button.primary");
      if (primary) { e.preventDefault(); primary.click(); }
    } else if (key === "?") {  // 단축키 표 (5차 F20)
      e.preventDefault();
      showKeys();
    } else if (key === "w") {
      // 상세 화면이면 그 기록이 미리 이어진 활동 기록 쓰기로 (5차 F10): 화면의 "활동 기록 쓰기" 링크(data-write-here)가 먼저, 없으면 주소로 짐작
      var here = document.querySelector("a[data-write-here]");
      var m = location.pathname.match(/^\/(customers|partners|projects|solutions|opportunities|dept-opportunities)\/(\d+)$/);
      var param = { "customers": "customer_id", "partners": "partner_id", "projects": "project_id", "solutions": "solution_id", "opportunities": "opportunity_id", "dept-opportunities": "dept_opportunity_id" };
      var url = here ? here.getAttribute("href") : (m ? "/activities/new?" + param[m[1]] + "=" + m[2] : "/activities/new");
      if (location.pathname !== "/activities/new") { e.preventDefault(); location.href = url; }
    }
  });

  // "아직 없는 것" 카드의 동작이 제목 줄 주 버튼과 같은 곳이면 카드 쪽은 이름만 남긴다 (6차 비평 F9: 같은 버튼이 두 번)
  (function () {
    var primary = document.querySelector(".page-header .actions a.button.primary");
    if (!primary) return;
    document.querySelectorAll(".empty-rels li a").forEach(function (a) {
      if (a.getAttribute("href") === primary.getAttribute("href")) a.hidden = true;
    });
  })();

  // 휴대폰 아래 "+"와 위쪽 줄의 "+ 활동 기록"도 지금 보는 기록을 이어받는다 (6차 F28): 화면의 "활동 기록 쓰기"(data-write-here) 주소로
  (function () {
    var plus = document.querySelector(".tabbar .tab-add");
    if (!plus) return;
    var here = document.querySelector("a[data-write-here]");
    var m = location.pathname.match(/^\/(customers|partners|projects|solutions|opportunities|dept-opportunities)\/(\d+)$/);
    var param = { "customers": "customer_id", "partners": "partner_id", "projects": "project_id", "solutions": "solution_id", "opportunities": "opportunity_id", "dept-opportunities": "dept_opportunity_id" };
    var to = here ? here.getAttribute("href") : m ? "/activities/new?" + param[m[1]] + "=" + m[2] : "";
    if (to) document.querySelectorAll(".tabbar .tab-add, .top .top-write").forEach(function (a) { a.setAttribute("href", to); });
  })();

  // 목록 표: 이 쪽의 모든 줄이 "–"(none_dash)뿐인 열은 숨긴다 (UX 2026-12-02 재비평 F9: 쓰지 않는 열이 표 폭의 30%를 차지했다).
  // 줄이 둘 이상일 때만, 첫 열(제목)은 그대로. 스크립트가 없으면 모든 열이 보인다
  document.querySelectorAll("table.list-table").forEach(function (table) {
    var rows = Array.prototype.slice.call(table.querySelectorAll("tbody tr")).filter(function (tr) { return !tr.closest("details:not([open])") && tr.children.length > 1; });
    if (rows.length < 2) return;
    var n = rows[0].children.length;
    for (var c = 1; c < n; c++) {
      var empty = rows.every(function (tr) {
        var td = tr.children[c];
        return td && td.textContent.trim() === "–" && td.querySelector(".dash-none");
      });
      if (!empty) continue;
      rows.forEach(function (tr) { tr.children[c].hidden = true; });
      var th = table.querySelectorAll("thead tr > *")[c];
      if (th) th.hidden = true;
      var col = table.querySelectorAll("colgroup col")[c];
      if (col) col.style.display = "none";
    }
  });

  // 되돌리기는 위쪽 결과 알림(.flash) 안의 한 동작으로 (5차 F7). 알림이 없으면 제자리에 둔다
  (function () {
    var flash = document.querySelector(".flash[data-flash]");
    var undo = document.querySelector("form[data-flash-undo]");
    if (!flash || !undo) return;
    var note = undo.querySelector(".muted");
    if (note) note.remove();
    undo.classList.add("flash-undo");
    var x = flash.querySelector(".flash-x");
    flash.insertBefore(undo, x);
  })();

  // 메모 화면의 미리 고른 연결 칩 ×: 숨은 칸을 지우고, 고객이면 숨겨 둔 고객 칸을 연다 (6차 비평 F32)
  document.querySelectorAll("[data-unchip]").forEach(function (btn) {
    btn.hidden = false;
    btn.addEventListener("click", function () {
      var param = btn.getAttribute("data-unchip");
      var form = btn.closest("form");
      if (form) form.querySelectorAll('input[type=hidden][name="' + param + '"]').forEach(function (i) { i.remove(); });
      var chip = btn.parentElement;
      var box = chip && chip.parentElement;
      if (chip) chip.remove();
      if (box && !box.querySelector(".chip")) box.remove();
    });
  });

  // 여러 개 고르기: 고른 개수 (5차 F22). 고르기를 그만두면 고른 것을 푼다
  document.querySelectorAll("[data-bulk-count]").forEach(function (out) {
    var formId = out.getAttribute("data-bulk-count");
    var boxes = function () { return document.querySelectorAll('input[type=checkbox][form="' + formId + '"]'); };
    var show = function () {
      var n = 0;
      boxes().forEach(function (b) { if (b.checked) n++; });
      out.textContent = n + "개 고름";
    };
    document.addEventListener("change", function (e) { if (e.target && e.target.getAttribute && e.target.getAttribute("form") === formId) show(); });
    var mode = out.closest("details");
    if (mode) mode.addEventListener("toggle", function () { if (!mode.open) { boxes().forEach(function (b) { b.checked = false; }); show(); } });
    // "모두 고르기" / "모두 풀기" (6차 비평 F23): 스크립트가 있을 때만 보이는 버튼
    var all = document.querySelector('[data-pick-all="' + formId + '"]');
    if (all) {
      all.hidden = false;
      all.addEventListener("click", function () {
        var list = boxes(), every = true;
        list.forEach(function (b) { if (!b.checked) every = false; });
        list.forEach(function (b) { b.checked = !every; });
        all.textContent = every ? "모두 고르기" : "모두 풀기";
        show();
      });
    }
    show();
  });

  // 메모 화면 "최근 고객" 칩: 누르면 아래 고객 칸을 그 고객으로 (다시 누르면 풀린다). 고객 칸을 바꾸면 칩 표시도 따라간다 (5차 F9)
  (function () {
    var sel = document.getElementById("f-customer_id");
    var chips = document.querySelectorAll("button.pick-cust");
    if (!sel || !chips.length) return;
    var sync = function () { chips.forEach(function (c) { c.setAttribute("aria-pressed", c.getAttribute("data-cust") === sel.value ? "true" : "false"); }); };
    chips.forEach(function (c) {
      c.addEventListener("click", function () { sel.value = c.getAttribute("aria-pressed") === "true" ? "" : c.getAttribute("data-cust"); sel.dispatchEvent(new Event("change", { bubbles: true })); sync(); });
    });
    sel.addEventListener("change", sync);
    sync();
  })();
  // 메모 칸은 쓰는 만큼 늘어난다 (화면 높이의 60% 까지, 5차 F9)
  (function () {
    var memo = document.getElementById("f-raw_text");
    if (!memo) return;
    var cap = function () { return Math.round(window.innerHeight * 0.6); };
    var grow = function () { memo.style.height = "auto"; memo.style.height = Math.min(memo.scrollHeight + 2, cap()) + "px"; memo._growLen = memo.value.length; };
    memo.addEventListener("input", function () {  // 늘어날 때는 접지 않고 넘친 만큼만 (속도 개선 2026-12-10, 아래 fitTyping 과 같은 까닭)
      if (memo._growLen !== undefined && memo.value.length >= memo._growLen) {
        memo._growLen = memo.value.length;
        if (memo.scrollHeight > memo.clientHeight && memo.clientHeight < cap()) memo.style.height = Math.min(memo.scrollHeight + 2, cap()) + "px";
        return;
      }
      grow();
    });
    if (memo.value) grow();
  })();

  // 단축키 표 (? 키, 5차 F20): 도움말 화면의 단축키 목록과 같은 내용. Esc·닫기·바깥 누르기로 닫는다
  function showKeys() {
    var dlg = document.getElementById("keys-dialog");
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.id = "keys-dialog";
      dlg.className = "keys-dialog";
      dlg.setAttribute("aria-labelledby", "keys-dialog-h");
      var rows = [["/", "전체 검색칸으로"], ["Ctrl + K", "어디서든 전체 검색"], ["j · k", "목록에서 다음·앞 줄 (Enter 로 열기)"], ["x", "할 일 줄에서 완료로 표시"], ["n", "목록에서 새로 만들기"], ["w", "활동 기록 쓰기 (상세 화면이면 그 기록이 이어져요)"], ["Esc", "되묻기·이 창 닫기"], ["?", "이 표 열기"]];
      var html = '<h2 id="keys-dialog-h">단축키</h2><dl class="keys">';
      rows.forEach(function (r) { html += "<div><dt><kbd>" + r[0] + "</kbd></dt><dd>" + r[1] + "</dd></div>"; });
      html += '</dl><p class="keys-foot"><a href="/help#h-keys">도움말에서 보기</a> <button type="button" class="small" data-close>닫기</button></p>';
      dlg.innerHTML = html;
      document.body.appendChild(dlg);
      dlg.addEventListener("click", function (ev) { if (ev.target === dlg || (ev.target.hasAttribute && ev.target.hasAttribute("data-close"))) dlg.close(); });
    }
    if (typeof dlg.showModal === "function") { if (!dlg.open) dlg.showModal(); } else { location.href = "/help#h-keys"; }
  }

  // 단계 막대 (재비평 3차 F7): 바로 옆이 아닌 단계·보류·실패는 한 번 더 눌러야 옮긴다 (첫 누름은 "한 번 더 누르면 …로 옮겨요"로 바뀌고 4초 뒤 되돌아간다).
  // 스크립트가 없으면 바로 옮기고, 옮긴 뒤 화면의 "되돌리기"로 돌아갈 수 있다
  document.querySelectorAll("button[data-confirm-step]").forEach(function (btn) {
    var label = btn.innerHTML, timer = null;
    btn.addEventListener("click", function (e) {
      if (btn.dataset.armed === "1") return;
      e.preventDefault();
      btn.dataset.armed = "1";
      btn.classList.add("armed");
      var say = btn.dataset.confirmLabel || ("한 번 더 누르면 ‘" + btn.dataset.confirmStep + "’(으)로 옮겨요");  // 조사는 서버가 붙인다 (5차 F1)
      btn.textContent = say;
      var live = document.getElementById("sr-live");  // 화면 읽기 프로그램에도 확인 요청을 알린다 (5차: 버튼 글만 바뀌어 놓쳤다)
      if (!live) { live = document.createElement("p"); live.id = "sr-live"; live.className = "sr-only"; live.setAttribute("role", "status"); live.setAttribute("aria-live", "polite"); document.body.appendChild(live); }
      live.textContent = say;
      timer = setTimeout(function () { btn.dataset.armed = ""; btn.classList.remove("armed"); btn.innerHTML = label; }, 4000);
    });
  });

  // 체크 상자 목록: 선택 수 표시와 걸러 보기
  document.querySelectorAll(".picker").forEach(function (box) {
    var count = box.querySelector("[data-count]");
    var over = box.querySelector(".pick-more"); // 접힌 "끝난 건": 찾을 때는 함께 찾고, 찾지 않을 때는 접힌 그대로 둔다
    var items = box.querySelectorAll(".picker-list label");
    var filter = box.querySelector(".picker-filter");
    box.addEventListener("change", function () {
      var n = box.querySelectorAll(".picker-list input:checked").length;
      if (count) count.textContent = n ? " · " + n + "개 선택" : "";
    });
    if (!filter) return;
    filter.hidden = false;
    filter.addEventListener("keydown", function (e) {
      if (e.key === "Enter") e.preventDefault(); // 걸러 보기에서 Enter 로 폼이 저장되지 않게
    });
    // 항목이 많으면 "찾아서 고르기" (UX 2026-12-02 F11): 빈 검색일 때는 고른 것만 보이고, 이름을 치면 맞는 것이 나온다. "모두 보기"로 전부 펼친다.
    // 스크립트가 없으면 예전처럼 모든 체크 상자가 보인다
    var showAll = false;
    var hint = document.createElement("p");
    hint.className = "picker-hint muted";
    var allBtn = document.createElement("button");
    allBtn.type = "button";
    allBtn.className = "linklike";
    allBtn.addEventListener("click", function () { showAll = !showAll; apply(); });
    var lists = box.querySelectorAll(".picker-list");
    lists[0].insertAdjacentElement("afterend", hint);
    var apply = function () {
      var q = filter.value.trim().toLowerCase();
      var shown = 0;
      items.forEach(function (l) {
        var name = l.querySelector(".pname");
        var input = l.querySelector("input");
        var hit = (name ? name.textContent : l.textContent).toLowerCase().indexOf(q) >= 0;
        l.hidden = q !== "" ? !hit : !(showAll || (input && input.checked) || (over && over.contains(l)));
        if (!l.hidden) shown++;
      });
      lists.forEach(function (box) { box.hidden = !box.querySelector("label:not([hidden])"); });
      if (over) { over.hidden = lists[lists.length - 1].hidden; if (q !== "") over.open = true; }
      hint.textContent = q !== "" ? (shown ? "" : "맞는 이름이 없어요. ") : (showAll ? "" : "이름을 입력해 찾아요 (전체 " + items.length + "개). ");
      allBtn.textContent = showAll ? "고른 것만 보기" : "모두 보기";
      if (q === "") hint.appendChild(allBtn);
    };
    filter.placeholder = "이름을 입력해 찾기";
    filter.addEventListener("input", apply);
    box.addEventListener("change", function () { if (filter.value.trim() === "" && !showAll) apply(); });
    apply();
  });

  // 직접 입력 폼: 위 "연결"에서 고른 고객이 하나면 아래 고객 니즈의 고객 칸(아직 손대지 않은 칸)을 그 이름으로 (5차 F11: 같은 고객을 두 번 적었다)
  (function () {
    var box = document.querySelector('.picker[data-field="customer_ids"]');
    if (!box) return;
    box.addEventListener("change", function () {
      var picked = box.querySelectorAll(".picker-list input:checked");
      var name = picked.length === 1 ? (picked[0].closest("label").querySelector(".pname") || {}).textContent || "" : "";
      document.querySelectorAll('input[name="ds_customer"][data-default]').forEach(function (inp) {
        if (inp.value === inp.getAttribute("data-default")) { inp.value = name; inp.setAttribute("data-default", name); }
      });
    });
  })();

  // 올리기 화면: 파일 없이 글만 붙였으면 "활동 기록으로 바로 쓰기" (5차 F17). 누르면 붙인 글을 활동 기록 메모 칸으로 보낸다
  (function () {
    var route = document.querySelector("[data-paste-route]");
    if (!route) return;
    var form = route.closest("form");
    var text = form.querySelector("[data-paste-text]");
    var raw = route.querySelector('input[name="raw_text"]');
    var files = form.querySelectorAll('input[type="file"]');
    var btn = route.querySelector("[data-paste-to-activity]");
    var home = btn.parentNode, next = btn.nextSibling;
    var bar = form.querySelector(".savebar");
    var main = bar && bar.querySelector("button.primary");
    var blocked = route.hasAttribute("data-ai-blocked");
    var update = function () {
      var hasFile = Array.prototype.some.call(files, function (f) { return f.files && f.files.length; });
      var show = !!(text && text.value.trim()) && !hasFile;
      route.hidden = !show;
      // AI가 꺼진 날 글만 붙였으면 "활동 기록으로 바로 쓰기" 가 저장 막대의 주 버튼 (정리되지 않을 "올리기" 는 보조로, 8차 F3)
      if (blocked && bar && main) {
        if (show && btn.parentNode !== bar) { bar.insertBefore(btn, main); btn.className = "primary"; main.classList.remove("primary"); }
        else if (!show && btn.parentNode === bar) { home.insertBefore(btn, next); btn.className = "is-strong"; main.classList.add("primary"); }
      }
    };
    if (text) text.addEventListener("input", update);
    files.forEach(function (f) { f.addEventListener("change", update); });
    btn.addEventListener("click", function () { raw.disabled = false; raw.value = text.value; });
    update();
  })();

  // 도움말 (UX 2026-12-02 F21): 주소 조각(#sales 등)의 항목을 펼치고, 찾기 칸은 글이 맞는 항목만 펼쳐 보인다
  var helpFind = document.getElementById("help-find");
  if (helpFind) {
    var howto = Array.prototype.slice.call(document.querySelectorAll(".howto-list > details"));
    var openHash = function () {
      var id = decodeURIComponent((location.hash || "").slice(1));
      var d = id && document.getElementById(id);
      if (!d) return;
      for (var up = d; up; up = up.parentElement) { if (up.tagName === "DETAILS") up.open = true; }  // 묶음 안의 항목이면 묶음도 편다 (2027-01-01)
      if (d.tagName === "DETAILS") d.scrollIntoView({ block: "start" });
    };
    // 다른 화면의 "도움말"로 왔으면 그 화면의 안내를 맨 위로 옮겨 펴 둔다 (새 모양 2027-01-01)
    var here = document.getElementById("help-here"), moved = null;
    var bringHere = function () {
      var id = decodeURIComponent((location.hash || "").slice(1)), d = id && document.getElementById(id), from = null;
      if (!here || !d || howto.indexOf(d) < 0) return false;
      try { from = new URL(document.referrer); } catch (e) { return false; }
      if (from.origin !== location.origin) return false;
      var names = JSON.parse(here.getAttribute("data-names")), at = from.pathname.replace(/^\/+/, ""), best = null;
      Object.keys(names).forEach(function (key) {
        var on = key ? at === key || at.indexOf(key + "/") === 0 : at === "";
        if (on && names[key][0] === id && (best === null || key.length > best.length)) best = key;
      });
      if (best === null) return false;
      document.getElementById("h-here").textContent = names[best][1] + " 화면의 도움말";
      here.appendChild(d);
      here.hidden = false;
      d.open = true;
      moved = d;
      window.scrollTo(0, 0);
      return true;
    };
    if (!bringHere()) openHash();
    window.addEventListener("hashchange", openHash);
    helpFind.closest("label").hidden = false;
    var none = document.getElementById("help-find-none");
    helpFind.addEventListener("keydown", function (e) { if (e.key === "Enter") e.preventDefault(); });
    // 용어·단계 표의 줄도 거르고, 맞는 것이 없는 구역은 숨긴다. 맞은 수를 알린다 (4차 개선: "이럴 땐 이렇게"만 걸렀다)
    var glRows = Array.prototype.slice.call(document.querySelectorAll("dl.glossary .gl-row"));
    var flowCard = document.querySelector(".help-flow"), faqCard = document.querySelector(".help-faq");
    var folds = Array.prototype.slice.call(document.querySelectorAll("details.help-group, details.help-sec, details.help-keys"));  // 찾는 동안만 펴고, 지우면 다시 접는다
    var countBox = document.getElementById("help-find-count");
    var keyRows = Array.prototype.slice.call(document.querySelectorAll("dl.keys > div"));  // 단축키 표도 거른다 (7차 비평 F18)
    var findSearch = document.getElementById("help-find-search");
    // 맞은 낱말에 <mark> 를 달고 (멈추면) 첫 자리로 옮긴다 (8차 비평 F6: 긴 글이 통째로 펼쳐져 어디가 맞았는지 몰랐다)
    var helpRoot = document.querySelector("main") || document.body;
    var unmark = function () {
      helpRoot.querySelectorAll("mark.help-hit").forEach(function (m) {
        var parent = m.parentNode;
        parent.replaceChild(document.createTextNode(m.textContent), m);
        parent.normalize();
      });
    };
    var markAll = function (q) {
      var scopes = howto.concat(glRows, keyRows).filter(function (el) { return !el.hidden; });
      var first = null;
      scopes.forEach(function (scope) {
        var walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, null);
        var nodes = [];
        while (walker.nextNode()) nodes.push(walker.currentNode);
        nodes.forEach(function (node) {
          var text = node.nodeValue, low = text.toLowerCase(), at = low.indexOf(q);
          if (at < 0 || !node.parentNode || node.parentNode.closest("script,style,mark")) return;
          var frag = document.createDocumentFragment(), from = 0;
          while (at >= 0) {
            frag.appendChild(document.createTextNode(text.slice(from, at)));
            var m = document.createElement("mark");
            m.className = "help-hit";
            m.textContent = text.slice(at, at + q.length);
            frag.appendChild(m);
            if (!first) first = m;
            from = at + q.length;
            at = low.indexOf(q, from);
          }
          frag.appendChild(document.createTextNode(text.slice(from)));
          node.parentNode.replaceChild(frag, node);
        });
      });
      return first;
    };
    var jumpTimer = null;
    helpFind.addEventListener("input", function () {
      unmark();
      var q = helpFind.value.trim().toLowerCase(), hits = 0, rowHits = 0;
      howto.forEach(function (d) {
        var hit = !q || d.textContent.toLowerCase().indexOf(q) >= 0;
        d.hidden = !hit;
        if (q) d.open = hit;
        if (hit) hits++;
      });
      glRows.forEach(function (r) {
        var hit = !q || r.textContent.toLowerCase().indexOf(q) >= 0;
        r.hidden = !hit;
        if (hit && q) rowHits++;
      });
      document.querySelectorAll("dl.glossary").forEach(function (dl) {
        var any = Array.prototype.some.call(dl.querySelectorAll(".gl-row"), function (r) { return !r.hidden; });
        dl.hidden = !any;
        var head = dl.previousElementSibling;
        if (head && head.tagName === "H3") head.hidden = !any;
      });
      var keyHits = 0;
      keyRows.forEach(function (r) {
        var hit = !q || r.textContent.toLowerCase().indexOf(q) >= 0;
        r.hidden = !hit;
        if (hit && q) keyHits++;
      });
      ["h-terms", "h-how"].forEach(function (id) {
        var el = document.getElementById(id);
        var sec = el && el.closest("section");
        if (!sec) return;
        var shown = id === "h-how" ? hits > 0 || keyHits > 0 : sec.querySelector("dl.glossary:not([hidden])") !== null;
        sec.hidden = !!q && !shown;
      });
      if (flowCard) flowCard.hidden = !!q;
      folds.forEach(function (g) {
        if (g.classList.contains("help-group")) g.hidden = !!q && !g.querySelector(".howto-list > details:not([hidden])");
        if (g.classList.contains("help-keys")) g.hidden = !!q && !keyHits;
        g.open = !!q;
      });
      if (!q) howto.forEach(function (d) { d.open = d === moved; });
      if (moved) here.hidden = !!q && moved.hidden;
      var nothing = q && hits === 0 && rowHits === 0 && keyHits === 0;
      if (faqCard) faqCard.hidden = !!q && !nothing;  // 못 찾았으면 자주 묻는 것을 다시 보인다
      if (countBox) countBox.textContent = q && !nothing ? "맞는 안내 " + hits + "개 · 말 뜻 " + rowHits + "줄" + (keyHits ? " · 단축키 " + keyHits + "줄" : "") : "";  // 0건이면 아래 한 문장만
      if (none) none.hidden = !nothing;
      if (findSearch) findSearch.href = "/search?q=" + encodeURIComponent(helpFind.value.trim());
      var first = q && !nothing ? markAll(q) : null;
      clearTimeout(jumpTimer);
      if (first) jumpTimer = setTimeout(function () { first.scrollIntoView({ block: "center", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }, 600);  // 치는 동안은 움직이지 않는다
    });
  }

  // 제안 상세: 주소 조각의 구역을 펼친다
  var bar = document.querySelector(".stepbar ol");
  if (bar) {
    var sections = { target: 1, directions: 1, chat: 1, outline: 1, deck: 1 };
    var reveal = function (id) {
      if (!Object.prototype.hasOwnProperty.call(sections, id)) return;
      var el = document.getElementById(id);
      if (!el) return;
      for (var d = el; d; d = d.parentElement) { if (d.tagName === "DETAILS") d.open = true; }
      el.scrollIntoView();
    };
    window.addEventListener("hashchange", function () { reveal(hashId()); });
    bar.querySelectorAll("a").forEach(function (a) {
      a.addEventListener("click", function (e) {
        e.preventDefault();
        history.replaceState(null, "", a.getAttribute("href"));
        reveal(a.getAttribute("href").slice(1));
      });
    });
    var cur = bar.querySelector(".current");
    if (cur) bar.scrollLeft += cur.getBoundingClientRect().left - bar.getBoundingClientRect().left - (bar.clientWidth - cur.offsetWidth) / 2;
    reveal(hashId());
  }

  // 제안 대화: 답을 기다리는 동안은 맨 끝 말풍선(#chat-tail)만 갱신된다. 읽던 자리를 존중한다:
  // 사용자가 끝에서 40px 안에 있었을 때만 끝으로 따라가고, 위로 올려 읽는 중이면 그대로 둔다.
  // 답이 끝나면(대화 구역 전체 교체) 이전 대화 펼침·쓰던 글을 되살리고, 따라가던 중이면 새 답변의 첫머리가 보이게 한다.
  (function () {
    var NEAR = 40;
    var box = function () { return document.querySelector("[data-chat-scroll]"); };
    var tailState = function () {
      var t = document.getElementById("chat-tail");
      return t ? t.dataset.state : null;
    };
    var waiting = function (state) { return state === "pending" || state === "running"; };
    var prev = tailState();
    var atBottom = function (b) { return b.scrollHeight - b.scrollTop - b.clientHeight <= NEAR; };
    var pin = function () { var b = box(); if (b) b.scrollTop = b.scrollHeight; };
    pin();
    var chatSection = document.getElementById("chat");
    if (chatSection) chatSection.addEventListener("toggle", function () { if (chatSection.open) pin(); });
    var snap = null;
    document.body.addEventListener("htmx:beforeSwap", function () {
      var b = box();
      if (!b) { snap = null; return; }
      var ta = document.getElementById("chat-message");
      snap = { follow: atBottom(b), top: b.scrollTop, more: !!document.querySelector("#chat-live details.more[open]"), draft: ta ? ta.value : "" };
    });
    // afterSwap: 바뀐 직후(그리기 전)에 되돌려, 펼침이 잠깐 닫혔다 열리는 깜빡임이 없다
    document.body.addEventListener("htmx:afterSwap", function () {
      var b = box();
      if (!b || !snap) return;
      var state = tailState();
      var finished = waiting(prev) && !waiting(state);
      var s = snap;
      snap = null;
      if (finished) {
        if (s.more) { var more = document.querySelector("#chat-live details.more"); if (more) more.open = true; }
        var ta = document.getElementById("chat-message");
        if (ta && s.draft && !ta.value) ta.value = s.draft;
        if (s.follow) {
          var answers = b.querySelectorAll(".chat-msg.assistant:not(.live):not(.partial)");
          var last = answers[answers.length - 1];
          if (state === "idle" && last) b.scrollTop += last.getBoundingClientRect().top - b.getBoundingClientRect().top - 8; // 새 답변의 첫머리부터
          else pin();
        } else {
          b.scrollTop = s.top;
        }
        var a = document.activeElement;
        if (ta && !ta.disabled && (!a || a === document.body || a.closest("#chat-live"))) ta.focus({ preventScroll: true });
      } else if (s.follow) {
        pin();
      } else {
        b.scrollTop = s.top;
      }
      prev = state;
    });
  })();

  // 활동 기록 폼: "+ 줄 추가" 는 마지막 줄을 복사해 비운 채 덧붙인다 (후속 조치·고객 니즈 줄)
  document.querySelectorAll("[data-add-row]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var box = document.getElementById(btn.dataset.addRow);
      if (!box || !box.children.length) return;
      var rows = box.querySelectorAll(".gridrow"); // AI 초안의 줄은 "고치기"·"추가" 안에 들어 있다
      if (!rows.length) rows = box.children; // 표와 목록(업무 보고의 계획)은 줄이 곧 자식이다
      var last = rows[rows.length - 1];
      if (!last) return;
      var copy = last.cloneNode(true);
      copy.querySelectorAll(".need-linked, .fu-linked, .fu-unlinked").forEach(function (a) { a.remove(); });
      copy.querySelectorAll("input").forEach(function (i) {
        if (i.type === "checkbox") { i.checked = false; i.value = rows.length; } else { i.value = i.dataset.default || ""; }  // 새 후속 조치 줄의 담당은 기본 "나"
      });
      last.insertAdjacentElement("afterend", copy);
      var first = copy.querySelector("input:not([type=hidden]):not([type=checkbox])");
      if (first && box.dataset.rowFocus !== undefined) first.focus(); // 업무 보고의 계획: 누른 다음 바로 쓴다
    });
  });
  // AI 초안: 빈 줄을 펼치면 "줄 추가" 단추를 보이고, "고치기"를 닫으면 위의 글을 칸 값으로 맞춘다
  document.querySelectorAll("details.row-new").forEach(function (d) {
    d.addEventListener("toggle", function () {
      var btn = d.parentNode && document.querySelector('[data-add-row="' + d.parentNode.id + '"]');
      if (btn) btn.hidden = !d.open;
    });
  });
  document.querySelectorAll(".row-item").forEach(function (item) {
    var edit = item.querySelector("details.row-edit");
    var sync = function () {
      item.querySelectorAll("[data-of]").forEach(function (el) {
        var input = item.querySelector('[name="' + el.dataset.of + '"]');
        if (!input) return;
        var text = input.tagName === "SELECT" ? (input.value ? (input.selectedOptions[0] || {}).textContent : "") : input.value;
        if (input.type === "date" && text) text = kdateText(text);
        var shown = (text || "").trim() || el.dataset.empty;
        if (el.textContent !== shown) el.textContent = shown;
      });
    };
    item.addEventListener("input", sync);
    item.addEventListener("change", sync);
    if (edit) edit.addEventListener("toggle", sync);
    window.addEventListener("pageshow", sync); // 뒤로 가기로 돌아와 브라우저가 칸 값을 되살려도 보이는 글이 저장될 값과 같게
  });

  // 구성안: 확인이 남은 장만 보기
  var syncRemaining = function () {}; // 확인한 뒤에도 부른다: 남은 곳이 없으면 버튼과 그 글을 빼고 모든 장을 보인다 (누르면 다 숨는다)
  document.querySelectorAll(".remaining-toggle").forEach(function (btn) {
    var KEY = "solbox.outline.remaining";
    var apply = function (on) {
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      btn.textContent = on ? "전체 보기" : "남은 장만 보기";
      document.querySelectorAll(".slide-card").forEach(function (c) { c.hidden = on && !c.dataset.remaining; });
    };
    btn.addEventListener("click", function () {
      var on = btn.getAttribute("aria-pressed") !== "true";
      apply(on);
      try { sessionStorage.setItem(KEY, on ? "1" : "0"); } catch (e) { /* 기억은 선택 사항 */ }
    });
    syncRemaining = function () {
      var left = !!document.querySelector(".slide-card[data-remaining]"), on = false;
      document.querySelectorAll(".remaining-toggle, .remaining-word").forEach(function (n) { n.hidden = !left; });
      try { on = sessionStorage.getItem(KEY) === "1"; } catch (e) { on = btn.getAttribute("aria-pressed") === "true"; /* 저장소를 못 쓰면 지금 눌린 대로 */ }
      apply(left && on);
    };
    syncRemaining();
  });

  // 방향 카드: 출처 번호를 누르면 접힌 부분을 펼치고 그 출처로 이동한다
  document.querySelectorAll(".dir-card sup a").forEach(function (a) {
    a.addEventListener("click", function () {
      var t = document.getElementById(a.getAttribute("href").slice(1));
      for (var d = t; d; d = d.parentElement) { if (d.tagName === "DETAILS") d.open = true; }
    });
  });

  // 구성안: 모두 펼치기/접기, 펼친 장 기억
  var getCards = function () { return Array.prototype.slice.call(document.querySelectorAll("details.slide-card")); };
  if (getCards().length) {
    var OPEN_KEY = "solbox.outline.open." + location.pathname;
    var saveOpen = function () {
      var ids = getCards().filter(function (c) { return c.open; }).map(function (c) { return c.id; });
      try { sessionStorage.setItem(OPEN_KEY, JSON.stringify(ids)); } catch (e) { /* 기억은 선택 사항 */ }
    };
    // 기억해 둔 장을 다시 펼친다. 장 번호가 바뀐 처리(이동·삭제·추가, ?renumber=1)는 기억을 버리고 서버가 연 장만 남긴다
    var params = new URLSearchParams(location.search);
    if (!params.has("renumber")) {
      try {
        var saved = JSON.parse(sessionStorage.getItem(OPEN_KEY) || "[]");
        getCards().forEach(function (c) { if (saved.indexOf(c.id) >= 0) c.open = true; });
      } catch (e) { /* 저장소를 못 쓰면 서버가 정한 상태 그대로 */ }
    }
    saveOpen();
    // 기억해 둔 장을 펼치면 위쪽 장의 높이가 달라져 브라우저가 이미 맞춰 둔 앵커 위치가 어긋난다: 펼친 뒤 방금 만진 장으로 다시 맞춘다
    (function () {
      var target = document.getElementById(hashId());
      if (target && target.matches && target.matches("details.slide-card")) {
        target.open = true;
        target.scrollIntoView({ block: "start" });
      }
    })();
    // 주소의 ?open=, ?renumber= 는 한 번 쓰고 지운다. 새로고침하면 기억해 둔 상태를 따른다
    if (["open", "renumber", "notice", "edit", "did"].some(function (k) { return params.has(k); })) {
      ["open", "renumber", "notice", "edit", "did"].forEach(function (k) { params.delete(k); });
      var rest = params.toString();
      try { history.replaceState(null, "", location.pathname + (rest ? "?" + rest : "") + location.hash); } catch (e) { /* 그대로 둔다 */ }
    }
    document.addEventListener("toggle", function (e) { if (e.target.matches && e.target.matches("details.slide-card")) saveOpen(); }, true);
    document.querySelectorAll(".toggle-slides").forEach(function (box) {
      box.hidden = false;
      box.addEventListener("click", function (e) {
        var b = e.target.closest("button");
        if (!b) return;
        getCards().forEach(function (c) { c.open = b.dataset.open === "1"; });
        saveOpen();
      });
    });
    var revealSlide = function () {
      var c = document.getElementById(hashId());
      if (c && c.matches("details.slide-card")) c.open = true;
    };
    window.addEventListener("hashchange", revealSlide);
    revealSlide();

    // 남은 곳이 있는 장을 모두 접었을 때만 맨 위에 "남은 곳 보기" 를 둔다 (펴져 있으면 바로 아래에 있다. 서버도 같은 규칙으로 그린다)
    var syncLook = function () {
      var acts = document.querySelector("#to-check .ns-acts"), left = getCards().filter(function (c) { return c.dataset.remaining; }), made = document.getElementById("look-left");
      if (!acts || !left.length || left.some(function (c) { return c.open; })) { if (made) made.remove(); return; }
      if (acts.querySelector(".primary")) return;
      var a = document.createElement("a");
      a.id = "look-left"; a.className = "button primary"; a.textContent = "남은 곳 보기"; a.href = "#" + left[0].id;
      a.addEventListener("click", function () { left[0].open = true; });
      acts.insertBefore(a, acts.firstChild);
    };
    document.addEventListener("toggle", function (e) { if (e.target.matches && e.target.matches("details.slide-card")) syncLook(); }, true);
    syncLook();
    // 확인할 곳의 버튼은 화면을 다시 불러오지 않고 그 장만 바꾼다. 한 장을 다 보면 접고 다음 남은 장을 연다
    var swapChecked = function (form) {
      var card = form.closest("details.slide-card") || document.getElementById(form.dataset.card), undoing = !!form.dataset.card; // 접힌 장 밑의 "되돌리기" 는 장 밖에 있다: 그 장을 다시 편다
      return fetch(form.action, { method: "POST", credentials: "same-origin", body: new URLSearchParams(new FormData(form)) })
        .then(function (r) { if (!r.ok) throw new Error("status " + r.status); return r.text(); })
        .then(function (html) {
          var doc = new DOMParser().parseFromString(html, "text/html");
          var fresh = doc.getElementById(card.id);
          card = document.getElementById(card.id); // 응답을 기다리는 사이 다른 확인이 카드를 바꿨을 수 있어 바꿀 때 다시 찾는다
          if (!fresh || !card) throw new Error("no card");
          var wasOpen = card.open;
          fresh.open = wasOpen || undoing;
          document.querySelectorAll(".just-done").forEach(function (n) { n.remove(); });
          card.replaceWith(fresh);
          syncRemaining();
          var line = doc.querySelector(".just-done"); // 다 본 장은 접히므로 그 밑에 "다 봤어요 · 되돌리기". 남은 곳이 있는 장이면 그 줄은 새 장 안에 있다
          if (line) fresh.after(line);
          var todo = doc.getElementById("to-check"), curTodo = document.getElementById("to-check");
          if (todo && curTodo) curTodo.innerHTML = todo.innerHTML;
          var said = doc.querySelector("main > .flash"), main = document.querySelector("main"), old = main && main.querySelector(":scope > .flash"); // 확인할 곳이 그사이 바뀌었을 때의 안내
          if (old && said) old.remove();
          if (said && main) { main.insertBefore(said, main.firstChild); said.scrollIntoView({ block: "nearest" }); }
          initSlideForms(fresh);
          if (!fresh.dataset.remaining && wasOpen) {
            fresh.open = false;
            var all = getCards(), at = all.indexOf(fresh);
            var next = all.slice(at + 1).concat(all.slice(0, at)).filter(function (c) { return c.dataset.remaining; })[0];
            if (next) { next.open = true; (line || next).scrollIntoView({ block: "nearest" }); }
            else if (curTodo) curTodo.scrollIntoView({ block: "nearest" }); // 다 봤다: 맨 위에 "PPT 만들기"가 있다
          }
          saveOpen();
          syncLook();
        });
    };
    // 장 전체의 "고치기": 화면을 다시 불러오지 않고 그 장의 글 고치기를 편다
    document.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest("a[data-edit-slide]"), box = a && a.closest("details.slide-card").querySelector(".slide-edit");
      if (!box) return;
      e.preventDefault();
      box.open = true;
      var first = box.querySelector("input[name=title]");
      if (first) first.focus();
    });
    // 확인 요청은 하나씩 차례로 보낸다 (서버의 읽고-고치고-쓰기와 화면 바꾸기가 겹쳐 한 쪽 확인이 사라지지 않게)
    var checkQueue = Promise.resolve();
    document.addEventListener("submit", function (e) {
      var form = e.target;
      if (!window.fetch || !window.DOMParser || !form.matches || !form.matches("form[data-ajax-check]")) return;
      e.preventDefault();
      var btn = form.querySelector("button");
      if (btn) btn.disabled = true;
      var run = function () {
        return swapChecked(form).catch(function () { form.submit(); }); // 안 되면 보통 제출로 되돌린다
      };
      checkQueue = checkQueue.then(run, run);
    });
  }

  // 구성안 편집 폼: 종류에 맞는 칸만 보인다
  function initSlideForms(root) {
    root.querySelectorAll(".slide-form").forEach(function (form) {
      var sel = form.querySelector(".kind-select");
      if (!sel) return;
      var dsel = form.querySelector(".dtype-select");
      var sync = function () {
        form.querySelectorAll("[data-kinds]").forEach(function (el) { el.hidden = el.dataset.kinds.split(" ").indexOf(sel.value) < 0; });
        // 도식 장: 고른 도식 종류의 칸만 보인다 (data-dtypes). 다른 종류의 장에서는 위의 data-kinds 만 본다
        if (sel.value === "diagram" && dsel) {
          form.querySelectorAll("[data-dtypes]").forEach(function (el) { el.hidden = el.dataset.dtypes.split(" ").indexOf(dsel.value) < 0; });
        }
      };
      sync();
      sel.addEventListener("change", sync);
      if (dsel) dsel.addEventListener("change", sync);
    });
  }
  initSlideForms(document);

  // 리서치 상세: 모두 펼치기/접기, 분야 탭
  document.querySelectorAll(".plan-all").forEach(function (d) { d.hidden = false; }); // 안의 버튼이 스크립트로만 움직인다
  document.querySelectorAll(".toggle-all").forEach(function (box) {
    box.hidden = false;
    box.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      var target = document.getElementById(box.dataset.target);
      if (!b || !target) return;
      target.querySelectorAll("details.trend-card, details.plan-edit").forEach(function (d) { d.open = b.dataset.open === "1"; });
    });
  });
  // 날짜 글: "2026-11-17" -> "11월 17일" (다른 해는 "25.11.17", 앞으로 1년 안이면 연도를 뺌). 서버의 ui.short_date 와 같은 규칙
  function kdateText(text) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec((text || "").trim());
    if (!m) return text;
    var now = new Date(), ahead = +m[1] - now.getFullYear(), day = (+m[2]) + "월 " + (+m[3]) + "일";
    var near = ahead === 0 || (ahead === 1 && +m[2] * 100 + +m[3] < (now.getMonth() + 1) * 100 + now.getDate());
    return near ? day : m[1].slice(2) + "." + (+m[2]) + "." + (+m[3]);
  }
  // 올리기 확인 화면: 고치기를 닫을 때 요약 갱신, 제외 체크에 따라 저장 막대의 건수 갱신
  document.querySelectorAll(".plan-item").forEach(function (card) {
    var edit = card.querySelector("details.plan-edit");
    if (!edit) return;
    var key = card.id.replace(/^item-/, "");
    edit.addEventListener("toggle", function () {
      if (edit.open) return;
      var summary = edit.querySelector("summary"), head = card.querySelector(".plan-title");
      if (summary && head) summary.setAttribute("aria-label", head.textContent.trim() + " 고치기");
      card.querySelectorAll("[data-sum]").forEach(function (el) {
        if (el.dataset.sum === "line") { // 연락처 덧붙이기: 칸 값으로 덧붙일 줄을 다시 만든다
          var val = function (n) { var i = card.querySelector('[name="' + key + "__" + n + '"]'); return i ? i.value.replace(/\s+/g, " ").trim() : ""; };
          var parts = [[val("person"), val("role")].filter(Boolean).join(" "), val("phone"), val("email"), val("address"), val("note")].filter(Boolean);
          if (parts.length) el.textContent = parts.join(" · ") + (el.dataset.suffix ? " (" + el.dataset.suffix : "");
          else if (el.dataset.empty) el.textContent = el.dataset.empty;
          return;
        }
        var input = card.querySelector('[name="' + key + "__" + el.dataset.sum + '"]');
        if (!input) return;
        var text = input.tagName === "SELECT" ? (input.selectedOptions[0] || {}).textContent : input.value;
        if (el.dataset.sum === "date") text = kdateText(text); // 서버와 같은 날짜 모양
        if (text && text.trim()) el.textContent = text.trim();
        else if (el.dataset.empty) el.textContent = el.dataset.empty; // 칸을 비우면 처음 서버가 그린 자리 표시 글로
      });
    });
  });
  var planBar = document.querySelector(".plan-savebar");
  if (planBar) {
    var planForm = planBar.closest("form") || document.getElementById(planBar.dataset.form || "");
    var planCount = function () {
      var total = parseInt(planBar.dataset.total, 10) || 0;
      var skipped = planForm.querySelectorAll(".plan-skip input:checked").length;
      var saved = total - skipped;
      document.querySelectorAll("[data-save-button]").forEach(function (b) { b.textContent = saved + "건 저장하기"; });
      planBar.querySelector("[data-save-count]").textContent = skipped ? saved + "건 저장 · " + skipped + "건 제외" : "";
    };
    var markSkipped = function () {
      planForm.querySelectorAll(".plan-item").forEach(function (card) {
        var box = card.querySelector(".plan-skip input");
        card.classList.toggle("is-skipped", !!(box && box.checked)); // :has 를 못 쓰는 브라우저용 (CSS 는 둘 다 있다)
      });
    };
    planForm.addEventListener("change", function (e) {
      if (e.target.closest && e.target.closest(".plan-skip")) { planCount(); markSkipped(); }
    });
    // 모두 포함 / 모두 제외 (명함 수백 장처럼 항목이 많을 때)
    document.querySelectorAll(".skip-all").forEach(function (box) {
      box.hidden = false;
      box.addEventListener("click", function (e) {
        var b = e.target.closest("button");
        if (!b) return;
        planForm.querySelectorAll(".plan-skip input").forEach(function (c) { c.checked = b.dataset.skip === "1"; });
        planCount();
        markSkipped();
      });
    });
    planCount();
    markSkipped();
  }
  var wrap = document.getElementById("area-tabs");
  if (wrap) {
    var tablist = wrap.querySelector(".tabs");
    var tabs = Array.prototype.slice.call(wrap.querySelectorAll(".tabs a"));
    var panels = Array.prototype.slice.call(wrap.querySelectorAll(".tabpanel"));
    var ids = panels.map(function (p) { return p.id; });
    tablist.setAttribute("role", "tablist");
    tabs.forEach(function (t, i) {
      t.setAttribute("role", "tab");
      t.setAttribute("aria-controls", ids[i]);
      panels[i].setAttribute("role", "tabpanel");
      panels[i].setAttribute("aria-labelledby", t.id);
    });
    var select = function (id, focus) {
      var at = ids.indexOf(id);
      if (at < 0) return;
      tabs.forEach(function (t, i) {
        t.setAttribute("aria-selected", i === at ? "true" : "false");
        t.tabIndex = i === at ? 0 : -1;
        panels[i].hidden = i !== at;
      });
      if (focus) tabs[at].focus();
    };
    tabs.forEach(function (t, i) {
      t.addEventListener("click", function (e) {
        e.preventDefault();
        history.replaceState(null, "", "#" + ids[i]);
        select(ids[i]);
      });
      t.addEventListener("keydown", function (e) {
        var step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (!step) return;
        e.preventDefault();
        var next = (i + step + ids.length) % ids.length;
        history.replaceState(null, "", "#" + ids[next]);
        select(ids[next], true);
      });
    });
    window.addEventListener("hashchange", function () { select(hashId()); });
    select(ids.indexOf(hashId()) >= 0 ? hashId() : ids[0]);
  }
  // 올리기: 끌어다 놓은 파일을 같은 파일 입력칸에 더하고, 고른 파일 목록·개수·합계를 보여 준다. 없어도 파일 선택 버튼으로 올릴 수 있다.
  function sizeText(bytes) {
    if (bytes < 1024 * 1024) return Math.max(1, Math.round(bytes / 1024)) + "KB";
    return (bytes / (1024 * 1024)).toFixed(1) + "MB";
  }
  document.querySelectorAll("[data-dropzone]").forEach(function (zone) {
    var input = zone.querySelector('input[type="file"]');
    if (!input) return;
    var list = zone.querySelector(".dropzone-list");
    var summary = zone.querySelector(".dropzone-summary");
    var warn = zone.querySelector(".dropzone-warn");
    var maxFiles = parseInt(zone.getAttribute("data-max-files"), 10) || 0;
    var maxMb = parseFloat(zone.getAttribute("data-max-mb")) || 0;
    var unread = (zone.getAttribute("data-unread") || "").split(",").filter(Boolean); // 올려도 글을 읽지 못하는 파일 (한글): 올리기 전에 알린다. 막지는 않는다 (보관은 된다)
    var show = function () {
      var files = Array.prototype.slice.call(input.files || []);
      var total = 0;
      var tooBig = [], sealed = [];
      if (list) list.textContent = "";
      files.forEach(function (f, index) {
        total += f.size;
        if (maxMb && f.size > maxMb * 1024 * 1024) tooBig.push(f.name);
        if (unread.some(function (ext) { return f.name.toLowerCase().slice(-ext.length) === ext; })) sealed.push(f.name);
        if (!list) return;
        var li = document.createElement("li");
        li.appendChild(document.createTextNode(f.name + " (" + sizeText(f.size) + ") "));
        var rm = document.createElement("button"); // 골라 둔 파일을 하나씩 뺀다 (붙여넣은 사진을 잘못 넣었을 때도)
        rm.type = "button";
        rm.className = "small dropzone-remove";
        rm.textContent = "빼기";
        rm.setAttribute("aria-label", f.name + " 빼기");
        rm.addEventListener("click", function () { removeAt(index); });
        li.appendChild(rm);
        list.appendChild(li);
      });
      if (summary) {
        summary.hidden = files.length === 0;
        summary.textContent = files.length ? files.length + "개 선택 · 합계 " + sizeText(total) : "";
      }
      var messages = [];
      if (maxFiles && files.length > maxFiles) messages.push("한 번에 최대 " + maxFiles + "개까지 올릴 수 있어요. " + files.length + "개를 골랐으니 " + (files.length - maxFiles) + "개를 빼 주세요.");
      if (tooBig.length) messages.push("파일 하나는 최대 " + maxMb + "MB까지예요. 너무 큰 파일: " + tooBig.join(", "));
      if (sealed.length) messages.push("한글 파일은 보관만 하고 글은 읽지 못해요. PDF로 저장해서 올려 주세요: " + sealed.join(", "));
      if (warn) {
        warn.hidden = messages.length === 0;
        warn.textContent = messages.join(" ");
      }
    };
    // 끌어다 놓은 파일은 이미 고른 파일에 더한다 (이름·크기·수정 시각이 같으면 한 번만)
    var add = function (dropped) {
      var merged;
      try {
        merged = new DataTransfer();
        var seen = {};
        Array.prototype.concat.call(Array.prototype.slice.call(input.files || []), Array.prototype.slice.call(dropped)).forEach(function (f) {
          var key = f.name + "|" + f.size + "|" + f.lastModified;
          if (seen[key]) return;
          seen[key] = true;
          merged.items.add(f);
        });
      } catch (err) {
        input.files = dropped; // DataTransfer 를 쓸 수 없는 브라우저: 놓은 파일로 바꾼다
        show();
        return;
      }
      input.files = merged.files;
      show();
    };
    var removeAt = function (index) {
      try {
        var kept = new DataTransfer();
        Array.prototype.slice.call(input.files || []).forEach(function (f, i) { if (i !== index) kept.items.add(f); });
        input.files = kept.files;
      } catch (err) { input.value = ""; }
      show();
    };
    // 클립보드의 사진(카카오톡 PC 에서 복사한 사진, 화면 캡처 …)을 끌어다 놓은 것과 똑같이 더한다. 글 붙여넣기는 건드리지 않는다.
    var EXT = { "image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/webp": "webp", "image/gif": "gif", "image/bmp": "bmp" };
    var PASTED = "붙여넣은 사진 ";
    var pastedFiles = function (e) {
      var items = (e.clipboardData && e.clipboardData.items) || [];
      var out = [];
      Array.prototype.forEach.call(items, function (it) {
        if (it.kind === "file" && /^image\//.test(it.type)) { var f = it.getAsFile(); if (f) out.push(f); }
      });
      if (!out.length && e.clipboardData && e.clipboardData.files) {
        Array.prototype.forEach.call(e.clipboardData.files, function (f) { if (/^image\//.test(f.type)) out.push(f); });
      }
      return out;
    };
    var editable = function (el) {
      if (!el || !el.closest) return false;
      var t = el.closest("textarea, input, [contenteditable=''], [contenteditable='true']");
      if (!t) return false;
      return t.tagName !== "INPUT" || !/^(file|checkbox|radio|button|submit)$/.test(t.type);
    };
    document.addEventListener("paste", function (e) {
      if (e.__dropzoneHandled) return;
      var other = e.target && e.target.closest ? e.target.closest("[data-dropzone]") : null;
      if (other && other !== zone) return; // 다른 올리기 칸 안에서 붙였다
      if (!other && zone !== document.querySelector("[data-dropzone]")) return; // 칸 밖에서 붙이면 쪽의 첫 칸으로
      var images = pastedFiles(e);
      if (!images.length) return; // 사진이 없으면 (글 붙여넣기 등) 그대로 둔다
      if (editable(e.target) && e.clipboardData.getData("text/plain")) return; // 글 칸에 글과 사진이 함께 오면 글을 붙인다
      e.__dropzoneHandled = true;
      e.preventDefault();
      var used = 0;
      Array.prototype.forEach.call(input.files || [], function (f) {
        var m = f.name.indexOf(PASTED) === 0 ? parseInt(f.name.slice(PASTED.length), 10) : 0;
        if (m > used) used = m;
      });
      var named = images.map(function (f) {
        used += 1;
        var ext = EXT[f.type] || (/\.([a-z0-9]{1,5})$/i.exec(f.name || "") || [0, "png"])[1].toLowerCase();
        try { return new File([f], PASTED + used + "." + ext, { type: f.type, lastModified: f.lastModified || Date.now() }); } catch (err) { return f; }
      });
      add(named);
    });
    var hint = zone.querySelector("[data-dropzone-hint]");
    if (hint) hint.hidden = false;
    input.addEventListener("change", show);
    zone.classList.add("enhanced"); // 파일 입력칸은 감추고 영역 전체(label)를 누르게 한다
    ["dragenter", "dragover"].forEach(function (name) {
      zone.addEventListener(name, function (e) { e.preventDefault(); zone.classList.add("over"); });
    });
    zone.addEventListener("dragleave", function (e) {
      if (!e.relatedTarget || !zone.contains(e.relatedTarget)) zone.classList.remove("over");
    });
    zone.addEventListener("drop", function (e) {
      e.preventDefault();
      zone.classList.remove("over");
      if (e.dataTransfer && e.dataTransfer.files.length) add(e.dataTransfer.files);
    });
    show();
  });

  // 올리기: 글 붙여넣기 글자 수 (없어도 서버가 한도를 확인한다)
  document.querySelectorAll("[data-paste]").forEach(function (box) {
    var ta = box.querySelector("[data-paste-text]");
    var n = box.querySelector("[data-paste-n]");
    var count = box.querySelector("[data-paste-count]");
    var max = parseInt(box.getAttribute("data-paste-max"), 10) || 0;
    if (!ta || !n) return;
    var update = function () {
      var len = ta.value.replace(/\r\n?/g, "\n").length;
      n.textContent = len.toLocaleString("en-US");
      if (count && max) count.classList.toggle("over", len > max);
    };
    ta.addEventListener("input", update);
    update();
  });

  // 파일 고르기 칸: 고른 파일 이름을 보여 준다 (없어도 고르기는 된다)
  document.querySelectorAll("[data-filepick]").forEach(function (box) {
    var input = box.querySelector('input[type="file"]');
    var name = box.querySelector(".filepick-name");
    if (!input || !name) return;
    var first = name.textContent;
    input.addEventListener("change", function () {
      var n = input.files ? input.files.length : 0;
      name.textContent = n === 0 ? first : (n === 1 ? input.files[0].name : input.files[0].name + " 외 " + (n - 1) + "개");
      box.classList.toggle("has-file", n > 0);
    });
  });

  // ---- 사용성 보강 (모두 선택 사항: 스크립트가 없으면 서버가 그린 화면 그대로 쓴다) ----
  var reduceMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  function isComposing(e) { return e.isComposing || e.keyCode === 229; }

  // 결과 알림(.flash): 닫기 링크는 스크립트 없이도 동작한다. 스크립트가 있으면 주소에서 notice 를 지워 새로 고쳐도 다시 나오지 않게 하고,
  // 성공 알림은 잠시 뒤 서서히 사라진다 (움직임을 줄이는 설정이면 사라지지 않고 닫기를 눌러야 한다. 오류·주의 알림은 늘 남는다).
  // 서버가 폼 오류로 다시 그린 화면: 오류가 가리키는 첫 칸으로 초점을 옮긴다 (8차 비평 F16: 초점이 BODY 에 남았다)
  (function () {
    var bad = document.querySelector('main [aria-invalid="true"]');
    if (bad && (!document.activeElement || document.activeElement === document.body)) {
      try { bad.focus({ preventScroll: true }); bad.scrollIntoView({ block: "center" }); } catch (e) { /* 옛 브라우저 */ }
    }
  })();
  // 완료 표시 뒤 스크롤 자리 지키기 (홈 비평 2026-12-04 F4): 보내기 전 자리를 적어 두고, 돌아온 화면에서 그 자리로. 안내가 화면 밖이면 아래에 띄운다
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (f && f.querySelector && f.querySelector("[data-fu-toggle]")) {
      try { sessionStorage.setItem("fu-scroll", JSON.stringify({ path: location.pathname, y: window.scrollY })); } catch (err) { /* 저장 못 해도 동작은 된다 */ }
    }
  });
  (function () {
    var saved = null;
    try { saved = JSON.parse(sessionStorage.getItem("fu-scroll") || "null"); sessionStorage.removeItem("fu-scroll"); } catch (err) { saved = null; }
    var note = document.querySelector(".fu-notice");
    if (!saved || !note || saved.path !== location.pathname) return;
    window.scrollTo(0, saved.y);
    if (note.getBoundingClientRect().bottom < 0) note.classList.add("is-floating");
  })();
  (function () {
    var fu = !document.querySelector("[data-flash]") && document.querySelector(".fu-notice");  // 후속 조치 완료 알림도 초점을 받는다 (7차 비평 F27)
    if (fu && (!document.activeElement || document.activeElement === document.body)) { fu.setAttribute("tabindex", "-1"); try { fu.focus({ preventScroll: true }); } catch (e) { /* 옛 브라우저 */ } }
  })();
  (function () {
    var flash = document.querySelector("[data-flash]");
    if (!flash) return;
    try {
      var u = new URL(location.href);
      if (u.searchParams.has("notice")) {
        u.searchParams.delete("notice");
        history.replaceState(null, "", u.pathname + u.search + u.hash);
      }
    } catch (e) { /* 주소를 못 고쳐도 알림은 보인다 */ }
    var gone = function () {
      if (flash.contains(document.activeElement)) { var m = document.getElementById("main"); if (m) m.focus({ preventScroll: true }); }  // 초점을 잃지 않게
      if (flash.parentNode) flash.parentNode.removeChild(flash);
    };
    var hide = function () {
      if (reduceMotion) { gone(); return; }
      flash.style.height = flash.offsetHeight + "px";  // 높이를 정해 두어야 접히는 전환이 돈다 (7차 비평 F15)
      void flash.offsetHeight;
      flash.classList.add("fading");
      setTimeout(gone, 450);
    };
    // 동작 뒤 다시 그린 화면: 키보드 초점을 쪽 맨 위가 아니라 알림으로 (되돌리기까지 Tab 한 번, 7차 비평 F27). 입력 칸에 이미 초점이 있으면 그대로
    if (!document.activeElement || document.activeElement === document.body) {
      flash.setAttribute("tabindex", "-1");
      try { flash.focus({ preventScroll: true }); } catch (e) { /* 옛 브라우저 */ }
    }
    var x = flash.querySelector(".flash-x");
    if (x) x.addEventListener("click", function (e) { e.preventDefault(); hide(); });
    // 저절로 사라지지 않는다 (2027-01-01, 모양 규칙 7-9 다): 닫거나, 다른 화면으로 가거나, 다음 일을 하면 없어진다
  })();

  // 되돌릴 수 없는 동작의 그 자리 되묻기: "정말 삭제할까요? [삭제] [취소]". 키보드로 쓸 수 있고(처음 초점은 취소, Esc 로 취소) 브라우저 기본 확인창을 쓰지 않는다.
  // 스크립트가 없으면 링크(data-confirm-post)가 서버의 확인 화면으로 가고, 폼(data-confirm)은 바로 보낸다.
  function askInline(trigger, ask, ok, onOk) {
    var row = trigger.closest ? trigger.closest("td.c-act") && trigger.closest("tr") : null; // 목록 줄의 삭제: 확인은 그 줄 밑 한 줄에 놓는다 (좁은 칸에서 글이 눌리지 않게)
    var header = trigger.closest ? trigger.closest(".page-header") : null; // 제목 줄의 삭제: 확인은 제목 줄 밑 따로 선 줄에 놓는다 (제목을 좁히지 않는다)
    if (header ? header.querySelector(":scope > .confirm-inline") : (trigger.nextElementSibling && trigger.nextElementSibling.classList.contains("confirm-inline"))) return;
    var box = document.createElement("span");
    box.className = "confirm-inline";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", ask);
    var q = document.createElement("span");
    q.className = "confirm-q";
    q.textContent = ask;
    var yes = document.createElement("button");
    yes.type = "button";
    yes.className = "small danger";
    yes.textContent = ok;
    var no = document.createElement("button");
    no.type = "button";
    no.className = "small";
    no.textContent = "그만두기";
    box.appendChild(q); box.appendChild(yes); box.appendChild(no);
    trigger.hidden = true;
    var line = null;
    if (row) {
      line = document.createElement("tr");
      line.className = "confirm-row";
      var cell = document.createElement("td");
      cell.colSpan = Array.prototype.filter.call(row.children, function (td) { return td.offsetParent !== null; }).length || 1;  // 보이는 칸만 (휴대폰은 .col-sec 가 숨는다)
      cell.appendChild(box);
      line.appendChild(cell);
      row.parentNode.insertBefore(line, row.nextSibling);
    } else if (header) header.appendChild(box); else trigger.parentNode.insertBefore(box, trigger.nextSibling);
    var close = function () { var out = line || box; if (out.parentNode) out.parentNode.removeChild(out); trigger.hidden = false; trigger.focus(); };
    no.addEventListener("click", close);
    yes.addEventListener("click", function () { yes.disabled = true; onOk(); });
    box.addEventListener("keydown", function (e) { if (e.key === "Escape") { e.preventDefault(); close(); } });
    no.focus();
  }
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[data-confirm-post]");
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    askInline(a, a.dataset.ask || "정말 지울까요?", a.dataset.ok || "지우기", function () {
      if (!a.dispatchEvent(new CustomEvent("confirm-post", { bubbles: true, cancelable: true }))) return; // 화면을 옮기지 않고 스스로 지우는 곳 (팀 대화)
      var f = document.createElement("form");
      f.method = "post";
      f.action = a.dataset.confirmPost;
      f.hidden = true;
      document.body.appendChild(f);
      f.submit();
    });
  });
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("form[data-confirm]") || form.dataset.confirmed === "1") return;
    e.preventDefault();
    var trigger = e.submitter || form.querySelector('button[type="submit"]');
    if (!trigger) return;
    askInline(trigger, form.dataset.confirm, form.dataset.ok || "계속", function () {
      form.dataset.confirmed = "1";
      if (form.dataset.confirmField) { // 서버가 "확인했다"를 알아야 하는 폼: 스크립트가 없으면 칸이 없어 서버가 되묻는다 (업무 보고 요약 다시 쓰기)
        var mark = document.createElement("input");
        mark.type = "hidden"; mark.name = form.dataset.confirmField; mark.value = "1";
        form.appendChild(mark);
      }
      form.submit();
    });
  });

  // 요약 확인 창 (클릭 줄이기 2026-12-21): form[data-summary] 를 보내면 폼 안의 요약 상자(.summary-confirm)를 창으로 띄워 한 번 묻는다.
  // 첫 단추(data-summary 값, 없으면 누른 버튼 글자)는 그대로 보내고, "돌아가서 고치기"는 창만 닫는다. 스크립트가 없으면 바로 보낸다 (화면의 상자가 요약).
  function summaryFields(form, name) { // form="…" 로 폼 밖에 둔 칸(AI 제안함의 줄 체크)도 함께 (form.elements)
    return Array.prototype.filter.call(form.elements, function (f) { return f.name === name; });
  }
  function summaryOnly(el) { // data-count-only="long": 그 표시(data-long="1")가 있는 칸만 센다 (받은 메모의 긴 메모·짧은 메모)
    var only = el.getAttribute("data-count-only");
    return function (f) { return f.checked && (!only || f.getAttribute("data-" + only) === "1"); };
  }
  function summaryCounts(form, root, one) { // one: 줄의 버튼으로 그 한 건만 보낼 때. 고른 것 대신 그 한 건을 센다
    var picked = function (name) { return one ? [one] : summaryFields(form, name); };
    root.querySelectorAll("[data-count-checked]").forEach(function (b) {
      b.textContent = picked(b.getAttribute("data-count-checked")).filter(summaryOnly(b)).length;
    });
    root.querySelectorAll("[data-count-filled]").forEach(function (b) {
      b.textContent = summaryFields(form, b.getAttribute("data-count-filled")).filter(function (f) { return (f.value || "").trim(); }).length;
    });
    root.querySelectorAll("[data-show-checked]").forEach(function (li) {
      li.hidden = !picked(li.getAttribute("data-show-checked")).some(summaryOnly(li));
    });
    root.querySelectorAll("[data-need-checked]").forEach(function (b) { // 셀 것이 0건이면 누를 수 없다
      b.disabled = !summaryFields(form, b.getAttribute("data-need-checked")).some(summaryOnly(b));
    });
  }
  document.querySelectorAll("form[data-summary]").forEach(function (form) {
    var box = form.querySelector("[data-summary-box]");
    if (!box) return;
    var refresh = function () { summaryCounts(form, form); }; // 상자와, 폼의 막대에 있는 건수까지
    refresh();
    document.addEventListener("change", function (e) { if (e.target.form === form) refresh(); });
    document.addEventListener("input", function (e) { if (e.target.form === form) refresh(); });
  });
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.matches || !form.matches("form[data-summary]") || form.dataset.confirmed === "1" || e.defaultPrevented) return;
    var box = form.querySelector("[data-summary-box]");
    if (!box || typeof HTMLDialogElement === "undefined") return;
    e.preventDefault();
    var submitter = e.submitter || form.querySelector('button[type="submit"]');
    if (submitter && submitter.hasAttribute("data-summary-skip")) { form.dataset.confirmed = "1"; send(); return; }
    var dlg = document.createElement("dialog");
    dlg.className = "summary-dialog";
    var inner = box.cloneNode(true);
    inner.removeAttribute("data-summary-box");
    var kind = submitter && submitter.getAttribute("data-summary-one"), one = null; // 한 건만 보내는 버튼 (받은 메모의 짧은 메모): 값은 data-count-only 의 갈래
    if (kind) { one = document.createElement("input"); one.type = "checkbox"; one.checked = true; one.setAttribute("data-" + kind, "1"); }
    summaryCounts(form, inner, one);
    dlg.appendChild(inner);
    var bar = document.createElement("div");
    bar.className = "row summary-actions";
    var yes = document.createElement("button");
    yes.type = "button"; yes.className = "primary";
    yes.textContent = (submitter && submitter.getAttribute("data-summary-ok")) || form.dataset.summary || (submitter ? submitter.textContent.trim() : "저장");
    var no = document.createElement("button");
    no.type = "button"; no.textContent = "돌아가서 고치기";
    bar.appendChild(yes); bar.appendChild(no);
    dlg.appendChild(bar);
    document.body.appendChild(dlg);
    var close = function () { dlg.close(); if (dlg.parentNode) dlg.parentNode.removeChild(dlg); if (submitter) submitter.focus(); };
    no.addEventListener("click", close);
    dlg.addEventListener("cancel", function (ev) { ev.preventDefault(); close(); });
    yes.addEventListener("click", function () { yes.disabled = true; form.dataset.confirmed = "1"; dlg.close(); send(); });
    dlg.showModal();
    yes.focus();
    function send() {
      if (form.requestSubmit) { form.requestSubmit(submitter || undefined); return; }
      if (submitter && submitter.name) { var h = document.createElement("input"); h.type = "hidden"; h.name = submitter.name; h.value = submitter.value; form.appendChild(h); }
      form.submit();
    }
  });
  window.addEventListener("pageshow", function () { document.querySelectorAll("form[data-summary]").forEach(function (f) { delete f.dataset.confirmed; }); });

  // 회의록 확인하기 (2026-12-31): 새 고객 이름을 이어야 그 고객의 니즈를 고를 수 있다 (서버도 고객 없는 니즈는 저장하지 않는다)
  document.addEventListener("change", function (e) {
    if (!e.target.matches || !e.target.matches(".memo-review select[data-need-customer]")) return;
    e.target.form.querySelectorAll("input[data-need-of]").forEach(function (box) {
      if (box.getAttribute("data-need-of") !== e.target.name) return;
      box.disabled = !e.target.value;
      var hint = box.closest("label").querySelector("[data-need-hint]");
      if (hint) hint.hidden = !box.disabled;
    });
  });

  // 받은 메모 (2026-12-31): 줄 펼치기, 고객 이름 확인, 저장 뒤 하던 자리 지키기
  (function () {
    var list = document.querySelector(".memo-list");
    var bulk = document.getElementById("memo-bulk");
    if (!list || !bulk) return;
    var KEY = "memo-keep", restoring = false;
    function here() { // 알림을 뺀 주소: 같은 탭·찾는 말·쪽에서만 되살린다
      var p = new URLSearchParams(location.search);
      return location.pathname + "|" + ["box", "q", "page"].map(function (k) { var v = p.get(k) || ""; return (k === "box" && v === "todo") || (k === "page" && v === "1") ? "" : v; }).join("|");
    }
    function toggle(row, open) {
      var btn = row.querySelector("[data-memo-toggle]");
      if (open) list.querySelectorAll(".memo-row.is-open").forEach(function (o) { if (o !== row) toggle(o, false); }); // 한 번에 하나
      row.classList.toggle("is-open", open);
      if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
      var x = row.querySelector(".memo-x-review");
      if (open && x && window.htmx) window.htmx.trigger(x, "memo-open");
    }
    list.addEventListener("click", function (e) {
      var row = e.target.closest(".memo-row");
      if (!row) return;
      var link = e.target.closest("[data-memo-open]");
      if (link && (e.metaKey || e.ctrlKey || e.shiftKey || !window.htmx)) return; // 새 탭으로 열기는 그대로
      if (link || e.target.closest("[data-memo-toggle]")) { e.preventDefault(); toggle(row, link ? true : !row.classList.contains("is-open")); }
    });
    list.addEventListener("keydown", function (e) {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      var row = list.querySelector(".memo-row.is-open");
      if (!row) return;
      toggle(row, false);
      var btn = row.querySelector("[data-memo-toggle]");
      if (btn) btn.focus();
    });
    function checkCustomer(input) { // 등록된 고객인지 (다른 이름까지, 서버 규칙). 막지 않고 알리기만
      var name = input.value.trim(), warn = document.getElementById(input.getAttribute("aria-describedby"));
      var mark = input.closest(".memo-row").querySelector("[data-memo-new]");  // 접힌 줄의 "새 이름"
      function show(bad) { input.classList.toggle("is-unknown", bad); if (warn) warn.hidden = !bad; if (mark) mark.hidden = !bad; }
      if (!name) { show(false); return; }
      fetch("/memos/customer?name=" + encodeURIComponent(name), { credentials: "same-origin" }).then(function (r) { return r.json(); })
        .then(function (d) { if (input.value.trim() === name) show(d.known === false); }).catch(function () { show(false); });
    }
    function foldedLine(row) { // 접힌 줄의 "고객 · 12월 31일" 을 칸의 값과 맞춘다
      var c = row.querySelector("[data-memo-customer]"), d = row.querySelector("[data-memo-date]");
      var who = row.querySelector("[data-memo-who]"), day = row.querySelector("[data-memo-day]");
      if (c && who) who.textContent = c.value.trim() || (c.placeholder === "AI가 찾아요" ? "고객은 AI가 찾아요" : "고객 없음");
      if (d && day && d.value) day.textContent = kdateText(d.value);
    }
    list.addEventListener("change", function (e) {
      if (e.target.matches("[data-memo-customer]")) checkCustomer(e.target);
      if (e.target.matches(".memo-f")) foldedLine(e.target.closest(".memo-row"));
      if (e.target.matches('input[name="pick"]') && !restoring) { // 하나만 고르면 그 줄이 펴지고, 둘부터는 모두 접고 아래 막대만 보인다
        var on = list.querySelectorAll('input[name="pick"]:checked');
        if (on.length === 1 && e.target.checked) toggle(on[0].closest(".memo-row"), true);
        else if (on.length > 1) list.querySelectorAll(".memo-row.is-open").forEach(function (o) { toggle(o, false); });
      }
    });
    // 한 건을 기록하면 화면을 새로 그린다: 다른 줄에 적던 값·체크와 스크롤 자리를 되살린다
    document.addEventListener("submit", function (e) {
      if (e.target !== bulk || e.defaultPrevented) return;
      var only = e.submitter && (e.submitter.name === "only" || e.submitter.name === "keep") ? e.submitter.value : null;
      var keep = { at: here(), y: window.scrollY, values: {}, picks: [] };
      Array.prototype.forEach.call(bulk.elements, function (f) {
        if (f.name === "pick") { if (f.checked && only !== null && f.value !== only) keep.picks.push(f.value); return; }
        if (!/^(customer|kind|date)_\d+$/.test(f.name)) return;
        var first = f.tagName === "SELECT" ? (Array.prototype.filter.call(f.options, function (o) { return o.defaultSelected; })[0] || {}).value : f.defaultValue;
        if (f.value !== first) keep.values[f.name] = f.value;
      });
      try { sessionStorage.setItem(KEY, JSON.stringify(keep)); } catch (err) { /* 저장하지 못해도 기록은 된다 */ }
    });
    (function () {
      var saved = null;
      try { saved = JSON.parse(sessionStorage.getItem(KEY) || "null"); sessionStorage.removeItem(KEY); } catch (err) { saved = null; }
      if (!saved || saved.at !== here()) return;
      restoring = true;
      Object.keys(saved.values).forEach(function (name) {
        var f = bulk.elements.namedItem(name);
        if (!f || !f.closest) return;
        f.value = saved.values[name];
        f.dispatchEvent(new Event("change", { bubbles: true }));
      });
      list.querySelectorAll('input[name="pick"]').forEach(function (b) { if (saved.picks.indexOf(b.value) >= 0) { b.checked = true; b.dispatchEvent(new Event("change", { bubbles: true })); } });
      restoring = false;
      window.scrollTo(0, saved.y);
    })();
    function openFromAddress() { // "확인하기" 로 오면 그 줄이 펴진 채로
      var target = /^#memo-\d+$/.test(location.hash) && document.querySelector(location.hash);
      if (target && target.classList.contains("memo-row")) toggle(target, true);
    }
    openFromAddress();
    window.addEventListener("hashchange", openFromAddress);
  })();

  // 업무 보고의 "빈 곳 채우기": 주소가 가리키는 칸을 고른 상태로 둔다 (같은 화면이면 누를 때마다)
  (function () {
    if (!document.getElementById("report-do")) return;
    var goBlank = function () {
      var el = /^#[\w-]+$/.test(location.hash) && document.getElementById(location.hash.slice(1));
      if (!el || !/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName) || el.disabled) return;
      el.scrollIntoView({ block: "center" });
      el.focus({ preventScroll: true });
    };
    goBlank();
    document.addEventListener("click", function (e) { if (e.target.closest && e.target.closest("[data-go-blank]")) setTimeout(goBlank, 0); });
  })();

  // 글 칸 높이: 쓰는 만큼 늘어나고 (CSS 의 최대 높이에서 멈추고 그 뒤로는 스크롤), 접힌 칸이 열릴 때·HTMX 로 바뀔 때도 맞춘다
  function fit(t) {
    if (!t || t.tagName !== "TEXTAREA" || !t.offsetParent) return; // 숨겨진 칸은 열릴 때 맞춘다
    t.style.height = "auto";
    t.style.height = t.scrollHeight + 2 + "px";
    t._fitLen = t.value.length;
  }
  function fitAll(root) { (root || document).querySelectorAll("textarea").forEach(fit); }
  // 글자를 칠 때마다 높이를 "auto" 로 접었다 다시 재면 화면 전체 배치를 두 번씩 새로 계산해 긴 화면에서 입력이 굼떴다 (속도 개선 2026-12-10).
  // 글이 늘어날 때는 넘친 만큼만 늘리고(배치 한 번), 줄어들 때(지우기·잘라내기)만 접었다 다시 잰다
  function fitTyping(t) {
    if (!t.offsetParent || t.id === "f-raw_text") return; // 메모 칸은 따로 (화면 높이의 60% 까지)
    if (t._fitLen !== undefined && t.value.length >= t._fitLen) {
      t._fitLen = t.value.length;
      if (t.scrollHeight > t.clientHeight) t.style.height = t.scrollHeight + 2 + "px";
      return;
    }
    fit(t);
  }
  document.addEventListener("input", function (e) { if (e.target.tagName === "TEXTAREA") fitTyping(e.target); });
  document.addEventListener("toggle", function (e) { if (e.target.tagName === "DETAILS") fitAll(e.target); }, true);
  document.body.addEventListener("htmx:afterSwap", function (e) { fitAll(e.target); });
  window.addEventListener("resize", function () { fitAll(); });
  fitAll();

  // 오류 화면의 "뒤로 가기": 브라우저가 폼에 쓰던 내용을 되살린다 (저장하지 않은 409·503 화면)
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-history-back]");
    if (b) { e.preventDefault(); history.back(); }
  });
  // 단추는 JS 가 있을 때만 보인다 (없으면 "브라우저의 뒤로 가기" 안내 글이 대신 보인다: error.html)
  document.querySelectorAll("[data-history-back][hidden]").forEach(function (b) { b.hidden = false; });

  // 제안 대화: 입력칸에서 Ctrl/⌘+Enter 로 보낸다 (Enter 는 줄바꿈. 한글 조합 중에는 가로채지 않는다). 시작 질문 칩은 누르면 바로 보낸다 (칩이 곧 제출 버튼이라 따로 할 일이 없다).
  document.addEventListener("keydown", function (e) {
    var t = e.target;
    if (!t || t.id !== "chat-message" || e.key !== "Enter" || !(e.ctrlKey || e.metaKey) || isComposing(e)) return;
    e.preventDefault();
    var send = t.form && t.form.querySelector('button[type="submit"], button:not([type])');
    if (t.value.trim() && !t.disabled && t.form && !(send && send.disabled)) t.form.requestSubmit(); // 보내기 버튼이 막혀 있으면(AI 꺼짐) 보내지 않는다
  });

  // 팀 대화 (기록 옆 대화, 2026-12-31): 글 보내기·지우기·15초마다 새 글 받기·읽은 곳 적기, 휴대폰은 입구 한 줄을 누르면 화면 전체로.
  // 입력칸은 다시 그리지 않는다 (쓰던 글과 한글 조합이 끊기지 않게): 글 목록 조각만 바꾼다. 스크립트가 없으면 보통 폼과 링크로 동작한다.
  (function () {
    var card = document.getElementById("team-chat");
    if (!card || !window.fetch) return;
    var phone = window.matchMedia("(max-width: 759px)");
    var url = card.getAttribute("data-chat"), team = card.getAttribute("data-team") || "";
    var list = card.querySelector("[data-chat-list]"), form = card.querySelector("[data-chat-form]");
    var entry = document.querySelector("[data-chat-open]"), errorLine = card.querySelector("[data-chat-error]");
    var home = document.createComment("team-chat"), scrollY = 0, readTo = 0, sending = false, stopped = false;
    var here = /^#chat-m-\d+$/.test(location.hash) ? location.hash.slice(1) : ""; // 받은 함에서 온 글: 그 글을 옅은 바탕으로 보여 준다
    var stuck = true; // 맨 아래를 보고 있나 (사람이 위로 올리면 자리를 지킨다)
    var EVERY = 15000, HEAD = { "X-Team-Chat": "1" };

    function isOpen() { return card.classList.contains("is-open"); }
    function isShown() { return !phone.matches || isOpen(); }
    function atBottom() { return list.scrollHeight - list.scrollTop - list.clientHeight < 40; }
    function toBottom() { if (list) { stuck = true; list.scrollTop = list.scrollHeight; } }
    function showHere() { // 주소가 가리키는 글로. 없으면(지워진 글) 맨 아래로
      var m = here && document.getElementById(here);
      if (!m || !list.contains(m)) { here = ""; toBottom(); return; }
      stuck = false;
      m.classList.add("is-here");
      list.scrollTop += m.getBoundingClientRect().top - list.getBoundingClientRect().top - 8;
    }
    function keepBottom() { if (list && stuck && isShown()) toBottom(); } // 글꼴이 늦게 떠서 글이 길어졌거나 칸 높이가 바뀌었을 때: 마지막 줄이 잘리지 않게
    function say(text) { if (errorLine) { errorLine.textContent = text || ""; errorLine.hidden = !text; } }
    function get(more) { return fetch(url + "/list?chat_n=" + (more || list.dataset.n) + "&team=" + team + (more ? "" : "&v=" + list.dataset.v), { headers: HEAD, credentials: "same-origin", cache: "no-store" }); }

    // 받은 조각을 지금 목록에 옮긴다. 대화 조각이 아니면(로그인 화면으로 돌려보내진 때) false
    function put(html, how) {
      var box = document.createElement("template");
      box.innerHTML = html;
      var fresh = box.content.querySelector("[data-chat-list]");
      if (!fresh) return false;
      var stick = how === "bottom" || (how !== "older" && atBottom()), fromEnd = list.scrollHeight - list.scrollTop, top = list.scrollTop;
      var writing = how !== "made" && list.querySelector(".t-task"), post = writing && writing.closest(".t-m").id; // 후속 조치 폼을 쓰는 중에 글을 보내거나 지웠다: 쓰던 폼을 그대로 둔다
      list.innerHTML = fresh.innerHTML;
      if (writing && document.getElementById(post)) document.getElementById(post).querySelector(".t-b").appendChild(writing);
      Object.keys(fresh.dataset).forEach(function (k) { list.dataset[k] = fresh.dataset[k]; });
      if (here && document.getElementById(here)) document.getElementById(here).classList.add("is-here");
      list.scrollTop = stick ? list.scrollHeight : how === "older" ? list.scrollHeight - fromEnd : top; stuck = atBottom(); // 위쪽을 읽는 중이면 자리를 지킨다
      var n = card.querySelector("[data-chat-count]");
      if (n) { n.textContent = list.dataset.count; n.hidden = list.dataset.count === "0"; }
      return true;
    }
    function drawEntry() {
      if (!entry || !list) return;
      var n = entry.querySelector("small"), badge = entry.querySelector(".nav-badge"), line = entry.querySelector(":scope > span");
      if (!n && list.dataset.count !== "0") { n = document.createElement("small"); n.className = "muted"; entry.querySelector("b").appendChild(document.createTextNode(" ")); entry.querySelector("b").insertBefore(n, badge); }
      if (n) n.textContent = list.dataset.count === "0" ? "" : list.dataset.count;
      if (badge && readTo >= Number(list.dataset.last)) badge.remove();
      if (line) line.textContent = list.dataset.latest || "첫 글을 남겨 보세요";
    }
    function read() { // PC 는 상세를 열 때, 휴대폰은 대화를 펼칠 때 그때까지의 글을 읽은 것으로
      var last = list ? Number(list.dataset.last) : 0;
      if (!last || last <= readTo || document.hidden || !isShown()) return;
      readTo = last;
      fetch(url + "/read", { method: "POST", headers: HEAD, credentials: "same-origin", body: new URLSearchParams({ last: String(last) }) })
        .then(function (r) { if (!r.ok) readTo = 0; }, function () { readTo = 0; });
    }
    function refresh(more, how) {
      if (!list || stopped) return Promise.resolve();
      return get(more).then(function (r) {
        if (r.status === 204) { read(); return; }
        if (r.status === 409) { stopped = true; return r.text().then(say); }
        if (r.status === 404) { stopped = true; return; }
        if (r.ok) return r.text().then(function (html) { if (put(html, how)) read(); else stopped = true; });
      }).catch(function () { /* 잠깐 끊긴 것: 다음 차례에 다시 받는다 */ });
    }
    function tick() { // 창이 가려졌거나, 글 메뉴·되묻기가 열려 있거나, 보내는 중이면 쉰다
      if (document.hidden || !isShown() || sending || !list || list.querySelector("details[open], .confirm-inline, .t-task")) return;
      refresh();
    }

    if (list) {
      if (isShown()) showHere(); // 휴대폰은 펼칠 때 (open)
      if (list.querySelector(".t-task")) { stuck = false; list.querySelector(".t-task").scrollIntoView({ block: "nearest" }); } // 폼을 펼친 채 열린 화면
      read();
      list.addEventListener("scroll", function () { stuck = atBottom(); }, { passive: true });
      if (document.fonts && document.fonts.ready) document.fonts.ready.then(keepBottom);
      window.addEventListener("load", keepBottom);
      window.addEventListener("resize", keepBottom);
      window.setInterval(tick, EVERY);
      document.addEventListener("visibilitychange", function () { if (!document.hidden) { read(); tick(); } });
      list.addEventListener("click", function (e) {
        var older = e.target.closest && e.target.closest("[data-chat-older]");
        if (!older || e.metaKey || e.ctrlKey || e.shiftKey) return;
        e.preventDefault();
        refresh(older.getAttribute("data-chat-older"), "older");
      });
      // 업무로 바꾸기: 글 아래에 폼을 펼친다. 쓰는 동안에는 새 글을 받지 않는다 (tick)
      list.addEventListener("click", function (e) {
        var ask = e.target.closest && e.target.closest("[data-chat-task]"), no = e.target.closest && e.target.closest("[data-chat-task-close]");
        if (e.metaKey || e.ctrlKey || e.shiftKey || !(ask || no)) return;
        e.preventDefault();
        var old = list.querySelector(".t-task");
        if (no) { var home2 = old && old.closest(".t-m").querySelector(".t-more > summary"); if (old) old.remove(); if (home2) home2.focus(); return; }
        var post = ask.closest(".t-m"), menu = ask.closest("details");
        fetch(ask.href, { headers: HEAD, credentials: "same-origin", cache: "no-store" }).then(function (r) {
          if (r.status === 409 || r.status === 404) return refresh(list.dataset.n, "keep"); // 그 사이 다른 사람이 만들었거나 글이 지워졌다
          if (!r.ok) throw new Error();
          return r.text().then(function (html) {
            var box = document.createElement("template");
            box.innerHTML = html;
            var made = box.content.querySelector(".t-task");
            if (!made) throw new Error();
            if (menu) menu.open = false;
            if (list.querySelector(".t-task")) list.querySelector(".t-task").remove();
            post.querySelector(".t-b").appendChild(made);
            stuck = false;
            made.scrollIntoView({ block: "nearest" });
            made.querySelector("textarea").focus({ preventScroll: true });
          });
        }).catch(function () { say("폼을 열지 못했어요. 잠시 뒤 다시 해 주세요."); });
      });
      list.addEventListener("submit", function (e) {
        var f = e.target.closest && e.target.closest("[data-chat-task-form]");
        if (!f) return;
        e.preventDefault();
        var err = f.querySelector("[data-chat-task-error]"), go = f.querySelector('button[type="submit"]'), task = f.querySelector('[name="task"]');
        function tell(text) { err.textContent = text; err.hidden = !text; task.toggleAttribute("aria-invalid", !!text); }
        if (go.disabled) return;
        if (!task.value.trim()) { tell("할 일을 적어 주세요."); task.focus(); return; }
        go.disabled = true; tell("");
        fetch(f.action + "?chat_n=" + list.dataset.n, { method: "POST", headers: HEAD, credentials: "same-origin", body: new URLSearchParams(new FormData(f)) }).then(function (r) {
          return r.text().then(function (html) {
            if (r.ok && put(html, "made")) { say(""); return; }
            tell(/^text\/plain/.test(r.headers.get("Content-Type") || "") ? html : "만들지 못했어요. 잠시 뒤 다시 해 주세요.");
          });
        }).catch(function () { tell("만들지 못했어요. 연결을 확인하고 다시 해 주세요."); }).then(function () { go.disabled = false; });
      });
      list.addEventListener("confirm-post", function (e) { // 내 글 지우기: 화면을 옮기지 않고 그 자리에서
        e.preventDefault();
        fetch(e.target.dataset.confirmPost, { method: "POST", headers: HEAD, credentials: "same-origin" }).then(function (r) {
          if (!r.ok && r.status !== 404) throw new Error();
          say("");
          return refresh(list.dataset.n, "keep");
        }).catch(function () { say("글을 지우지 못했어요. 잠시 뒤 다시 해 주세요."); refresh(list.dataset.n, "keep"); });
      });
    }
    if (form) {
      var area = form.querySelector("textarea"), button = form.querySelector('button[type="submit"]');
      // @부르기: 사람의 번호를 보낸다 (서버는 번호만 받는다). 고른 뒤 글에서 이름을 지우면 부르지 않는다. 목록에서 고르지 않고 직접 친 이름도 그 이름이 한 사람이면 고른 것과 같게 본다
      var atList = form.querySelector("[data-chat-at]"), atOpen = form.querySelector("[data-chat-at-open]"), picked = {}, at = -1;
      var people = atList ? Array.prototype.slice.call(atList.children) : [];
      function callTyped(text) { // 직접 친 "@이름"을 고른 것으로 바꾸고, 부르지 못하는 이름이 있으면 보낸 뒤에 보일 말을 돌려준다 (우리 팀에 없거나, 이름이 같은 사람이 둘인데 고르지 않았다)
        var said = "";
        text.replace(/(^|\s)@([^\s@]+)/g, function (_all, _gap, w) {
          var hit = people.filter(function (p) { return w.indexOf(p.dataset.name) === 0; }), size = Math.max.apply(null, hit.map(function (p) { return p.dataset.name.length; }));
          hit = hit.filter(function (p) { return p.dataset.name.length === size; }); // 긴 이름부터: "@김가람님"을 "김가"로 읽지 않는다
          if (hit.some(function (p) { return picked[p.dataset.id]; })) return;
          if (hit.length === 1) picked[hit[0].dataset.id] = "@" + hit[0].dataset.name;
          else if (!said) said = "글은 보냈어요. " + (hit.length ? "이름이 같은 사람이 있어 부르지 못했으니 목록에서 골라 주세요: @" + hit[0].dataset.name : "우리 팀 목록에 없는 이름이라 부르지 못했어요: @" + w);
        });
        return said;
      }
      function shownPeople() { return people.filter(function (p) { return !p.hidden; }); }
      function mark(i) {
        var s = shownPeople();
        at = s.length ? (i + s.length) % s.length : -1;
        people.forEach(function (p) { p.setAttribute("aria-selected", "false"); });
        if (at >= 0) { s[at].setAttribute("aria-selected", "true"); s[at].scrollIntoView({ block: "nearest" }); area.setAttribute("aria-activedescendant", s[at].id); } else area.removeAttribute("aria-activedescendant");
      }
      function closeAt() { if (atList) { atList.hidden = true; area.setAttribute("aria-expanded", "false"); area.removeAttribute("aria-activedescendant"); } }
      function word() { return /(^|\s)@([^\s@]*)$/.exec(area.value.slice(0, area.selectionStart)); } // 지금 치고 있는 "@이름"
      function drawAt() {
        var w = word();
        if (!w) { closeAt(); return; }
        var q = w[2].toLowerCase();
        people.forEach(function (p) { p.hidden = p.textContent.toLowerCase().indexOf(q) < 0; });
        if (!shownPeople().length) { closeAt(); return; }
        atList.hidden = false;
        area.setAttribute("aria-expanded", "true");
        mark(0);
      }
      function pick(p) {
        var w = word(), end = area.selectionStart, from = w ? end - w[2].length - 1 : end, name = "@" + p.dataset.name;
        area.setRangeText(name + " ", from, end, "end");
        picked[p.dataset.id] = name;
        closeAt();
        area.focus();
        area.dispatchEvent(new Event("input", { bubbles: true }));
      }
      if (atList) {
        area.setAttribute("aria-controls", atList.id); area.setAttribute("aria-expanded", "false"); area.setAttribute("aria-autocomplete", "list");
        atOpen.hidden = false;
        atOpen.addEventListener("click", function () {
          area.focus();
          if (!word()) {
            var before = area.value.slice(0, area.selectionStart);
            area.setRangeText((before && !/\s$/.test(before) ? " " : "") + "@", area.selectionStart, area.selectionEnd, "end");
            area.dispatchEvent(new Event("input", { bubbles: true }));
          } else drawAt();
        });
        area.addEventListener("input", drawAt);
        area.addEventListener("blur", function () { window.setTimeout(function () { if (document.activeElement !== area) closeAt(); }, 150); });
        atList.addEventListener("mousedown", function (e) { e.preventDefault(); }); // 누르는 동안 입력칸이 초점을 잃지 않게
        atList.addEventListener("click", function (e) { var p = e.target.closest("[data-id]"); if (p) pick(p); });
        area.addEventListener("keydown", function (e) {
          if (atList.hidden || isComposing(e)) return;
          if (e.key === "ArrowDown" || e.key === "ArrowUp") mark(at + (e.key === "ArrowDown" ? 1 : -1));
          else if ((e.key === "Enter" || e.key === "Tab") && !e.shiftKey && at >= 0) pick(shownPeople()[at]);
          else if (e.key === "Escape") closeAt();
          else return;
          e.preventDefault();
        });
      }
      area.addEventListener("keydown", function (e) { // PC 는 Enter 로 보내고 Shift+Enter 로 줄을 바꾼다. 한글 조합 중 Enter 와 휴대폰은 그대로
        if (e.defaultPrevented || e.key !== "Enter" || e.shiftKey || e.altKey || e.repeat || phone.matches || isComposing(e)) return;
        e.preventDefault();
        form.requestSubmit();
      });
      form.addEventListener("submit", function (e) {
        e.preventDefault();
        var sent = area.value;
        if (sending) return;
        if (!sent.trim()) { area.focus(); return; }
        sending = true; button.disabled = true; say(""); closeAt();
        var body = new URLSearchParams(new FormData(form));
        var missed = callTyped(sent);
        Object.keys(picked).forEach(function (id) { if (sent.indexOf(picked[id]) >= 0) body.append("to", id); });
        fetch(url + "?chat_n=" + list.dataset.n, { method: "POST", headers: HEAD, credentials: "same-origin", body: body }).then(function (r) {
          return r.text().then(function (html) {
            if (!r.ok) { say(/^text\/plain/.test(r.headers.get("Content-Type") || "") ? html : "보내지 못했어요. 쓴 글은 그대로 있으니 잠시 뒤 다시 보내 주세요."); return; }
            if (!put(html, "bottom")) { say("로그인이 끝났어요. 쓴 글을 복사해 둔 뒤 화면을 새로 고쳐 주세요."); return; }
            form.querySelector('[name="_tok"]').value = list.dataset.tok; // 다음 글은 새 폼 표로 (같은 말을 또 보내도 새 글)
            area.value = area.value.indexOf(sent) === 0 ? area.value.slice(sent.length) : area.value; // 보내는 사이 더 쓴 글은 남긴다
            say(missed);
            Object.keys(picked).forEach(function (id) { if (area.value.indexOf(picked[id]) < 0) delete picked[id]; });
            area.dispatchEvent(new Event("input", { bubbles: true }));
            read();
          });
        }).catch(function () {
          say("보내지 못했어요. 쓴 글은 그대로 있으니 연결을 확인하고 다시 보내 주세요."); // 저장된 뒤 끊겼어도 같은 폼 표라 글은 하나다
        }).then(function () { sending = false; button.disabled = false; });
      });
    }

    // 휴대폰: 대화 칸을 body 로 옮겨 화면 전체로 연다 (.page 는 컨테이너라 그 안의 고정 자리가 화면 기준이 아닐 수 있다)
    function others(on) { document.querySelectorAll("body > .side, body > .main").forEach(function (el) { el.inert = on; }); }
    function size() { // 자판이 올라오면 보이는 높이에 맞춘다
      var v = window.visualViewport;
      if (v) { card.style.top = isOpen() ? v.offsetTop + "px" : ""; card.style.height = isOpen() ? v.height + "px" : ""; keepBottom(); }
    }
    function open(push) {
      if (isOpen()) return;
      scrollY = window.scrollY;
      card.parentNode.insertBefore(home, card);
      document.body.appendChild(card);
      card.classList.add("is-open");
      card.setAttribute("role", "dialog"); card.setAttribute("aria-modal", "true");
      document.body.classList.add("chat-open");
      others(true); size();
      if (push) history.pushState({ teamChat: 1 }, "", "#team-chat");
      card.querySelector("[data-chat-back]").focus({ preventScroll: true });
      if (list) { showHere(); read(); tick(); }
    }
    function close() {
      if (!isOpen()) return;
      here = ""; drawEntry();
      card.classList.remove("is-open");
      card.removeAttribute("role"); card.removeAttribute("aria-modal");
      document.body.classList.remove("chat-open");
      others(false); size();
      home.parentNode.insertBefore(card, home); home.remove();
      window.scrollTo(0, scrollY);
      if (entry) entry.focus({ preventScroll: true });
    }
    if (entry) entry.addEventListener("click", function (e) { if (phone.matches) { e.preventDefault(); open(true); } });
    card.querySelector("[data-chat-back]").addEventListener("click", function () { history.back(); });
    card.addEventListener("keydown", function (e) { if (e.key === "Escape" && isOpen() && !e.defaultPrevented && !isComposing(e)) history.back(); });
    window.addEventListener("popstate", function (e) { if (e.state && e.state.teamChat && phone.matches) open(false); else close(); });
    var wide = function () { if (!phone.matches && isOpen()) history.back(); };
    if (phone.addEventListener) phone.addEventListener("change", wide);
    if (window.visualViewport) { window.visualViewport.addEventListener("resize", size); window.visualViewport.addEventListener("scroll", size); }
    if (phone.matches && (location.hash === "#team-chat" || (here && list && list.querySelector("#" + here)))) { // 이 주소로 바로 왔다: 뒤로 가면 기록 화면이 되게 한 칸을 먼저 둔다
      history.replaceState(null, "", location.pathname + location.search);
      open(true);
    }
  })();

  // 목록 표: 줄의 빈 곳을 눌러도 제목 링크로 간다 (링크·버튼·입력칸을 누른 것과 글자를 끌어 고른 것은 그대로). 키보드는 제목 링크를 쓴다.
  document.querySelectorAll("table.list-table").forEach(function (t) { if (t.querySelector("a.row-title")) t.classList.add("row-click"); });
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var tr = e.target.closest && e.target.closest("table.row-click tbody tr");
    if (!tr || e.target.closest("a, button, input, select, textarea, label, summary, details")) return;
    var link = tr.querySelector("a.row-title");
    if (!link || (window.getSelection && String(window.getSelection()).length)) return;
    link.click();
  });

  // 저장하지 않은 변경 지킴이: 폼 칸을 고친 채 다른 곳으로 가려 하면 브라우저가 한 번 묻는다 (저장 버튼으로 보낼 때·검색용 GET 폼은 제외)
  (function () {
    var forms = Array.prototype.slice.call(document.querySelectorAll("form.form-page"));
    var plan = document.querySelector(".plan-savebar");
    var planOwner = plan && (plan.closest("form") || document.getElementById(plan.dataset.form || ""));
    if (planOwner) forms.push(planOwner);
    forms = forms.filter(function (f) { return f.method !== "get"; });
    if (!forms.length) return;
    var snap = function (f) {
      var parts = [];
      new FormData(f).forEach(function (v, k) { parts.push(k + "=" + (typeof v === "string" ? v : "file:" + v.name + ":" + v.size)); });
      return parts.join("&");
    };
    var base = forms.map(snap);
    var submitting = false;
    forms.forEach(function (f) { f.addEventListener("submit", function () { submitting = true; }); });
    document.querySelectorAll("[data-keep-go]").forEach(function (a) { a.addEventListener("click", function () { submitting = true; }); }); // 적은 값을 기억하고 가는 링크는 묻지 않는다 (아래 data-keep-form)
    window.addEventListener("pageshow", function () { submitting = false; });
    window.addEventListener("beforeunload", function (e) {
      if (submitting || !forms.some(function (f, i) { return snap(f) !== base[i]; })) return;
      e.preventDefault();
      e.returnValue = "";
    });
  })();

  // 같은 폼을 두 번 보내지 않게: 제출을 시작하면 그 폼의 제출 버튼을 잠근다 (연타·더블클릭). 뒤로 가기로 돌아오면(pageshow) 다시 풀린다.
  // 버튼 값(이름·값)은 제출 때 이미 모였으므로 한 박자 뒤에 잠근다. 서버도 한 번 쓰는 폼 표로 중복을 막는다 (JS 없이도 동작).
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form || !form.matches || e.defaultPrevented || (form.method || "").toLowerCase() !== "post") return;
    if (form.hasAttribute("hx-post") || form.hasAttribute("data-ajax-check") || form.target === "_blank") return;
    var buttons = Array.prototype.slice.call(form.querySelectorAll('button[type="submit"], button:not([type]), input[type="submit"]'));
    if (e.submitter && buttons.indexOf(e.submitter) < 0) buttons.push(e.submitter);
    window.setTimeout(function () {
      buttons.forEach(function (b) {
        if (b.disabled) return;
        b.disabled = true; b.setAttribute("data-busy", "1");
        var label = b.getAttribute("data-busy-label"); // 오래 걸리는 동작(AI·PPT 만들기)은 글자도 "만드는 중…" 으로
        if (label) { b.setAttribute("data-orig-label", b.textContent); b.textContent = label; }
      });
    }, 0);
  });
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("[data-busy]").forEach(function (b) {
      b.disabled = false; b.removeAttribute("data-busy");
      if (b.hasAttribute("data-orig-label")) { b.textContent = b.getAttribute("data-orig-label"); b.removeAttribute("data-orig-label"); }
    });
  });

  // AI 초안의 고객 줄: 맨 위 "처음 보는 고객" 에서 고른 것과 이 줄에서 고른 것을 한 줄로 말한다. 고르기를 바꾸면 글도 바뀐다 (처음 글은 서버가 쓴다: _draft_parts.html)
  document.querySelectorAll("[data-ask-line]").forEach(function (line) {
    var form = line.closest("form"), row = line.closest("details");
    if (!form || !row) return;
    var asks = form.querySelectorAll('select[name^="cust_pick_"]');
    var draw = function () {
      var names = [], made = [];
      var put = function (list, text) { if (text && list.indexOf(text) < 0) list.push(text); };
      row.querySelectorAll('input[name="customer_ids"]:checked').forEach(function (c) { put(names, c.parentNode.querySelector(".pname").textContent.trim()); });
      asks.forEach(function (sel) {
        if (!sel.value) return;
        if (sel.value === "new") { put(made, form.querySelector('[name="' + sel.name.replace("pick", "name") + '"]').value); return; }
        var same = row.querySelector('input[name="customer_ids"][value="' + sel.value + '"]');
        put(names, (same ? same.parentNode.querySelector(".pname") : sel.options[sel.selectedIndex]).textContent.trim());
      });
      if (made.length) names.push("새 고객 " + made.join(", ") + " · 저장하면 만들어요");
      line.textContent = names.join(", ") || "안 골랐어요";
      line.classList.toggle("muted", !names.length);
    };
    // 새 고객이 미리 골라져 있었으면(cust_auto "1") 이 줄에서 있는 고객을 고를 때 그쪽을 따른다: 새로 만들지 않는다. 모두 풀면 위의 답으로 돌아간다. 나중에 고른 쪽이 이긴다 (서버도 같은 규칙: customer_links.answers)
    var sole = asks.length === 1 ? asks[0] : null, auto = sole && form.querySelector('[name="' + sole.name.replace("pick", "auto") + '"]');
    var follow = auto && auto.value === "1", said = sole && sole.value, first = auto && auto.value;
    asks.forEach(function (sel) { sel.addEventListener("change", function () { if (follow) { auto.value = first = ""; said = sole.value; } draw(); }); });
    row.addEventListener("change", function () {
      if (follow) {
        var on = row.querySelectorAll('input[name="customer_ids"]:checked');
        sole.value = !on.length ? said : on.length === 1 ? on[0].value : "";
        auto.value = on.length ? "1" : first;
      }
      draw();
    });
    draw();
  });

  // 만들기 화면의 고객 칸: 고르기와 "+ 고객 만들기"의 이름 중 하나만 남긴다 (스크립트가 없으면 서버가 묻는다: app/new_customer.py)
  document.querySelectorAll("[data-new-customer]").forEach(function (box) {
    var sel = box.querySelector("select"), name = box.querySelector('input[name="new_customer"]'), kept = "";
    if (!sel || !name) return;
    var isNew = function () { return /(^|:)new$/.test(sel.value); };
    name.addEventListener("input", function () {
      if (!name.value.trim()) return;
      if (isNew()) { sel.options[sel.selectedIndex].textContent = "새 고객으로 만들기: " + name.value.trim(); return; } // 고친 이름을 고르기 칸도 말한다
      var made = Array.prototype.filter.call(sel.options, function (o) { return /(^|:)new$/.test(o.value); })[0];
      if (sel.value === "" && !made) return;
      sel.value = made ? made.value : "";
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    });
    sel.addEventListener("change", function () {
      if (isNew()) { if (!name.value) name.value = kept; if (!name.value) box.querySelector("details").open = true; }
      else if (sel.value && name.value) { kept = name.value; name.value = ""; }
    });
  });

  // 이 창에 기억해 둔 글(만들던 폼, 받은 메모의 적던 값)은 로그아웃하면 지운다. 로그인 화면에서도 지운다: 시간이 지나 풀렸거나 다른 창에서 로그아웃한 뒤에도 다음 사람에게 남지 않게
  function forgetTyped() { try { sessionStorage.clear(); } catch (e) { /* 저장소를 못 쓰면 남은 것도 없다 */ } }
  document.querySelectorAll('form[action="/logout"]').forEach(function (f) { f.addEventListener("submit", forgetTyped); });
  if (document.querySelector('form[action="/login"]')) forgetTyped();

  // 만들던 폼을 두고 다른 것을 먼저 만들러 갈 때 (제안 만들기의 "솔루션 먼저 만들기"): 고르고 적은 값을 이 창에만 기억했다가, 같은 화면으로 돌아오면 한 번 되살린다.
  // 30분이 지났거나 다른 고객으로 열었으면 버린다. 스크립트가 없으면 기억하지 않을 뿐 만들기는 그대로다
  document.querySelectorAll("form[data-keep-form]").forEach(function (form) {
    var KEY = "keep-form-" + form.getAttribute("data-keep-form"), go = form.querySelector("[data-keep-go]");
    var fields = function () { return Array.prototype.filter.call(form.elements, function (f) { return f.name && f.type !== "hidden" && !/^(submit|button|file|password)$/.test(f.type); }); };
    if (go) {
      go.addEventListener("click", function () {
        var values = fields().filter(function (f) { return f.type === "checkbox" || f.type === "radio" ? f.checked : f.value; }).map(function (f) { return [f.name, f.value]; });
        try { if (values.length) sessionStorage.setItem(KEY, JSON.stringify({ at: Date.now(), values: values })); } catch (e) { /* 기억은 선택 사항 */ }
      });
      return; // 아직 만들지 못하는 화면에서는 되살리지 않는다: 만들고 돌아온 화면의 몫이다
    }
    var saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(KEY) || "null"); sessionStorage.removeItem(KEY); } catch (e) { saved = null; }
    if (!saved || !saved.values || Date.now() - saved.at > 30 * 60 * 1000) return;
    var kept = {}, given = fields().filter(function (f) { return !/^(checkbox|radio)$/.test(f.type) && f.value; }), cust = form.elements.namedItem("customer_id");
    saved.values.forEach(function (v) { (kept[v[0]] = kept[v[0]] || []).push(v[1]); });
    if (cust && cust.value && kept.customer_id && cust.value !== kept.customer_id[0]) return;
    fields().sort(function (a, b) { return (b.name === "customer_id") - (a.name === "customer_id"); }).forEach(function (f) { // 고객이 먼저: 고객을 바꾸면 영업기회 칸이 다시 채워진다
      var want = kept[f.name];
      if (!want || given.indexOf(f) >= 0) return; // 지금 화면이 이미 채운 칸(방금 만든 솔루션)은 그대로
      if (f.type === "checkbox" || f.type === "radio") { if (want.indexOf(f.value) < 0 || f.checked) return; f.checked = true; }
      else { f.value = want[0]; if (f.tagName === "SELECT" && f.selectedIndex < 0) { f.value = ""; return; } }
      var fold = f.closest("details.known, details.add-fold, details.form-more");
      if (fold) fold.open = true;
      f.dispatchEvent(new Event("input", { bubbles: true }));
      f.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  // 제안 만들기: 고객을 바꾸면 영업기회 칸을 그 고객의 것으로 바꾼다 (처음 것은 서버가 그린다. 스크립트가 없으면 "불러오기" 버튼)
  document.querySelectorAll("select[data-of-customer]").forEach(function (sel) {
    var cust = document.getElementById(sel.getAttribute("data-of-customer")), src = document.getElementById("opps-by-customer"), byCust = {};
    if (!cust || !src) return;
    try { byCust = JSON.parse(src.textContent) || {}; } catch (e) { return; }
    var row = sel.closest("[data-hide-empty]"), line = sel.closest("details"), head = line && line.querySelector("summary"), fresh = sel.options[sel.options.length - 1].textContent, tip = document.getElementById("h-customer_id");
    var fill = function () { // 없으면 줄을 감추고, 하나면 미리 골라 글로 보이고, 둘 이상이면 펴서 꼭 고르게 한다
      var list = byCust[cust.value] || [], one = list.length === 1;
      while (sel.options.length) sel.remove(0);
      if (!one) sel.add(new Option("영업기회를 골라 주세요", ""));
      list.forEach(function (o) { sel.add(new Option(o[1], o[0], one, one)); });
      if (list.length) sel.add(new Option(fresh, "new"));
      sel.dispatchEvent(new Event("change", { bubbles: true }));
      if (row) row.hidden = !list.length; // 고를 것이 없으면 칸도 감춘다
      if (head) { head.querySelector(".known-v").textContent = one ? list[0][2] : ""; line.open = !one; }
      if (tip) tip.hidden = !!cust.value; // "고르면 이어 드려요" 는 고르기 전에만
    };
    cust.addEventListener("change", fill);
    var drawn = Array.prototype.filter.call(cust.options, function (o) { return o.defaultSelected; })[0];
    if (cust.value !== (drawn ? drawn.value : "")) fill(); // 뒤로 가기로 브라우저가 고객을 되살렸다
  });

  // "나중에 채워도 돼요" 접힘: 안의 값을 고치면 접힌 줄이 옛 값을 말하지 않게 채운 칸을 다시 센다. 접힌 칸의 값이 틀려 브라우저가 저장을 막으면 펴서 그 칸을 보인다
  document.querySelectorAll("details.form-more").forEach(function (box) {
    var line = box.querySelector("summary .muted"), names = line && !line.classList.contains("more-filled") ? line.textContent : "";
    box.addEventListener("change", function () {
      if (!line) return;
      var n = Array.prototype.filter.call(box.querySelectorAll(".fld, fieldset.picker"), function (cell) {
        return Array.prototype.some.call(cell.querySelectorAll("input[name], select, textarea"), function (el) {
          if (el.type === "hidden") return false;
          if (el.type === "checkbox" || el.type === "radio") return el.checked;
          return el.tagName === "SELECT" ? el.selectedIndex > 0 : !!el.value.trim();
        });
      }).length;
      line.textContent = n ? "채운 칸 " + n + "개" : (names || "채운 칸이 없어요");
    });
  });
  // 이미 아는 값 줄(고객·담당·날짜): "바꾸기" 를 누르면 그 칸으로 바로 간다. 칸의 값이 글과 달라지면(뒤로 가기로 되살린 값, 다른 칸을 따라 바뀐 값) 칸을 펴서 보인다
  document.querySelectorAll("details[data-known]").forEach(function (row) {
    var el = row.querySelector("select, input:not([type=hidden]), textarea");
    if (!el) return;
    var same = function () { return el.type === "checkbox" ? el.checked === el.defaultChecked : el.tagName === "SELECT" ? !el.options.length || !!(el.options[el.selectedIndex] || {}).defaultSelected || (el.selectedIndex === 0 && !el.querySelector("option[selected]")) : el.value === el.defaultValue; };
    if (!same()) row.open = true;
    el.addEventListener("change", function () { row.open = true; });
    row.addEventListener("toggle", function () { if (row.open && document.activeElement && row.contains(document.activeElement)) el.focus(); });
  });
  // 올해가 아닌 결재일이면 어느 해 실적인지 그 칸 밑에서 말한다
  document.querySelectorAll("[data-year-of]").forEach(function (say) {
    var day = document.getElementById(say.getAttribute("data-year-of"));
    if (!day) return;
    function draw() {
      var year = day.value.slice(0, 4), other = /^[12]\d{3}$/.test(year) && year !== say.getAttribute("data-year");
      say.textContent = other ? year + "년 실적이에요." : "";
      say.hidden = !other;
    }
    day.addEventListener("input", draw);
    day.addEventListener("change", draw);
    draw();
  });
  document.addEventListener("invalid", function (e) {
    for (var d = e.target.closest && e.target.closest("details:not([open])"); d; d = d.parentElement && d.parentElement.closest("details:not([open])")) d.open = true;
  }, true);

  // 제안 만들기: 사업방식 칸을 직접 고치지 않았으면 고른 영업기회·BM 의 사업방식으로 미리 체크한다 (서버도 같은 규칙으로 정한다)
  var btBox = document.querySelector("[data-bt-picker]");
  var btData = document.getElementById("bt-defaults");
  var btAuto = document.querySelector("[data-bt-auto]");
  if (btBox && btData && btAuto) {
    var btDefs = {};
    try { btDefs = JSON.parse(btData.textContent) || {}; } catch (e) { /* 자료가 없으면 아무것도 하지 않는다 */ }
    var btBoxes = btBox.querySelectorAll('input[type="checkbox"]');
    var btVal = function (name) { var el = document.querySelector('select[name="' + name + '"]'); return el ? el.value : ""; };
    var btSync = function () {
      if (btAuto.value !== "1") return;
      var kind = document.querySelector('input[name="target_kind"]:checked');
      var codes = [];
      if (kind && kind.value === "group") {
        var gb = (btDefs.bms || {})[btVal("bm_id")];
        if (gb) codes = [gb];
      } else {
        var opp = (btDefs.opportunities || {})[btVal("opportunity_id")];
        if (opp && opp.types && opp.types.length) codes = opp.types;
        else {
          var bmId = opp ? opp.bm : ((btDefs.projects || {})[btVal("project_id")] || "");
          var one = (btDefs.bms || {})[bmId];
          if (one) codes = [one];
        }
      }
      btBoxes.forEach(function (b) { b.checked = codes.indexOf(b.value) >= 0; });
    };
    btBoxes.forEach(function (b) { b.addEventListener("change", function () { btAuto.value = "0"; }); });
    ["opportunity_id", "project_id", "bm_id"].forEach(function (n) {
      var el = document.querySelector('select[name="' + n + '"]');
      if (el) el.addEventListener("change", btSync);
    });
    document.querySelectorAll('input[name="target_kind"]').forEach(function (r) { r.addEventListener("change", btSync); });
  }

  // 글 복사 단추 (베타 AM, 구성안 내보내기): JS 가 있을 때만 보인다. 없으면 글 칸에서 직접 고르거나 파일로 받는다
  document.querySelectorAll("[data-copy]").forEach(function (btn) {
    var src = document.querySelector(btn.getAttribute("data-copy"));
    if (!src) return;
    btn.hidden = false;
    var label = btn.textContent;
    btn.addEventListener("click", function () {
      var done = function () {
        btn.textContent = btn.getAttribute("data-copied") || label;
        setTimeout(function () { btn.textContent = label; }, 2000);
      };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(src.value).then(done, function () { src.select(); document.execCommand("copy"); done(); });
      } else {
        var box = src.closest("details");
        if (box) box.open = true;
        src.select();
        document.execCommand("copy");
        done();
      }
    });
  });

  // 목록의 구분 탭: 현재 탭이 가려져 있으면 탭 줄 안에서만 가로로 옮겨 보이게 한다
  document.querySelectorAll(".seg").forEach(function (seg) {
    var cur = seg.querySelector('[aria-current="page"]');
    if (cur && seg.scrollWidth > seg.clientWidth) seg.scrollLeft = Math.max(0, cur.offsetLeft - 16);
  });
})();

// 영업기회 보드 끌어 놓기 (영업 C): 카드를 다른 열(또는 수주·실패 칸)에 놓으면 그 단계로 바꾸는 폼을 보낸다.
// 서버가 보드로 돌려보내거나(알림), 수주·실패면 사유 화면으로 보낸다. 스크립트가 없어도 카드의 "단계 바꾸기" 단추로 같은 일을 한다.
(function () {
  var board = document.querySelector("[data-board]");
  if (!board) return;
  var qs = board.getAttribute("data-qs") || "";
  var dragId = null, fromStage = null;
  function clearMarks() { board.querySelectorAll(".drop-on").forEach(function (x) { x.classList.remove("drop-on"); }); }
  function targetOf(e) { return e.target.closest ? e.target.closest(".board-col, .board-drop") : null; }
  board.addEventListener("dragstart", function (e) {
    var card = e.target.closest ? e.target.closest(".kcard") : null;
    if (!card) return;
    dragId = card.getAttribute("data-id");
    fromStage = card.getAttribute("data-stage");
    card.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", dragId);
  });
  board.addEventListener("dragend", function (e) {
    var card = e.target.closest ? e.target.closest(".kcard") : null;
    if (card) card.classList.remove("dragging");
    clearMarks();
    dragId = null;
  });
  board.addEventListener("dragover", function (e) {
    var t = targetOf(e);
    if (!t || !dragId) return;
    e.preventDefault();
    if (!t.classList.contains("drop-on")) { clearMarks(); t.classList.add("drop-on"); }
  });
  board.addEventListener("drop", function (e) {
    var t = targetOf(e);
    if (!t || !dragId) return;
    e.preventDefault();
    var stage = t.getAttribute("data-stage");
    clearMarks();
    if (!stage || stage === fromStage) return;
    var form = document.createElement("form");
    form.method = "post";
    form.action = "/opportunities/" + encodeURIComponent(dragId) + "/stage";
    [["stage", stage], ["seen", fromStage], ["back", "board"], ["qs", qs]].forEach(function (kv) {
      var input = document.createElement("input");
      input.type = "hidden"; input.name = kv[0]; input.value = kv[1];
      form.appendChild(input);
    });
    document.body.appendChild(form);
    form.submit();
  });
})();

// 솔루션 한눈판 (2026-12-31): 솔루션을 누르면 상세로 가는 대신 미리보기를 연다. 위아래 화살표로 다음 솔루션의 미리보기, 다시 누르거나 ✕·Esc 로 닫기.
// 새 탭으로 열기(Ctrl·⌘·Shift·가운데 단추)는 링크 그대로다. 조각을 못 받으면(로그인 끝남·지워진 솔루션·연결 끊김) 상세 주소로 보낸다.
(function () {
  var board = document.querySelector("[data-solution-board], [data-ov-board]");  // 리서치 자료 한눈판도 같은 틀 (2026-12-31)
  var panel = document.getElementById("solution-preview") || document.querySelector("[data-ov-panel]");
  var scrim = document.querySelector("[data-ov-scrim]");
  if (!board || !panel || !scrim) return;
  document.body.appendChild(scrim);
  document.body.appendChild(panel);
  var current = null, turn = 0;
  function isSheet() { return window.matchMedia("(max-width: 759px)").matches; }
  // 카드 세로줄: 서버는 셋으로 나눠 보낸다. 태블릿(601~1099px)은 둘로 다시 나눈다: 차례대로 가장 짧은 줄에 (app/solution_board.py 의 spread 와 같은 셈)
  var cols = Array.prototype.slice.call(board.querySelectorAll(".ov-col"));
  var cards = Array.prototype.slice.call(board.querySelectorAll(".ov-card")).sort(function (a, b) { return a.dataset.order - b.dataset.order; });
  var tablet = window.matchMedia("(min-width: 601px) and (max-width: 1099px)");
  function spread() {
    var n = tablet.matches ? 2 : cols.length, heights = cols.slice(0, n).map(function () { return 0; });
    cards.forEach(function (c) {
      var at = heights.indexOf(Math.min.apply(null, heights));
      cols[at].appendChild(c);
      heights[at] += 62 + (board.dataset.row || 26) * c.dataset.rows;
    });
    cols.forEach(function (c, i) { c.hidden = i >= n; });
  }
  if (tablet.matches) spread();
  tablet.addEventListener("change", spread);

  // 분야 옮기기 (사용자 요청 2026-12-31): 분야별로 묶었을 때 줄을 다른 카드에 끌어 놓거나, 미리보기의 "분야"에서 고르고 "수정"을 눌러 저장한다.
  // 순서·이름·건수는 서버가 돌려준 값으로 맞춘다. 카드 자리는 다시 나누지 않는다 (다음에 화면을 열 때 정리된다).
  var bar = document.querySelector("[data-ov-bar]"), toast = document.querySelector("[data-ov-toast]"), toastTimer = 0, saving = {};
  if (bar) document.body.appendChild(bar);
  if (toast) document.body.appendChild(toast);
  function rowOf(id) { return board.querySelector('a.ov-item[data-id="' + id + '"]'); }
  function picker() { return panel.hidden ? null : panel.querySelector("[data-ov-field]"); }
  function changed(pick) { return pick.value !== pick.dataset.saved; }
  function sync() {  // "수정"은 저장된 분야와 다른 것을 골랐을 때만 눌린다. 저장하는 동안에는 둘 다 잠근다
    var pick = picker(), btn = pick && panel.querySelector("[data-ov-save]");
    if (!btn) return;
    pick.disabled = !!saving[pick.dataset.id];
    btn.disabled = pick.disabled || !changed(pick);
    btn.classList.toggle("primary", !btn.disabled);
  }
  function say(text, tone, undo) {
    var box = document.createElement("div"), msg = document.createElement("span");
    clearTimeout(toastTimer);
    box.className = "flash " + tone + " fu-notice is-floating";
    msg.className = "flash-text"; msg.textContent = text;
    box.appendChild(msg);
    if (undo) {
      var b = document.createElement("button"), wrap = document.createElement("span");
      b.type = "button"; b.className = "linklike"; b.textContent = "되돌리기";
      b.addEventListener("click", function () { b.disabled = true; undo(); });
      wrap.className = "flash-undo"; wrap.appendChild(b); box.appendChild(wrap);
    }
    toast.textContent = "";
    toast.appendChild(box);
    function wait() { clearTimeout(toastTimer); toastTimer = setTimeout(function () { if (box.parentNode) toast.removeChild(box); }, 8000); }
    box.addEventListener("mouseenter", function () { clearTimeout(toastTimer); });
    box.addEventListener("mouseleave", wait);
    wait();
  }
  function count(card) {
    var all = card.querySelectorAll("a.ov-item"), none = card.querySelector(".ov-none");
    card.dataset.rows = all.length;
    card.querySelector(".ov-count").firstChild.nodeValue = all.length;
    if (none) card.removeChild(none);
    if (!all.length) {
      none = document.createElement("p");
      none.className = "ov-none muted"; none.textContent = "솔루션이 없어요";
      card.appendChild(none);
    }
  }
  function cardOf(key) { return document.getElementById("field-" + (key || "none")); }
  function newCard(now) {  // 빈 분야에 처음 놓였다: 가장 짧은 세로줄 끝에 카드를 만든다
    var card = cards[0].cloneNode(true), h = card.querySelector("h2"), live = cols.filter(function (c) { return !c.hidden; });
    card.querySelectorAll("a.ov-item, .ov-none").forEach(function (x) { card.removeChild(x); });
    card.id = "field-" + (now.field || "none");
    card.open = true;
    card.classList.remove("drop-on");
    card.dataset.order = card.style.order = Math.max.apply(null, cards.map(function (c) { return +c.dataset.order; })) + 1;
    if (now.open) card.dataset.drop = now.field; else delete card.dataset.drop;
    h.textContent = h.title = now.label;
    h.classList.toggle("muted", !now.field);
    var tall = live.map(function (c) { return Array.prototype.reduce.call(c.children, function (sum, x) { return sum + 68 + 34 * x.dataset.rows; }, 0); });
    live[tall.indexOf(Math.min.apply(null, tall))].appendChild(card);
    cards.push(card);
    return card;
  }
  function settle(now, flash) {  // 저장된 값에 화면을 맞춘다
    var item = rowOf(now.id), pick = picker(), keep;
    if (pick && pick.dataset.id === String(now.id)) {
      keep = !flash && pick.dataset.rev === now.rev && changed(pick);  // 저장하지 못했어도 기록이 그대로면 고른 값을 남긴다. 그사이 바뀌었으면 지금 분야로 돌려 다시 고르게 한다
      pick.dataset.rev = now.rev;
      pick.dataset.saved = now.field;
      if (!Array.prototype.some.call(pick.options, function (o) { return o.value === now.field; })) pick.add(new Option(now.label, now.field));
      if (!keep) pick.value = now.field;
    }
    if (!item) return;
    board.querySelectorAll('a.ov-item[data-id="' + now.id + '"]').forEach(function (x) { x.dataset.rev = now.rev; });  // 사업방식별로는 같은 솔루션이 여러 카드에 있다
    if (board.dataset.group === "partner") item.querySelector(".ov-side").textContent = now.label;
    if (board.dataset.group !== "field") return;
    var from = item.closest(".ov-card"), to = cardOf(now.field) || newCard(now);
    var after = now.order.slice(now.order.indexOf(now.id) + 1).map(rowOf).filter(function (x) { return x && x.closest(".ov-card") === to; })[0];
    var had = document.activeElement === item;
    to.insertBefore(item, after || null);
    count(to);
    if (from !== to) count(from);
    if (had) item.focus({ preventScroll: true });
    if (flash) { item.classList.add("just"); setTimeout(function () { item.classList.remove("just"); }, 1500); }
  }
  function save(id, rev, field, undo) {
    var body = new URLSearchParams({ field_id: field, _rev: rev }), item = rowOf(id), was = document.activeElement;
    if (saving[id]) return;
    if (undo) { body.set("undo", "1"); body.set("seen", undo.seen); }
    was = was && was.matches("[data-ov-field], [data-ov-save]") ? was : null;
    saving[id] = true;
    if (item) item.classList.add("saving");
    sync();
    fetch("/solutions/" + id + "/field", { method: "POST", body: body, credentials: "same-origin", headers: { Accept: "application/json" } }).then(function (r) {
      if (r.redirected) throw new Error("login");
      return r.json().then(function (d) { if (!d.text) throw new Error("field"); return { ok: r.ok, d: d }; });
    }).then(function (x) {
      var now = x.d.now;
      if (now) settle(now, x.ok);
      say(x.d.text, x.ok ? "ok" : "warn", x.ok && "back" in x.d ? function () { save(id, now.rev, x.d.back, { seen: now.field }); } : null);
    }).catch(function () {
      say("옮기지 못했어요. 다시 시도해 주세요.", "error");
    }).then(function () {
      delete saving[id];
      if (item) item.classList.remove("saving");
      sync();
      if (was && panel.contains(was)) (was.disabled ? picker() || was : was).focus({ preventScroll: true });  // 저장하고 나면 "수정"이 잠긴다: 초점은 고르기 칸으로
    });
  }
  function commit() {
    var pick = picker();
    if (pick && !pick.disabled && changed(pick)) save(pick.dataset.id, pick.dataset.rev, pick.value);
  }
  panel.addEventListener("change", function (e) { if (e.target.matches("[data-ov-field]")) sync(); });
  panel.addEventListener("keydown", function (e) {  // 고르기 칸에서 Enter: 바꾼 것이 있으면 "수정"과 같다 (없으면 브라우저대로 목록을 연다)
    if (e.key !== "Enter" || e.isComposing || !e.target.matches("[data-ov-field]") || !changed(e.target)) return;
    e.preventDefault();
    if (!e.repeat) commit();
  });

  // 끌기: 마우스로, 601px 이상에서만. 5px 넘게 움직여야 끌기이고 그 전에는 누르기(미리보기)다.
  var wide = window.matchMedia("(min-width: 601px)"), drag = null, ate = false;
  if (board.dataset.group === "field") board.classList.add("can-drag");
  function dropAt(x, y) {
    var hit = document.elementFromPoint(x, y), t = hit && hit.closest ? hit.closest("[data-drop]") : null;
    return t && t !== drag.from ? t : null;
  }
  function aim() {
    var t = dropAt(drag.x, drag.y);
    if (t === drag.to) return;
    if (drag.to) drag.to.classList.remove("drop-on");
    if (t) t.classList.add("drop-on");
    drag.to = t;
  }
  function roll() {  // 화면 위아래 끝 60px 안이면 천천히 따라 움직인다. 막대가 떠 있으면 막대 바로 위가 끝이다
    if (!drag || !drag.ghost) return;
    var top = drag.top + 60, end = (bar.hidden ? window.innerHeight : bar.getBoundingClientRect().top) - 60, by = 0;
    if (drag.y < top) by = -Math.min(14, (top - drag.y) / 4);
    else if (drag.y > end && drag.y < end + (bar.hidden ? 200 : 60)) by = Math.min(14, (drag.y - end) / 4);
    if (by) { window.scrollBy(0, by); aim(); }
    window.requestAnimationFrame(roll);
  }
  function lift() {
    var g = document.createElement("div"), head = document.querySelector(".top"), slots = bar.querySelectorAll("[data-drop]"), free = 0;
    g.className = "ov-ghost"; g.textContent = drag.item.querySelector(".ov-name").textContent;
    document.body.appendChild(g);
    drag.ghost = g;
    drag.top = head ? Math.max(0, head.getBoundingClientRect().bottom) : 0;
    if (!panel.hidden) close(false);
    drag.item.classList.add("dragging");
    document.body.classList.add("ov-dragging");
    slots.forEach(function (x) { x.hidden = !!cardOf(x.dataset.drop); if (!x.hidden) free++; });
    bar.hidden = !free;
    window.requestAnimationFrame(roll);
  }
  function end(drop) {
    var d = drag;
    drag = null;
    if (!d || !d.ghost) return;
    document.body.removeChild(d.ghost);
    document.body.classList.remove("ov-dragging");
    d.item.classList.remove("dragging");
    if (d.to) d.to.classList.remove("drop-on");
    bar.hidden = true;
    ate = true;  // 끌고 난 뒤 따라오는 click 은 미리보기를 열지 않는다
    setTimeout(function () { ate = false; }, 60);
    if (drop && d.to) save(d.item.dataset.id, d.item.dataset.rev, d.to.dataset.drop);
  }
  if (board.dataset.group === "field" && bar) {
    board.addEventListener("dragstart", function (e) { if (wide.matches && e.target.closest && e.target.closest("a.ov-item")) e.preventDefault(); });  // 링크를 끄는 브라우저 기본 동작 대신
    board.addEventListener("pointerdown", function (e) {
      var item = e.target.closest("a.ov-item");
      if (!item || e.pointerType !== "mouse" || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || !wide.matches || saving[item.dataset.id]) return;
      drag = { item: item, from: item.closest(".ov-card"), sx: e.clientX, sy: e.clientY, x: e.clientX, y: e.clientY, to: null, ghost: null };
    });
    document.addEventListener("pointermove", function (e) {
      if (!drag) return;
      if (!(e.buttons & 1)) { end(false); return; }  // 창 밖에서 단추를 놓았다
      drag.x = e.clientX; drag.y = e.clientY;
      if (!drag.ghost) {
        if (Math.abs(drag.x - drag.sx) <= 5 && Math.abs(drag.y - drag.sy) <= 5) return;
        lift();
      }
      drag.ghost.style.transform = "translate(" + (drag.x + 12) + "px, " + (drag.y + 10) + "px)";
      aim();
    });
    document.addEventListener("pointerup", function (e) { if (drag) { if (drag.ghost) { drag.x = e.clientX; drag.y = e.clientY; aim(); } end(true); } });
    document.addEventListener("pointercancel", function () { end(false); });
    window.addEventListener("blur", function () { end(false); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && drag && drag.ghost) { e.preventDefault(); e.stopPropagation(); end(false); } }, true);
    board.addEventListener("click", function (e) { if (ate) { ate = false; e.preventDefault(); e.stopPropagation(); } }, true);
  }

  function mark(item) {
    if (current) { current.classList.remove("on"); current.removeAttribute("aria-current"); }
    current = item;
    if (item) { item.classList.add("on"); item.setAttribute("aria-current", "true"); }
  }
  function close(back) {
    var item = current;
    turn++;
    mark(null);
    panel.hidden = scrim.hidden = true;
    if (back && item) item.focus({ preventScroll: true });
  }
  function open(item, intoPanel) {
    var mine = ++turn;
    mark(item);
    fetch(item.getAttribute("data-preview"), { credentials: "same-origin" }).then(function (r) {
      if (!r.ok || r.redirected) throw new Error("preview");
      return r.text();
    }).then(function (html) {
      if (mine !== turn) return;  // 그사이 다른 솔루션을 눌렀거나 닫았다
      panel.classList.toggle("left", item.getBoundingClientRect().right > document.documentElement.clientWidth - 344);  // 오른쪽 칸이 누른 줄을 가리면 왼쪽에서
      panel.innerHTML = html;
      if (window.htmx) window.htmx.process(panel);
      panel.scrollTop = 0;
      panel.hidden = scrim.hidden = false;
      sync();
      if (intoPanel || isSheet()) panel.focus({ preventScroll: true });
    }).catch(function () { if (mine === turn) window.location.href = item.href; });
  }
  board.addEventListener("click", function (e) {
    var item = e.target.closest("a.ov-item");
    if (!item || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (item === current && !panel.hidden) close(true);
    else open(item, e.detail === 0);  // 키보드(Enter)로 열면 초점도 미리보기로
  });
  board.addEventListener("keydown", function (e) {
    if ((e.key !== "ArrowDown" && e.key !== "ArrowUp") || e.ctrlKey || e.metaKey || e.altKey || !e.target.matches("a.ov-item")) return;
    var items = Array.prototype.filter.call(board.querySelectorAll("a.ov-item"), function (a) { return a.offsetParent !== null; });
    var next = items[items.indexOf(e.target) + (e.key === "ArrowDown" ? 1 : -1)];
    e.preventDefault();
    if (!next) return;
    next.focus();
    open(next, false);
  });
  panel.addEventListener("click", function (e) { if (e.target.closest("[data-ov-close]")) close(true); else if (e.target.closest("[data-ov-save]")) commit(); });
  scrim.addEventListener("click", function () { close(true); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden && !e.defaultPrevented) { e.preventDefault(); close(true); } });
})();

// 리서치 조사 상세 (2026-12-31): 목차의 항목을 누르면 화면을 옮기지 않고 읽기 칸만 바꾼다. 위아래 화살표로 다음 항목.
// 1099px 이하에서는 읽기 칸이 아래에서 올라오는 판이다: 처음에는 닫혀 있고, 항목을 누르면 열린다 (주소에 ?item= 이 있으면 처음부터).
// 조각을 못 받으면 링크 주소로 그냥 옮겨 간다. 새 탭으로 열기(Ctrl·⌘·Shift·가운데 단추)는 링크 그대로다.
(function () {
  var root = document.querySelector("[data-reader]");
  var slot = root && root.querySelector(".r-slot");
  if (!slot) return;
  var narrow = window.matchMedia("(max-width: 1099px)");
  var scrim = document.createElement("div"), sheet = document.createElement("aside"), x = document.createElement("button"), turn = 0;
  scrim.className = "ov-scrim r-scrim"; scrim.hidden = true;
  sheet.className = "r-sheet"; sheet.hidden = true; sheet.setAttribute("aria-label", "항목 읽기");
  x.type = "button"; x.className = "ghost ov-x"; x.textContent = "✕"; x.setAttribute("aria-label", "읽기 닫기");
  sheet.appendChild(x);
  document.body.appendChild(scrim); document.body.appendChild(sheet);
  root.classList.add("is-live");
  function read() { return document.getElementById("r-read"); }
  function row(key) { return root.querySelector('.r-i[data-key="' + key + '"]'); }
  function open() { return !sheet.hidden; }
  function place(show) {
    var node = read();
    (narrow.matches ? sheet : slot).appendChild(node);
    sheet.hidden = scrim.hidden = !(narrow.matches && show);
  }
  function close(back) {
    var on = root.querySelector(".r-i.on");
    sheet.hidden = scrim.hidden = true;
    if (back && on) on.focus({ preventScroll: true });
  }
  function mark(key) {
    root.querySelectorAll(".r-i.on").forEach(function (a) { a.classList.remove("on"); a.removeAttribute("aria-current"); });
    var on = row(key);
    if (on) { on.classList.add("on"); on.setAttribute("aria-current", "true"); on.scrollIntoView({ block: "nearest" }); }
    return on;
  }
  function go(link, focusRow) {
    var mine = ++turn;
    fetch(link.getAttribute("data-read"), { credentials: "same-origin" }).then(function (r) {
      if (!r.ok || r.redirected) throw new Error("read");
      return r.text();
    }).then(function (html) {
      if (mine !== turn) return;
      var box = document.createElement("div");
      box.innerHTML = html;
      var fresh = box.querySelector("#r-read"), old = read();
      if (!fresh || !old) throw new Error("read");
      old.replaceWith(fresh);
      if (window.htmx) window.htmx.process(fresh);
      place(true);
      if (narrow.matches) sheet.scrollTop = 0; else if (fresh.getBoundingClientRect().top < 0) root.scrollIntoView({ block: "start" });
      var on = mark(fresh.dataset.item);
      history.replaceState(history.state, "", link.href);
      if (focusRow && on && !narrow.matches) on.focus({ preventScroll: true });
      else if (narrow.matches) fresh.focus({ preventScroll: true });
    }).catch(function () { if (mine === turn) window.location.href = link.href; });
  }
  function plain(e) { return !(e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey); }
  document.addEventListener("click", function (e) {
    var link = e.target.closest("a[data-read]");
    if (!link || !plain(e)) return;
    e.preventDefault();
    go(link, false);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && open() && !e.defaultPrevented) { e.preventDefault(); close(true); return; }
    if ((e.key !== "ArrowDown" && e.key !== "ArrowUp") || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented) return;
    if (!e.target.closest(".r-i, .r-read") || e.target.matches("input, textarea, select")) return;
    var rows = Array.prototype.slice.call(root.querySelectorAll(".r-i")), at = rows.indexOf(e.target.closest(".r-i") || root.querySelector(".r-i.on"));
    var next = rows[at + (e.key === "ArrowDown" ? 1 : -1)];
    e.preventDefault();
    if (next) go(next, true);
  });
  x.addEventListener("click", function () { close(true); });
  scrim.addEventListener("click", function () { close(true); });
  document.body.addEventListener("htmx:afterSettle", function (e) { if (e.target && e.target.id === "r-read" && narrow.matches && !sheet.contains(e.target)) place(open()); });
  narrow.addEventListener("change", function () { place(false); });
  place(/[?&]item=/.test(location.search));
  if (!narrow.matches && /[?&]item=/.test(location.search)) { var on = root.querySelector(".r-i.on"); if (on) on.scrollIntoView({ block: "nearest" }); }
})();

// 리서치 화면의 "쓰기" 칸 여닫기, 그리고 담기·붙이기 알림은 잠시 뒤 사라진다 (되돌리기를 누를 시간은 준다)
(function () {
  var gone;
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-use]"), box = b && document.getElementById(b.getAttribute("aria-controls"));
    if (!box || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    box.hidden = !box.hidden;
    b.setAttribute("aria-expanded", String(!box.hidden));
  });
  document.addEventListener("htmx:oobAfterSwap", function (e) {
    if (!e.target || e.target.id !== "r-toast") return;
    clearTimeout(gone);
    gone = setTimeout(function () { var t = document.getElementById("r-toast"); if (t) t.textContent = ""; }, 10000);
  });
})();

// 핵심 정보에서 바로 고치기: 연필을 누르면 그 줄만 입력 칸으로 바뀐다. Enter 는 저장(폼 그대로), Esc 와 "그만두기" 는 처음 값으로
(function () {
  function part(el, name) { var row = el.closest(".ki-quick"); return row && row.querySelector(name); }
  function shut(el, focus) {
    var form = part(el, "[data-quick-form]"), show = part(el, "[data-quick-show]");
    if (!form || form.hidden) return;
    form.reset();
    form.hidden = true;
    show.hidden = false;
    if (focus) show.querySelector("[data-quick]").focus();
  }
  document.addEventListener("click", function (e) {
    var pen = e.target.closest("[data-quick]"), stop = e.target.closest("[data-quick-close]");
    if (stop) { shut(stop, true); return; }
    if (!pen || e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var form = part(pen, "[data-quick-form]");
    if (!form) return;
    e.preventDefault();
    document.querySelectorAll("[data-quick-form]:not([hidden])").forEach(function (f) { shut(f, false); });
    part(pen, "[data-quick-show]").hidden = true;
    form.hidden = false;
    var field = form.querySelector("select, input:not([type=hidden])");
    field.focus();
    if (field.type === "text") field.select();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented || !e.target.closest || !e.target.closest("[data-quick-form]")) return;
    e.preventDefault();
    shut(e.target, true);
  });
})();
