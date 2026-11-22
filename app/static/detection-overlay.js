(function () {
  'use strict';
  let expiry;
  function clear(message = '') {
    clearTimeout(expiry);
    document.getElementById('detectionOverlay').replaceChildren();
    const status = document.getElementById('overlayStatus');
    status.textContent = message;
    status.hidden = !message;
  }
  function render(detections, frame) {
    clear();
    if (!frame || !(frame.width > 0) || !(frame.height > 0)) return;
    const svg = document.getElementById('detectionOverlay');
    const status = document.getElementById('overlayStatus');
    const w = frame.width, h = frame.height;
    svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
    const ns = 'http://www.w3.org/2000/svg';
    function shape(tag, attrs, text) {
      const el = document.createElementNS(ns, tag);
      for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
      if (text !== undefined) el.textContent = text;
      svg.append(el);
    }
    let count = 0;
    const font = Math.max(15, w / 44);
    for (const d of detections || []) {
      if (!Array.isArray(d.bbox) || d.bbox.length !== 4 || !d.bbox.every(Number.isFinite)) continue;
      const x = Math.max(0, Math.min(w, d.bbox[0]));
      const y = Math.max(0, Math.min(h, d.bbox[1]));
      const right = Math.max(0, Math.min(w, d.bbox[2]));
      const bottom = Math.max(0, Math.min(h, d.bbox[3]));
      if (right <= x || bottom <= y) continue;
      const score = Number.isFinite(d.confidence) ? ` ${Math.round(d.confidence * 100)}%` : '';
      const label = String(d.label || d.class || '물건') + score;
      const labelWidth = Math.min(w, label.length * font * .88 + 14);
      const labelX = Math.min(x, w - labelWidth);
      const labelY = Math.max(0, y - font - 12);
      shape('rect', {x, y, width: right-x, height: bottom-y, fill:'none', stroke:'#a9c8ff', 'stroke-width':2, 'vector-effect':'non-scaling-stroke', rx:3});
      shape('rect', {x:labelX,y:labelY,width:labelWidth,height:font+10,fill:'#263b5e',rx:4});
      shape('text', {x:labelX+7,y:labelY+font+2,fill:'#fff','font-size':font,'font-family':'sans-serif','font-weight':600},label);
      count++;
    }
    const stamp = new Date(frame.capturedAt).toLocaleTimeString('ko-KR');
    status.textContent = `${stamp} 촬영 · 탐지 ${count}개 · 최근 분석 위치`;
    status.hidden = false;
    expiry = setTimeout(() => clear('새 분석 대기 중 · 이전 사각형은 숨겼어요'), 3000);
  }
  window.HomefinderDetectionOverlay = { clear, render };
})();
