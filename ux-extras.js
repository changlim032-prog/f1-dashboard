/*
 * ux-extras.js
 * 태블릿·휴대폰과 키보드 사용을 돕는 작은 보강 코드입니다. 기존 그래프 코드는 건드리지 않습니다.
 *  1) 터치: 그래프를 누르면 설명(툴팁)이 뜨고 고정됩니다. 다른 곳을 누르면 닫힙니다.
 *  2) 탭: 좌우 방향키로 옆 탭으로 이동합니다.
 *  3) 표: 머리글을 누르면 그 열 기준으로 정렬합니다.
 *  4) 불러오기 실패 안내에 "다시 시도" 버튼을 붙입니다.
 */
(function () {
  'use strict';

  /* 1) 터치 툴팁 ------------------------------------------------------- */
  // 손가락을 떼면 pointerleave가 와서 설명이 바로 사라지므로, 터치에서 오는 pointerleave는 무시합니다.
  var add = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, fn, opts) {
    if (type === 'pointerleave' && typeof fn === 'function') {
      var orig = fn;
      fn = function (e) { if (e && e.pointerType && e.pointerType !== 'mouse') return; return orig.apply(this, arguments); };
    }
    return add.call(this, type, fn, opts);
  };

  document.addEventListener('pointerdown', function (e) {
    if (e.pointerType === 'mouse') return;
    document.querySelectorAll('.f1-tip').forEach(function (t) { t.hidden = true; });
    if (!e.target || !e.target.dispatchEvent) return;
    // 그래프 코드는 pointermove에서 설명을 띄우므로, 같은 위치에서 pointermove를 한 번 보내 줍니다.
    e.target.dispatchEvent(new PointerEvent('pointermove', {
      bubbles: true, cancelable: true, clientX: e.clientX, clientY: e.clientY, pointerType: e.pointerType, pointerId: e.pointerId
    }));
  }, true);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') document.querySelectorAll('.f1-tip').forEach(function (t) { t.hidden = true; });
  });

  /* 2) 탭 방향키 ------------------------------------------------------- */
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    var cur = e.target.closest && e.target.closest('.f1-tab');
    if (!cur) return;
    var tabs = Array.prototype.slice.call(document.querySelectorAll('.f1-tab'));
    var i = tabs.indexOf(cur), n = tabs.length;
    var next = tabs[(i + (e.key === 'ArrowRight' ? 1 : n - 1)) % n];
    next.focus(); next.click(); e.preventDefault();
  });

  /* 3) 표 정렬 --------------------------------------------------------- */
  function num(s) {
    var v = parseFloat(String(s).replace(/[−–]/g, '-').replace(/[^0-9.\-]/g, ''));
    return isNaN(v) ? null : v;
  }
  function sortTable(th) {
    var table = th.closest('table'), head = th.parentNode;
    var body = table.tBodies[0];
    if (!body || table.querySelector('thead th[colspan]')) return;
    var ths = Array.prototype.slice.call(head.cells), ci = ths.indexOf(th);
    var rows = Array.prototype.slice.call(body.rows);
    // 소제목 줄이 섞인 표는 정렬하지 않습니다(줄마다 칸 수가 같을 때만 정렬)
    if (!rows.length || rows.some(function (r) { return r.cells.length !== ths.length; })) return;
    var dir = th.getAttribute('aria-sort') === 'ascending' ? -1 : 1;
    Array.prototype.forEach.call(head.cells, function (h) { h.removeAttribute('aria-sort'); });
    th.setAttribute('aria-sort', dir === 1 ? 'ascending' : 'descending');
    var keyed = rows.map(function (r) { return { r: r, s: r.cells[ci].textContent.trim() }; });
    keyed.sort(function (a, b) {
      var x = num(a.s), y = num(b.s);
      if (x !== null && y !== null) return (x - y) * dir;
      if (x !== null) return -1; if (y !== null) return 1;
      return a.s.localeCompare(b.s, 'ko') * dir;
    });
    keyed.forEach(function (o) { body.appendChild(o.r); });
  }
  document.addEventListener('click', function (e) {
    var th = e.target.closest && e.target.closest('.f1-table thead th');
    if (th) sortTable(th);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    var th = e.target.closest && e.target.closest('.f1-table thead th');
    if (th) { e.preventDefault(); sortTable(th); }
  });
  // 머리글을 키보드로 고를 수 있게 하고, 누를 수 있다는 표시를 줍니다.
  var style = document.createElement('style');
  style.textContent = '.f1-table thead th{cursor:pointer}.f1-table thead th:hover{color:var(--color-fg)}' +
    '.f1-table th[aria-sort="ascending"]::after{content:" \\25B2";font-size:.7em}' +
    '.f1-table th[aria-sort="descending"]::after{content:" \\25BC";font-size:.7em}' +
    '.f1-fail .f1-retry{display:block;margin-top:8px;font:inherit;padding:6px 14px;border:1px solid var(--color-border-line);border-radius:var(--cds-radius);background:none;color:var(--color-fg);cursor:pointer;min-height:40px}';
  document.head.appendChild(style);
  new MutationObserver(function () {
    document.querySelectorAll('.f1-table thead th:not([tabindex])').forEach(function (th) { th.setAttribute('tabindex', '0'); });
  }).observe(document.documentElement, { childList: true, subtree: true });

  /* 4) 불러오기 실패 → 다시 시도 ------------------------------------------ */
  new MutationObserver(function () {
    document.querySelectorAll('.f1-fail').forEach(function (p) {
      if (p.textContent.indexOf('불러오지 못했습니다') < 0 || p.querySelector('.f1-retry')) return;
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'f1-retry'; b.textContent = '다시 시도';
      b.addEventListener('click', function () { location.reload(); });
      p.appendChild(b);
    });
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
