import { useEffect, useRef } from "react";

export default function Starfield({
  layers = 3,
  dprCap = 2,
  baseSpeed = 0.08,
  baseColorTop = "#0b0f18",
  baseColorBottom = "#0a0d15",
}) {
  const canvasRef = useRef(null);
  const animRef = useRef(0);
  const starsRef = useRef([]);
  const ctxRef = useRef(null);
  const sizeRef = useRef({ w: 0, h: 0, dpr: 1 });
  const colorsRef = useRef({ top: baseColorTop, bottom: baseColorBottom });

  useEffect(() => {
    colorsRef.current = { top: baseColorTop, bottom: baseColorBottom };
  }, [baseColorTop, baseColorBottom]);

  const initStars = () => {
    const { w, h } = sizeRef.current;
    const total = Math.max(1, Math.round((w * h) / 12000));
    const arr = [];
    for (let z = 1; z <= layers; z++) {
      for (let i = 0; i < total; i++) {
        arr.push({
          x: Math.random() * w,
          y: Math.random() * h,
          z,
          a: 0.2 + Math.random() * 0.6,
          tw: Math.random() * Math.PI * 2,
          twSpd: 0.005 + Math.random() * 0.01,
        });
      }
    }
    starsRef.current = arr;
  };

  const resize = () => {
    const cv = canvasRef.current;
    if (!cv) return;
    const dpr = Math.min(window.devicePixelRatio || 1, dprCap);
    const rect = cv.parentElement.getBoundingClientRect();
    const w = Math.max(1, Math.floor(rect.width * dpr));
    const h = Math.max(1, Math.floor(rect.height * dpr));
    cv.width = w;
    cv.height = h;
    sizeRef.current = { w, h, dpr };
    initStars();
  };

  useEffect(() => {
    const cv = canvasRef.current;
    const ctx = cv.getContext("2d");
    ctxRef.current = ctx;
    resize();
    window.addEventListener("resize", resize);

    let last = performance.now();
    const loop = (ts) => {
      const { w, h } = sizeRef.current;
      const ctx = ctxRef.current;
      const dt = Math.min((ts - last) / 16.67, 3);
      last = ts;

      ctx.globalAlpha = 1;
      ctx.clearRect(0, 0, w, h);

      const { top, bottom } = colorsRef.current;
      const g = ctx.createLinearGradient(0, 0, 0, h);
      g.addColorStop(0, top);
      g.addColorStop(1, bottom);
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);

      const stars = starsRef.current;
      for (let s of stars) {
        s.x -= baseSpeed * s.z * dt;
        if (s.x < 0) s.x += w;
        s.tw += s.twSpd * dt;
        const twinkle = 0.85 + 0.15 * Math.sin(s.tw);
        ctx.globalAlpha = s.a * twinkle;
        ctx.fillStyle = "#9fb3ff";
        const sz = s.z;
        ctx.fillRect(s.x, s.y, sz, sz);
      }

      ctx.globalAlpha = 1;
      animRef.current = requestAnimationFrame(loop);
    };

    animRef.current = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(animRef.current);
      window.removeEventListener("resize", resize);
    };
  }, [layers, dprCap, baseSpeed]);

  return <canvas ref={canvasRef} className="rocket-canvas" />;
}
