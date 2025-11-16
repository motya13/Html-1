import React from "react";

export default function RocketBadge({
  className = "",
  title = "Rocket",
}) {
  return (
    <div className={`rocket-badge ${className}`} aria-hidden="true">
      <div className="rocket-badge__glass">
        <div className="rocket-badge__grid" />
        <svg
          className="rocket-badge__icon"
          viewBox="0 0 120 60"
          role="img"
          aria-label={title}
        >
          {/* мягкая неоновая подложка */}
          <defs>
            <filter id="rb-glow" x="-50%" y="-50%" width="200%" height="200%">
              <feGaussianBlur in="SourceGraphic" stdDeviation="3" result="blur"/>
              <feMerge>
                <feMergeNode in="blur"/>
                <feMergeNode in="SourceGraphic"/>
              </feMerge>
            </filter>
          </defs>

          {/* тело ракеты */}
          <g filter="url(#rb-glow)">
            <path
              d="M20,30 C55,22 88,26 100,29 L108,30 L100,31 C88,34 55,38 20,30 Z"
              fill="#cfe8ff"
            />
            {/* окошко */}
            <circle cx="70" cy="30" r="4" fill="#87bfff"/>
            {/* крылья */}
            <path d="M32,35 L42,42 L45,35 Z" fill="#a9d2ff"/>
            <path d="M32,25 L42,18 L45,25 Z" fill="#a9d2ff"/>
            {/* сопло */}
            <path d="M16,27 L20,24 L20,36 L16,33 Z" fill="#8ec7ff"/>
          </g>
        </svg>
      </div>
    </div>
  );
}
