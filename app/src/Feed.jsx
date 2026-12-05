export default function TacticalCameraFeed({
  title,
  streamUrl,
  targets = [],
  lockedTargetId,
  onSelectTarget,
  panAngle,
  tiltAngle,
  reticleOffset = { x: 0, y: 0 },
  isReadOnly = false,
  isFiring = false,
  onPick
}) {
  return (
    <div
      onClick={(e) => {
        if (isReadOnly || !onPick) return;
        const rect = e.currentTarget.getBoundingClientRect();
        const x = (e.clientX - rect.left) / rect.width;
        const y = (e.clientY - rect.top) / rect.height;
        if (x >= 0 && y >= 0 && x <= 1 && y <= 1) onPick(x, y);
      }}
      className={`relative w-full h-full overflow-hidden bg-[#0A0C0E] select-none ${isFiring ? "ring-2 ring-red-500" : ""}`}
    >
      <img src={streamUrl} alt="" className="absolute inset-0 w-full h-full object-fill pointer-events-none" />
      <div
        className="pointer-events-none absolute z-10"
        style={{
          left: `calc(50% + ${reticleOffset.x || 0}px)`,
          top: `calc(50% + ${reticleOffset.y || 0}px)`,
          transform: "translate(-50%, -50%)"
        }}
      >
        <svg width="112" height="112" viewBox="0 0 100 100" aria-hidden="true" className="block overflow-visible">
          <g strokeLinecap="butt">
            <g stroke="#000" strokeWidth="5">
              <line x1="8" y1="50" x2="38" y2="50" />
              <line x1="62" y1="50" x2="92" y2="50" />
              <line x1="50" y1="8" x2="50" y2="38" />
              <line x1="50" y1="62" x2="50" y2="92" />
            </g>
            <g stroke="#f8fafc" strokeWidth="2">
              <line x1="8" y1="50" x2="38" y2="50" />
              <line x1="62" y1="50" x2="92" y2="50" />
              <line x1="50" y1="8" x2="50" y2="38" />
              <line x1="50" y1="62" x2="50" y2="92" />
            </g>
            <circle cx="50" cy="50" r="2.4" fill="#000" />
            <circle cx="50" cy="50" r="1.25" fill="#f8fafc" />
          </g>
        </svg>
      </div>
      {!isReadOnly &&
        targets.map((box) => (
          <button
            key={box.id}
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onSelectTarget?.(box.id === lockedTargetId ? null : box.id);
            }}
            style={{
              left: `${box.x * 100}%`,
              top: `${box.y * 100}%`,
              width: `${box.w * 100}%`,
              height: `${box.h * 100}%`
            }}
            className="absolute bg-transparent"
          />
        ))}
      <div className="pointer-events-none absolute top-2 left-1/2 -translate-x-1/2 flex items-center gap-3 px-3 py-1 rounded bg-black/55 backdrop-blur-md border border-slate-800/80 text-[11px] font-mono text-slate-300">
        <span className="text-amber-400 font-semibold">{title}</span>
        <span className="text-slate-600">|</span>
        <span>
          AZM: <strong className="text-cyan-400">{panAngle >= 0 ? `+${panAngle.toFixed(1)}` : panAngle.toFixed(1)}°</strong>
        </span>
        <span>
          ELV: <strong className="text-cyan-400">{tiltAngle >= 0 ? `+${tiltAngle.toFixed(1)}` : tiltAngle.toFixed(1)}°</strong>
        </span>
        {(reticleOffset.x !== 0 || reticleOffset.y !== 0) && (
          <span className="text-[10px] text-amber-400/90">
            [CAL {reticleOffset.x > 0 ? `+${reticleOffset.x}` : reticleOffset.x},
            {reticleOffset.y > 0 ? `+${reticleOffset.y}` : reticleOffset.y}]
          </span>
        )}
      </div>
    </div>
  );
}
