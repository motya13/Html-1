// src/pages/crash/RocketGraph.jsx
import { useEffect, useRef } from "react";

export default function RocketGraph({
  phase,
  mult,
  topBets = [],
  colorCore = "#e2f1ff",
  colorGlow = "#39f2ff",
}) {
  const canvasRef = useRef(null);
  const ctxRef = useRef(null);
  const sizeRef = useRef({ w: 0, h: 0, dpr: 1 });
  const animRef = useRef(0);

  const curMultRef = useRef(1.0);
  const prevPhaseRef = useRef(phase);
  const revealRef = useRef(0);
  const revealDur = 1.2;

  const prevCashedRef = useRef(new Set());
  const cashoutSpawnCountRef = useRef(0);
  const fallsRef = useRef([]); // {x,y,vx,vy,r,life,a}

  const easeOutCubic = (t) => 1 - Math.pow(1 - t, 3);
  const easeInOutCubic = (t) =>
    t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;

  const resize = () => {
    const cv = canvasRef.current;
    if (!cv) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    const rect = cv.parentElement.getBoundingClientRect();
    const w = Math.max(1, Math.floor(rect.width * dpr));
    const h = Math.max(1, Math.floor(rect.height * dpr));
    cv.width = w;
    cv.height = h;
    sizeRef.current = { w, h, dpr };
  };

  useEffect(() => {
    const cv = canvasRef.current;
    const ctx = cv.getContext("2d");
    ctxRef.current = ctx;
    resize();
    window.addEventListener("resize", resize);

    const phaseWatcher = setInterval(() => {
      if (prevPhaseRef.current !== phase) {
        if (phase === "waiting") {
          curMultRef.current = 1.0;
          revealRef.current = 0;
          fallsRef.current = [];
        }
        if (phase === "running") revealRef.current = 0;
        prevPhaseRef.current = phase;
      }
    }, 60);

    let last = performance.now();
    const loop = (ts) => {
      const dt = Math.min((ts - last) / 1000, 0.05);
      last = ts;

      const { w, h, dpr } = sizeRef.current;
      const ctx = ctxRef.current;

      // медленный рост иксов
      const target = phase === "waiting" ? 1.0 : mult;
      const stickSpeed = phase === "running" ? 4 : 12;
      const k = 1 - Math.exp(-stickSpeed * dt);
      let cur = curMultRef.current + (target - curMultRef.current) * k;
      cur = Math.max(1.0, Math.min(100.0, cur));
      curMultRef.current = cur;

      // проявление графика
      if (phase === "running") revealRef.current = Math.min(1, revealRef.current + dt / revealDur);
      else if (phase === "waiting") revealRef.current = 0;
      const reveal = easeOutCubic(revealRef.current);

      ctx.clearRect(0, 0, w, h);

      // рабочая область
      const mL = 18 * dpr, mR = 22 * dpr, mT = 8 * dpr, mB = 20 * dpr;
      const vw = w - mL - mR, vh = h - mT - mB;
      if (vw <= 0 || vh <= 0) {
        animRef.current = requestAnimationFrame(loop);
        return;
      }

      // ===== ФИКСИРОВАННАЯ ОБЛАСТЬ + ПРУЖИННАЯ СЕТКА (прозрачнее + завязка на x) =====
      const framePad = 10 * dpr;
      const fx = mL - framePad, fy = mT - framePad;
      const fw = vw + framePad * 2, fh = vh + framePad * 2;
      const fr = Math.min(18 * dpr, fh * 0.22);

      // коэффициент от иксов: 0..1 при 1x..10x (лог, мягкая кривая)
      const sRaw = Math.min(1, Math.log(cur) / Math.log(10));
      const s = easeInOutCubic(sRaw); // чуть спокойнее внизу, живее наверху

      // клип рамки (без обводок)
      ctx.save();
      roundedRect(ctx, fx, fy, fw, fh, fr);
      ctx.clip();

      // лёгкое стекло
      const glassGrad = ctx.createLinearGradient(0, fy, 0, fy + fh);
      glassGrad.addColorStop(0, "rgba(255,255,255,0.045)");
      glassGrad.addColorStop(0.25, "rgba(255,255,255,0.018)");
      glassGrad.addColorStop(1, "rgba(0,0,0,0.10)");
      ctx.fillStyle = glassGrad;
      ctx.fillRect(fx, fy, fw, fh);

      // ПРУЖИННАЯ СЕТКА:
      // — клетки крупнеют с ростом x
      // — скорость пульса и амплитуда растут с x (слегка)
      ctx.globalCompositeOperation = "screen";

      const tsec = ts * 0.001;
      const timeFreq = 0.65 + 0.8 * s;              // скорость анимации
      const spring = 1 + (0.26 + 0.08 * s) * Math.sin(tsec * timeFreq);

      const ampVBase = 3.6 * dpr;                   // базовая амплитуда
      const ampHBase = 3.0 * dpr;
      const ampScale = 0.65 + 0.55 * s;             // рост с иксами
      const ampV = ampVBase * ampScale * (0.6 + 0.4 * reveal);
      const ampH = ampHBase * ampScale * (0.6 + 0.4 * reveal);

      const baseCyclesV = 2.2 + 0.9 * s;            // немного больше «витков» при x↑
      const baseCyclesH = 2.0 + 0.8 * s;
      const cyclesV = baseCyclesV * spring;
      const cyclesH = baseCyclesH * spring;
      const wV = (Math.PI * 2 * cyclesV) / fh;
      const wH = (Math.PI * 2 * cyclesH) / fw;

      // крупнее клетки при x↑
      const stepBaseX = Math.max(28 * dpr, Math.min(42 * dpr, fw * 0.12));
      const stepBaseY = Math.max(28 * dpr, Math.min(42 * dpr, fh * 0.12));
      const stepScale = 1 + 0.55 * s;               // рост шага клеток
      const stepX = stepBaseX * stepScale;
      const stepY = stepBaseY * stepScale;

      // прозрачнее: базовая альфа ниже; с x растёт слегка
      const alphaV = 0.045 + 0.05 * s;              // 0.045..0.095
      const alphaH = 0.035 + 0.04 * s;              // 0.035..0.075

      // толщина линий неизменно аккуратная
      const lwV = Math.max(1.4 * dpr, 1.4);
      const lwH = Math.max(1.2 * dpr, 1.2);

      // дискретизация волны
      const segY = Math.max(6 * dpr, 7 * dpr);
      const segX = Math.max(6 * dpr, 7 * dpr);

      // вертикальные пружинки
      ctx.strokeStyle = `rgba(150,190,255,${alphaV})`;
      ctx.lineWidth = lwV;
      for (let x = fx; x <= fx + fw + 0.5; x += stepX) {
        const idx = Math.round((x - fx) / stepX);
        const phaseX = idx * 0.9;
        ctx.beginPath();
        let y0 = fy;
        let dx0 = ampV * Math.sin(wV * (y0 - fy) + phaseX);
        ctx.moveTo(x + dx0, y0);
        for (let y = fy + segY; y <= fy + fh + 0.5; y += segY) {
          const dx = ampV * Math.sin(wV * (y - fy) + phaseX);
          ctx.lineTo(x + dx, y);
        }
        ctx.stroke();
      }

      // горизонтальные пружинки
      ctx.strokeStyle = `rgba(150,190,255,${alphaH})`;
      ctx.lineWidth = lwH;
      for (let y = fy; y <= fy + fh + 0.5; y += stepY) {
        const idy = Math.round((y - fy) / stepY);
        const phaseY = idy * 0.9;
        ctx.beginPath();
        let x0 = fx;
        let dy0 = ampH * Math.sin(wH * (x0 - fx) + phaseY);
        ctx.moveTo(x0, y + dy0);
        for (let x = fx + segX; x <= fx + fw + 0.5; x += segX) {
          const dy = ampH * Math.sin(wH * (x - fx) + phaseY);
          ctx.lineTo(x, y + dy);
        }
        ctx.stroke();
      }

      ctx.restore(); // конец клипа (никаких обводок рамки)

      // ===== ГРАФИК =====
      const yBase = mT + vh * 0.86;
      const maxRise = vh * 0.26;
      const multNorm = Math.min(1, Math.log(cur) / Math.log(10));
      const targetRise = maxRise * (0.2 + 0.8 * multNorm);

      const N = Math.max(60, Math.floor(vw / (9 * dpr)));
      const pts = [];
      for (let i = 0; i <= N; i++) {
        const tFull = i / N;
        const tLimited = Math.min(tFull, 0.04 + 0.96 * reveal);
        const x = mL + (0.02 + 0.96 * tLimited) * vw;

        const curvePow = 1.05 + 0.35 * easeInOutCubic(reveal);
        const rise = targetRise * Math.pow(tLimited, curvePow);

        const jitter = reveal > 0.4
          ? Math.sin((x + ts * 0.1) * 0.006) * (0.8 * dpr) * (reveal * 0.5)
          : 0;

        const y = yBase - rise + jitter;
        pts.push([x, y]);
      }

      const drawnCount = Math.max(2, Math.floor(pts.length * Math.max(0.06, reveal)));
      const viewPts = pts.slice(0, drawnCount);
      if (viewPts.length < 2) {
        animRef.current = requestAnimationFrame(loop);
        return;
      }

      // шлейф
      ctx.save();
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(viewPts[0][0], viewPts[0][1]);
      for (let i = 1; i < viewPts.length; i++) ctx.lineTo(viewPts[i][0], viewPts[i][1]);

      ctx.globalCompositeOperation = "lighter";
      ctx.strokeStyle = colorGlow;
      const glowW = Math.max(5 * dpr, vh * 0.012) * (0.7 + 0.3 * reveal);
      ctx.lineWidth = glowW;
      ctx.shadowBlur = 20 * dpr;
      ctx.shadowColor = "rgba(0,163,255,0.7)";
      ctx.globalAlpha = 0.13 + 0.20 * reveal;
      ctx.stroke();

      // основная линия
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 0.5 + 0.45 * reveal;
      ctx.strokeStyle = colorCore;
      ctx.lineWidth = Math.max(2 * dpr, vh * 0.0055) * (0.85 + 0.15 * reveal);
      ctx.stroke();
      ctx.restore();

      // стрелочка
      const [ex, ey] = viewPts[viewPts.length - 1];
      const [bx, by] = viewPts[Math.max(0, viewPts.length - 4)] || viewPts[viewPts.length - 2];
      const ang = Math.atan2(ey - by, ex - bx);
      const arrowLen = Math.max(14 * dpr, vw * 0.012);
      const arrowW = Math.max(8 * dpr, vw * 0.007);

      ctx.save();
      ctx.translate(ex, ey);
      ctx.rotate(ang);
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.lineTo(-arrowLen, arrowW * 0.6);
      ctx.lineTo(-arrowLen, -arrowW * 0.6);
      ctx.closePath();
      ctx.globalCompositeOperation = "lighter";
      ctx.shadowBlur = 16 * dpr;
      ctx.shadowColor = "rgba(0,163,255,0.8)";
      ctx.fillStyle = colorCore;
      ctx.globalAlpha = 0.6 + 0.35 * reveal;
      ctx.fill();
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 0.25 + 0.4 * reveal;
      ctx.strokeStyle = colorGlow;
      ctx.lineWidth = 1.2 * dpr;
      ctx.stroke();
      ctx.restore();

      // Cashout → падающие “звёзды”
      const prev = prevCashedRef.current;
      const now = new Set();
      for (const b of (topBets || [])) {
        if (b?.cashed) now.add(b.userId ?? b.name ?? b.id ?? `${Math.random()}`);
      }
      let newly = 0;
      now.forEach((id) => { if (!prev.has(id)) newly++; });
      prevCashedRef.current = now;
      cashoutSpawnCountRef.current += Math.min(newly, 3);

      while (cashoutSpawnCountRef.current > 0) {
        cashoutSpawnCountRef.current--;
        const spread = 24 * dpr;
        const vx = (Math.random() - 0.5) * 16;
        const vy = 20 + Math.random() * 10;
        fallsRef.current.push({
          x: ex + (Math.random() - 0.5) * spread,
          y: ey + (Math.random() - 0.5) * (spread * 0.3),
          vx, vy,
          r: Math.max(2.5 * dpr, 3.5 * dpr + Math.random() * 2 * dpr),
          life: 1.4,
          a: 1,
        });
      }

      ctx.save();
      ctx.globalCompositeOperation = "lighter";
      for (let i = fallsRef.current.length - 1; i >= 0; i--) {
        const p = fallsRef.current[i];
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.vy += 60 * dt;
        p.life -= dt;
        p.a = Math.max(0, p.life / 1.4);

        if (p.y > fy + fh + 40 * dpr || p.life <= 0) {
          fallsRef.current.splice(i, 1);
          continue;
        }

        const grd = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.r * 2.4);
        grd.addColorStop(0, `rgba(255,255,255,${0.85 * p.a})`);
        grd.addColorStop(1, `rgba(255,255,255,0)`);
        ctx.fillStyle = grd;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r * 2.4, 0, Math.PI * 2);
        ctx.fill();

        ctx.globalAlpha = 0.25 * p.a;
        ctx.strokeStyle = "rgba(255,255,255,0.8)";
        ctx.lineWidth = 1 * dpr;
        ctx.beginPath();
        ctx.moveTo(p.x, p.y - p.r * 0.2);
        ctx.lineTo(p.x, p.y + p.r * 1.8);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
      ctx.restore();

      animRef.current = requestAnimationFrame(loop);
    };

    animRef.current = requestAnimationFrame(loop);

    return () => {
      cancelAnimationFrame(animRef.current);
      clearInterval(phaseWatcher);
      window.removeEventListener("resize", resize);
    };
  }, [phase, mult, topBets, colorCore, colorGlow]);

  return <canvas ref={canvasRef} className="rocket-graph-canvas" />;
}

function roundedRect(ctx, x, y, w, h, r) {
  const r2 = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + r2, y);
  ctx.lineTo(x + w - r2, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r2);
  ctx.lineTo(x + w, y + h - r2);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r2, y + h);
  ctx.lineTo(x + r2, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r2);
  ctx.lineTo(x, y + r2);
  ctx.quadraticCurveTo(x, y, x + r2, y);
  ctx.closePath();
}
