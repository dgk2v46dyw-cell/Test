// ==UserScript==
// @name         텔레그램 파일 정리함 버튼
// @namespace    telegram-files
// @version      1.0
// @description  텔레그램 웹의 파일에 '정리함으로 받기' 버튼을 붙입니다. 정리함 앱이 켜져 있어야 합니다.
// @match        https://web.telegram.org/*
// @match        https://webk.telegram.org/*
// @match        https://webz.telegram.org/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @noframes
// ==/UserScript==
(function () {
  'use strict';
  const APP = 'http://127.0.0.1:__PORT__';
  const MESSAGE = '.bubble[data-mid][data-peer-id], .Message[data-message-id]';
  const MEDIA = '.attachment, .document, .audio, audio-element, .media-inner, .File, .Audio, .RoundVideo';
  const ID_OFFSET = 0x100000000; // K 버전은 채널 메시지 번호에 이 값을 더해 쓴다

  const serverId = v => { const n = Number(v); return n < ID_OFFSET ? n : n < ID_OFFSET * 2 ? n % ID_OFFSET : 0; };

  /** 메시지 하나(앨범이면 여러 개)가 어느 대화방의 몇 번 메시지인지 읽는다. */
  function read(node) {
    let peer, ids;
    if (node.matches('.bubble')) {
      peer = node.dataset.peerId;
      const parts = [...node.querySelectorAll('.grouped-item[data-mid], .document-container[data-mid]')];
      ids = (parts.length ? parts : [node]).map(n => serverId(n.dataset.mid));
    } else {
      peer = (location.hash.match(/^#(-?\d+)/) || [])[1];
      const parts = [...node.querySelectorAll('[id^="album-media-message-"]')];
      ids = parts.length ? parts.map(n => Number(n.id.split('-')[3])) : [Number(node.dataset.messageId)];
    }
    ids = [...new Set(ids)].filter(n => Number.isInteger(n) && n > 0);
    return peer && Number(peer) && ids.length ? {peer: Number(peer), ids} : null;
  }

  const host = document.createElement('div');
  const root = host.attachShadow({mode: 'closed'});
  const make = (tag, css) => { const n = document.createElement(tag); n.style.cssText = css; root.append(n); return n; };
  const font = 'font:600 13px/1.4 "Malgun Gothic","Apple SD Gothic Neo",sans-serif;';
  const button = make('button', font + 'display:none;position:fixed;z-index:2147483646;padding:6px 11px;border:0;border-radius:7px;background:#17694a;color:#fff;cursor:pointer;box-shadow:0 1px 5px #0006');
  const note = make('div', font + 'display:none;position:fixed;z-index:2147483647;top:16px;left:50%;transform:translateX(-50%);padding:10px 16px;border-radius:8px;background:#18211c;color:#fff;max-width:80vw');
  note.setAttribute('role', 'status');
  document.documentElement.append(host);

  let target = null, noteTimer;
  function say(text) {
    note.textContent = text; note.style.display = 'block';
    clearTimeout(noteTimer); noteTimer = setTimeout(() => note.style.display = 'none', 5000);
  }
  function hide() { target = null; button.style.display = 'none'; }

  document.addEventListener('mouseover', e => {
    if (e.composedPath().includes(host)) return;
    const node = e.target.closest?.(MESSAGE), media = node?.querySelector(MEDIA), info = media && read(node);
    if (!info) return hide();
    target = info;
    button.textContent = info.ids.length > 1 ? `정리함으로 ${info.ids.length}개 받기` : '정리함으로 받기';
    button.style.display = 'block';
    const r = media.getBoundingClientRect(), box = node.getBoundingClientRect();
    button.style.top = Math.min(Math.max(r.top, box.top, 60) + 6, innerHeight - 40) + 'px';
    button.style.left = Math.max(6, Math.min(r.right, innerWidth) - button.offsetWidth - 6) + 'px';
  });
  document.addEventListener('scroll', hide, true);
  document.addEventListener('wheel', hide, {capture: true, passive: true});

  button.addEventListener('click', e => {
    e.stopPropagation();
    if (!target) return;
    const body = JSON.stringify(target);
    hide(); say('정리함에 요청하는 중…');
    const off = () => say('정리함 앱이 꺼져 있습니다. 앱을 켠 뒤 다시 누르세요.');
    GM_xmlhttpRequest({
      method: 'POST', url: APP + '/api/grab', data: body, timeout: 60000,
      headers: {'Content-Type': 'application/json', 'X-App': 'telegram-files'},
      onload: r => {
        let d;
        try { d = JSON.parse(r.responseText); } catch { return off(); }
        say(d.error || (d.added > 1 ? `${d.name} 외 ${d.added - 1}개를 받고 있습니다.` : `${d.name} 파일을 받고 있습니다.`));
      },
      onerror: off, ontimeout: () => say('응답이 늦습니다. 정리함 화면에서 확인하세요.'),
    });
  });
})();
