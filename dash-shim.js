/*
 * dash-shim.js
 * claude.ai 대시보드 실행 환경(dash API)을 일반 웹페이지에서 흉내 내는 작은 코드입니다.
 * data/<id>.json 파일을 불러와 dash.data / dash.draw / dash.calc / dash.onData 를 제공합니다.
 */
(function () {
  'use strict';

  var DATA_IDS = [
    'calendar27', 'circuits', 'corners', 'driver_events', 'drivers_perf',
    'h_circuits', 'h_drivers', 'h_eracatch', 'h_eracirc', 'h_eratrend',
    'h_olddrivers', 'h_oldteams', 'h_regcirc', 'h_regs', 'h_seasons',
    'h_teams', 'h_years', 'outlines', 'overtake_points', 'undercuts', 'refs',
    'sim_cars', 'sim_results', 'sim_tracks', 'team_events', 'teams',
    'tyre_age', 'tyres', 'wheels'
  ];

  var store = {};     // id -> { status, data }
  var calcs = {};     // id -> { inputs, fn }
  var draws = {};     // name -> fn(el)
  var dataCbs = [];

  DATA_IDS.forEach(function (id) { store[id] = { status: 'loading', data: [] }; });

  function data(id) {
    return store[id] || { status: 'missing', data: [] };
  }

  function computeCalcs() {
    Object.keys(calcs).forEach(function (id) {
      var spec = calcs[id];
      var ins = spec.inputs.map(data);
      if (ins.some(function (d) { return d.status === 'error' || d.status === 'missing'; })) {
        store[id] = { status: 'error', data: [] };
      } else if (ins.every(function (d) { return d.status === 'ok'; })) {
        try {
          store[id] = { status: 'ok', data: spec.fn.apply(null, ins.map(function (d) { return d.data; })) || [] };
        } catch (e) {
          console.error('[dash] calc ' + id + ' failed', e);
          store[id] = { status: 'error', data: [] };
        }
      } else {
        store[id] = { status: 'loading', data: [] };
      }
    });
  }

  function run(name) {
    var fn = draws[name];
    if (!fn) return;
    var els = document.querySelectorAll('[data-draw="' + name + '"]');
    for (var i = 0; i < els.length; i++) {
      try { fn(els[i]); } catch (e) { console.error('[dash] draw ' + name + ' failed', e); }
    }
  }

  function runAll() { Object.keys(draws).forEach(run); }

  window.dash = {
    data: data,
    draw: function (name, fn) {
      if (typeof fn === 'function') draws[name] = fn;
      run(name);
    },
    calc: function (id, spec) {
      calcs[id] = spec;
      computeCalcs();
    },
    onData: function (cb) { dataCbs.push(cb); },
    setLink: function (id) {
      if (history.replaceState) history.replaceState(null, '', '#' + id);
    },
    rerun: runAll,
    colors: ['#d97757', '#6a9bcc', '#788c5d', '#c6a15b', '#9b87c9', '#b0aea5']
  };

  function loadAll() {
    var jobs = DATA_IDS.map(function (id) {
      return fetch('data/' + id + '.json', { cache: 'no-cache' })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (j) { store[id] = { status: 'ok', data: j.rows || [] }; })
        .catch(function (e) {
          console.error('[dash] data ' + id + ' failed', e);
          store[id] = { status: 'error', data: [] };
        });
    });
    Promise.all(jobs).then(function () {
      computeCalcs();
      dataCbs.forEach(function (cb) { try { cb(); } catch (e) { console.error('[dash] onData failed', e); } });
      runAll();
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', loadAll);
  else loadAll();
})();
