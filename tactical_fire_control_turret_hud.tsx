import React, { useState, useEffect, useRef, useCallback } from 'react';
import * as api from './app/src/api.js';
import TacticalCameraFeed from './app/src/Feed.jsx';
import {
  Crosshair,
  Shield,
  ShieldAlert,
  Eye,
  Flame,
  Cpu,
  Radio,
  Compass,
  Settings,
  Target,
  Lock,
  Unlock,
  RotateCcw,
  CheckCircle2,
  Sliders,
  AlertTriangle,
  ChevronUp,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Minus,
  Plus,
  Activity,
  Zap,
  Maximize2,
  Camera
} from 'lucide-react';


const STICK_TICK_MS = 30;
const MOTOR0 = {
  pan: { max_rpm: 300, max_dps: 26, accel_ms: 80, decel_ms: 80, sign: 1 },
  tilt: { max_rpm: 300, max_dps: 24, accel_ms: 80, decel_ms: 80, sign: 1 }
};
function motorState(src) {
  const stations = {};
  for (const station of ['gunner', 'commander']) {
    const block = src && src[station] ? src[station] : {};
    stations[station] = {
      pan: { ...MOTOR0.pan, ...(block.pan || {}) },
      tilt: { ...MOTOR0.tilt, ...(block.tilt || {}) }
    };
  }
  if (src && src.pan && !src.gunner) {
    stations.gunner = {
      pan: { ...MOTOR0.pan, ...src.pan },
      tilt: { ...MOTOR0.tilt, ...(src.tilt || {}) }
    };
  }
  return stations;
}
const STICK0 = {
  speed: 1,
  sensitivity: 1,
  deadzone: 0.05,
  pan_gain: 1.4,
  tilt_gain: 1.1,
  nudge: 1.5,
  invert_pan: false,
  invert_tilt: false
};

function stickAxis(v, deadzone, sensitivity) {
  const mag = Math.abs(v);
  const dz = Math.min(0.95, Math.max(0, deadzone || 0));
  if (mag <= dz) return 0;
  const span = (mag - dz) / (1 - dz);
  const power = 1 / Math.max(0.2, sensitivity || 1);
  return Math.sign(v) * Math.pow(Math.min(1, span), power);
}

/**
 * Translucent Virtual 2-Axis Pan/Tilt Servo Joystick Overlay
 * Supports both mouse/touch drag thumbstick and precision directional nudge buttons.
 */
const ServoJoystickOverlay = ({
  label,
  pan,
  tilt,
  onMoveServo,
  onGrab,
  panLimits = { min: -90, max: 90 },
  tiltLimits = { min: -25, max: 45 },
  stick = STICK0,
  priority = false,
  blocked = false,
  compact = false
}) => {
  const padRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [knobPos, setKnobPos] = useState({ x: 0, y: 0 });
  const dragVectorRef = useRef({ vx: 0, vy: 0 });

  // Continuous servo slew while joystick is held off-center
  useEffect(() => {
    if (!dragging || blocked) return;
    const interval = setInterval(() => {
      const { vx, vy } = dragVectorRef.current;
      const panIn = stick.invert_pan ? -vx : vx;
      const tiltIn = stick.invert_tilt ? vy : -vy;
      const dPan = stickAxis(panIn, stick.deadzone, stick.sensitivity) * stick.pan_gain * stick.speed;
      const dTilt = stickAxis(tiltIn, stick.deadzone, stick.sensitivity) * stick.tilt_gain * stick.speed;
      if (dPan !== 0 || dTilt !== 0) onMoveServo(dPan, dTilt, true);
    }, STICK_TICK_MS);
    return () => clearInterval(interval);
  }, [dragging, blocked, onMoveServo, stick]);

  const updateStickFromEvent = useCallback((clientX, clientY) => {
    if (!padRef.current) return;
    const rect = padRef.current.getBoundingClientRect();
    const centerX = rect.left + rect.width / 2;
    const centerY = rect.top + rect.height / 2;
    const maxRadius = rect.width / 2 - (compact ? 10 : 14);

    let dx = clientX - centerX;
    let dy = clientY - centerY;
    const dist = Math.hypot(dx, dy);

    if (dist > maxRadius) {
      dx = (dx / dist) * maxRadius;
      dy = (dy / dist) * maxRadius;
    }

    setKnobPos({ x: dx, y: dy });
    dragVectorRef.current = { vx: dx / maxRadius, vy: dy / maxRadius };
  }, [compact]);

  useEffect(() => {
    if (!dragging) return;
    const handleMove = (e) => {
      const point = e.touches ? e.touches[0] : e;
      updateStickFromEvent(point.clientX, point.clientY);
    };
    const handleUp = () => {
      setDragging(false);
      setKnobPos({ x: 0, y: 0 });
      dragVectorRef.current = { vx: 0, vy: 0 };
      onMoveServo(0, 0, true);
    };

    window.addEventListener('mousemove', handleMove);
    window.addEventListener('mouseup', handleUp);
    window.addEventListener('touchmove', handleMove, { passive: false });
    window.addEventListener('touchend', handleUp);
    return () => {
      window.removeEventListener('mousemove', handleMove);
      window.removeEventListener('mouseup', handleUp);
      window.removeEventListener('touchmove', handleMove);
      window.removeEventListener('touchend', handleUp);
    };
  }, [dragging, updateStickFromEvent, onMoveServo]);

  const nudge = (dPan, dTilt) => {
    if (blocked) return;
    onGrab?.();
    const step = stick.nudge || 1.5;
    onMoveServo((stick.invert_pan ? -dPan : dPan) * step, (stick.invert_tilt ? -dTilt : dTilt) * step);
  };

  const startDrag = (e) => {
    if (blocked) return;
    e.preventDefault();
    onGrab?.();
    setDragging(true);
    const point = e.touches ? e.touches[0] : e;
    updateStickFromEvent(point.clientX, point.clientY);
  };

  const frame = compact ? 'w-[5.5rem] h-[5.5rem]' : 'w-28 h-28';
  const pad = compact ? 'w-16 h-16' : 'w-20 h-20';
  const knob = compact ? 'w-6 h-6' : 'w-7 h-7';

  return (
    <div className={`flex flex-col items-center gap-1.5 rounded-lg bg-black/55 backdrop-blur-md shadow-xl select-none ${compact ? 'p-2' : 'p-2.5'} ${priority ? 'border border-amber-400/80' : 'border border-slate-700/70'} ${blocked ? 'opacity-70' : ''}`}>
      <div className="flex items-center justify-between gap-3 whitespace-nowrap text-[10px] font-mono text-slate-400 px-0.5">
        <span className="text-amber-400 font-semibold tracking-wider">{label}</span>
        <span className={priority ? 'text-amber-300 font-semibold' : ''}>
          {blocked ? 'CMD' : priority ? 'PRIORITY' : 'SERVO'}
        </span>
      </div>
      {blocked && (
        <span className="text-[9px] font-mono text-amber-300 tracking-wide">COMMANDER HAS THE STICK</span>
      )}

      {/* Circular Drag Thumbstick + Directional Nudge Buttons */}
      <div className={`relative flex items-center justify-center ${frame}`}>
        {/* Nudge Up */}
        <button
          type="button"
          onClick={() => nudge(0, 1)}
          title="Tilt Up"
          className="absolute top-0 left-1/2 -translate-x-1/2 z-10 p-0.5 rounded bg-slate-800/80 hover:bg-amber-500/30 text-slate-300 hover:text-amber-300 border border-slate-700/80 transition"
        >
          <ChevronUp className="w-3.5 h-3.5" />
        </button>
        {/* Nudge Down */}
        <button
          type="button"
          onClick={() => nudge(0, -1)}
          title="Tilt Down"
          className="absolute bottom-0 left-1/2 -translate-x-1/2 z-10 p-0.5 rounded bg-slate-800/80 hover:bg-amber-500/30 text-slate-300 hover:text-amber-300 border border-slate-700/80 transition"
        >
          <ChevronDown className="w-3.5 h-3.5" />
        </button>
        {/* Nudge Left */}
        <button
          type="button"
          onClick={() => nudge(-1, 0)}
          title="Pan Left"
          className="absolute left-0 top-1/2 -translate-y-1/2 z-10 p-0.5 rounded bg-slate-800/80 hover:bg-amber-500/30 text-slate-300 hover:text-amber-300 border border-slate-700/80 transition"
        >
          <ChevronLeft className="w-3.5 h-3.5" />
        </button>
        {/* Nudge Right */}
        <button
          type="button"
          onClick={() => nudge(1, 0)}
          title="Pan Right"
          className="absolute right-0 top-1/2 -translate-y-1/2 z-10 p-0.5 rounded bg-slate-800/80 hover:bg-amber-500/30 text-slate-300 hover:text-amber-300 border border-slate-700/80 transition"
        >
          <ChevronRight className="w-3.5 h-3.5" />
        </button>

        {/* Analog Stick Base */}
        <div
          ref={padRef}
          onMouseDown={startDrag}
          onTouchStart={startDrag}
          className={`relative ${pad} touch-none rounded-full bg-slate-900/90 border border-slate-600/80 shadow-inner flex items-center justify-center ${blocked ? 'cursor-not-allowed' : 'cursor-grab active:cursor-grabbing'}`}
        >
          {/* Crosshair guide lines inside pad */}
          <div className="absolute w-full h-[1px] bg-slate-700/50 pointer-events-none" />
          <div className="absolute h-full w-[1px] bg-slate-700/50 pointer-events-none" />

          {/* Draggable Thumb Knob */}
          <div
            style={{
              transform: `translate(${knobPos.x}px, ${knobPos.y}px)`
            }}
            className={`${knob} rounded-full border-2 flex items-center justify-center transition-colors ${
              dragging
                ? 'bg-amber-500/90 border-amber-200 shadow-[0_0_12px_rgba(245,158,11,0.7)]'
                : 'bg-slate-700/95 border-slate-400 hover:border-amber-400'
            }`}
          >
            <div className="w-2 h-2 rounded-full bg-white/90" />
          </div>
        </div>
      </div>

      {/* Live Pan / Tilt Servo Readout */}
      <div className="w-full grid grid-cols-2 gap-1 pt-1 border-t border-slate-800 text-[10px] font-mono text-center">
        <div className="bg-slate-900/80 rounded px-1 py-0.5">
          <span className="text-slate-500 block text-[9px]">PAN</span>
          <span className="text-cyan-400 font-semibold">{pan.toFixed(1)}°</span>
        </div>
        <div className="bg-slate-900/80 rounded px-1 py-0.5">
          <span className="text-slate-500 block text-[9px]">TILT</span>
          <span className="text-cyan-400 font-semibold">{tilt.toFixed(1)}°</span>
        </div>
      </div>
    </div>
  );
};

const FEED_KINDS = [
  { id: 'usb', label: 'USB' },
  { id: 'file', label: 'VIDEO' },
  { id: 'rtsp', label: 'RTSP' }
];

function sourceForKind(kind, current, cameras) {
  if (kind === 'usb' && /^\d+$/.test(current)) return current;
  if (kind === 'rtsp' && /^rtsps?:\/\//.test(current)) return current;
  if (kind === 'file' && current && !/^rtsps?:\/\//.test(current) && !/^\d+$/.test(current)) return current;
  if (kind === 'usb') return cameras[0]?.index || '0';
  if (kind === 'file') return 'app/public/DJI_0342_h264.mp4';
  return 'rtsp://';
}

function FeedSources({ station, accent, feeds, setFeeds, cameras, active, onRefresh, onSaved, onGimbal }) {
  const draft = feeds?.[station];
  const on = accent === 'amber'
    ? 'bg-amber-500 text-black border-amber-300'
    : 'bg-cyan-500 text-black border-cyan-300';
  if (!draft) {
    return <span className="font-mono text-[10px] text-slate-500">Waiting for feed config…</span>;
  }
  const setOne = (sensor, patch) => {
    setFeeds((prev) => ({
      ...prev,
      [station]: { ...prev[station], [sensor]: { ...prev[station][sensor], ...patch } }
    }));
  };
  return (
    <div className="flex flex-col gap-2 font-mono text-xs">
      <div className="flex items-center justify-between">
        <span className="text-slate-300 font-semibold flex items-center gap-1.5">
          <Camera className="w-3.5 h-3.5" />
          VIDEO SOURCE
        </span>
        <button type="button" onClick={onRefresh} className="text-[10px] text-cyan-400 hover:underline">
          REFRESH CAMERAS
        </button>
      </div>
      {['eo', 'ir'].map((sensor) => {
        const row = draft[sensor];
        const live = active === sensor.toUpperCase();
        return (
          <div key={sensor} className="bg-slate-900/90 p-2 rounded border border-slate-800 flex flex-col gap-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[10px] text-slate-400">{sensor.toUpperCase()} FEED</span>
              {live && <span className="text-[9px] px-1 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40">LIVE</span>}
            </div>
            <div className="grid grid-cols-3 gap-1">
              {FEED_KINDS.map((kind) => (
                <button
                  key={kind.id}
                  type="button"
                  onClick={() => setOne(sensor, { kind: kind.id, source: sourceForKind(kind.id, row.source, cameras) })}
                  className={`py-1 rounded text-[10px] font-bold border transition ${
                    row.kind === kind.id ? on : 'bg-slate-950 text-slate-400 border-slate-800 hover:text-slate-200'
                  }`}
                >
                  {kind.label}
                </button>
              ))}
            </div>
            {row.kind === 'usb' ? (
              <select
                value={row.source}
                onChange={(e) => setOne(sensor, { source: e.target.value })}
                className="w-full bg-black border border-slate-700 rounded px-1.5 py-1 text-[11px] text-slate-200"
              >
                {cameras.map((cam) => (
                  <option key={cam.index} value={cam.index}>
                    {cam.index} · {cam.name}
                  </option>
                ))}
                {!cameras.some((cam) => cam.index === String(row.source)) && (
                  <option value={row.source}>{row.source}</option>
                )}
              </select>
            ) : (
              <input
                value={row.source}
                onChange={(e) => setOne(sensor, { source: e.target.value })}
                placeholder={row.kind === 'rtsp' ? 'rtsp://host:554/stream' : 'app/public/clip.mp4'}
                className="w-full bg-black border border-slate-700 rounded px-1.5 py-1 text-[11px] text-slate-200"
              />
            )}
            <button
              type="button"
              onClick={() => {
                api.source(station, sensor.toUpperCase(), row.kind, row.source)
                  .then(() => onSaved(`${station.toUpperCase()} ${sensor.toUpperCase()} → ${row.kind.toUpperCase()} ${row.source}`))
                  .catch((err) => onSaved(err.message || 'SOURCE REJECTED'));
              }}
              className={`w-full py-1 rounded border text-[10px] font-semibold ${
                accent === 'amber'
                  ? 'bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border-amber-500/50'
                  : 'bg-cyan-500/20 hover:bg-cyan-500/30 text-cyan-300 border-cyan-500/50'
              }`}
            >
              APPLY {sensor.toUpperCase()}
            </button>
            {row.kind === 'rtsp' && rtspHost(row.source) && (
              <button
                type="button"
                onClick={() => onGimbal(station, sensor, row.source)}
                className="w-full py-1 rounded border border-slate-600 bg-slate-950 text-[10px] font-semibold text-slate-200 hover:border-amber-400 hover:text-amber-300"
              >
                CONFIGURE GIMBAL
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}

const TRACK0 = {
  pan_sign: -1,
  tilt_sign: 1,
  on_target_deg: 1,
  pan: { kp: 2.51, ki: 0.13, kd: 0.1, deadband_deg: 0.28, max_dps: 116 },
  tilt: { kp: 7.93, ki: 0.67, kd: 1.16, deadband_deg: 0.49, max_dps: 120 }
};

function TrackKnob({ label, value, min, max, step, tone, onChange, readout }) {
  const shown = readout != null ? readout : (step >= 1 ? Number(value).toFixed(0) : Number(value).toFixed(2));
  const color = tone === 'cyan' ? 'text-cyan-400' : 'text-amber-400';
  const accent = tone === 'cyan' ? 'accent-cyan-400' : 'accent-amber-400';
  return (
    <label className="flex flex-col gap-1 bg-slate-900/90 p-2 rounded border border-slate-800">
      <span className="flex justify-between text-[10px] text-slate-400">
        <span>{label}</span>
        <span className={`${color} font-bold`}>{shown}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        className={`w-full cursor-pointer ${accent}`}
      />
    </label>
  );
}

function aimLine(on, aim) {
  if (!on) return 'IDLE';
  if (!aim) return 'NO LOCK';
  if (aim.onTarget) return 'ON TARGET';
  const pan = `${aim.pan >= 0 ? '+' : ''}${Number(aim.pan).toFixed(2)}`;
  const tilt = `${aim.tilt >= 0 ? '+' : ''}${Number(aim.tilt).toFixed(2)}`;
  return `ERR ${pan} / ${tilt}°`;
}

function holdLine(hold) {
  if (!hold) return '';
  if (hold.src === 'trk') return ` · VIT ${Number(hold.score).toFixed(2)}`;
  return ' · YOLO';
}

function TrackPane({ track, onTrack, gunnerTrace, cmdTrace, gunnerAi, cmdAi, gunnerAim, cmdAim, gunnerHold, cmdHold, onTrace }) {
  const setAxis = (axis, field, value) => {
    onTrack({ ...track, [axis]: { ...track[axis], [field]: value } });
  };
  const knobs = (axis, tone, title) => (
    <div className="flex flex-col gap-2">
      <span className={`font-mono text-xs font-bold tracking-wider ${tone === 'cyan' ? 'text-cyan-400' : 'text-amber-400'}`}>
        {title}
      </span>
      <TrackKnob label="KP  deg/s PER deg" tone={tone} min={0} max={10} step={0.01} value={track[axis].kp} onChange={(v) => setAxis(axis, 'kp', v)} />
      <TrackKnob label="KI" tone={tone} min={0} max={3} step={0.01} value={track[axis].ki} onChange={(v) => setAxis(axis, 'ki', v)} />
      <TrackKnob label="KD" tone={tone} min={0} max={2} step={0.01} value={track[axis].kd} onChange={(v) => setAxis(axis, 'kd', v)} />
      <TrackKnob label="DEADBAND (°)" tone={tone} min={0} max={3} step={0.01} value={track[axis].deadband_deg} onChange={(v) => setAxis(axis, 'deadband_deg', v)} />
      <TrackKnob label="MAX SPEED (°/s)" tone={tone} min={1} max={180} step={1} value={track[axis].max_dps} onChange={(v) => setAxis(axis, 'max_dps', v)} />
    </div>
  );
  const arm = (station, on, aiOn, label, aim, held) => (
    <div className="flex items-center justify-between gap-3 px-3 py-2 rounded-lg bg-black/40 border border-slate-800">
      <div className="flex flex-col">
        <span className="text-[11px] text-slate-200 font-bold">{label}</span>
        <span className="text-[10px] text-slate-500">{aimLine(on, aim)}{holdLine(on ? held : null)}{aiOn ? '' : ' · TURN AI ON'}</span>
      </div>
      <button
        type="button"
        disabled={!aiOn}
        onClick={() => onTrace(station, !on)}
        className={`px-3 py-1 rounded text-xs font-bold disabled:opacity-40 ${
          on ? 'bg-emerald-500 text-black' : 'bg-slate-800 text-slate-400 border border-slate-700'
        }`}
      >
        {on ? 'ON' : 'OFF'}
      </button>
    </div>
  );
  return (
    <section className="p-4 rounded-xl bg-[#0F1318] border border-[#1E242B] flex flex-col gap-4 font-mono text-xs">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-slate-200 font-semibold tracking-wider">AUTO TRACE GAINS</span>
          <span className="px-1.5 py-0.5 rounded bg-slate-900 border border-slate-700 text-[10px] text-cyan-300">VIT TRACK + PID</span>
        </div>
        <p className="text-[10px] text-slate-500 mt-1">
          VitTrack follows the locked patch between YOLO frames and reports a confidence. YOLO reseeds the box when the two disagree, and a low score stops the slew. The pixel PID then drives that center to the crosshair. If pan runs away from the box, switch the pan direction. Touching that station&apos;s joystick turns auto trace off.
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {arm('gunner', gunnerTrace, gunnerAi, 'GUNNER AUTO TRACE', gunnerAim, gunnerHold)}
        {arm('commander', cmdTrace, cmdAi, 'COMMANDER AUTO TRACE', cmdAim, cmdHold)}
      </div>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => onTrack({ ...track, pan_sign: track.pan_sign > 0 ? -1 : 1 })}
          className="px-3 py-1.5 rounded border border-slate-700 bg-slate-900 text-slate-200"
        >
          PAN {track.pan_sign > 0 ? 'TOWARD IMAGE RIGHT' : 'TOWARD IMAGE LEFT'}
        </button>
        <button
          type="button"
          onClick={() => onTrack({ ...track, tilt_sign: track.tilt_sign > 0 ? -1 : 1 })}
          className="px-3 py-1.5 rounded border border-slate-700 bg-slate-900 text-slate-200"
        >
          TILT {track.tilt_sign > 0 ? 'TOWARD IMAGE UP' : 'TOWARD IMAGE DOWN'}
        </button>
      </div>
      <div className="max-w-xl flex flex-col gap-1">
        <TrackKnob
          label="MIN CENTER ERROR (°)"
          tone="cyan"
          min={0}
          max={5}
          step={0.05}
          value={track.on_target_deg ?? 1}
          readout={`${Number(track.on_target_deg ?? 1).toFixed(2)}°`}
          onChange={(v) => onTrack({ ...track, on_target_deg: v })}
        />
        <span className="text-[10px] text-slate-500">
          Both axes stop when the detection center is within this many degrees of the crosshair.
        </span>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {knobs('pan', 'cyan', 'PAN AXIS')}
        {knobs('tilt', 'amber', 'TILT AXIS')}
      </div>
    </section>
  );
}

function StickPane({ sticks, onSticks }) {
  const column = (station, tone, title) => {
    const stick = { ...STICK0, ...sticks[station] };
    const color = tone === 'cyan' ? 'text-cyan-400' : 'text-amber-400';
    const set = (field, value) => {
      onSticks({ ...sticks, [station]: { ...stick, [field]: value } });
    };
    const perSec = (gain) => Math.round((gain * stick.speed * 1000) / STICK_TICK_MS);
    return (
      <div className="flex flex-col gap-2">
        <span className={`font-mono text-xs font-bold tracking-wider ${color}`}>{title}</span>
        <TrackKnob
          label="SLEW RATE"
          tone={tone}
          min={0.2}
          max={3}
          step={0.05}
          value={stick.speed}
          readout={`${Number(stick.speed).toFixed(2)}x`}
          onChange={(v) => set('speed', v)}
        />
        <TrackKnob
          label="SENSITIVITY"
          tone={tone}
          min={0.4}
          max={2.5}
          step={0.05}
          value={stick.sensitivity}
          onChange={(v) => set('sensitivity', v)}
        />
        <TrackKnob
          label="DEADZONE"
          tone={tone}
          min={0}
          max={0.35}
          step={0.01}
          value={stick.deadzone}
          readout={`${Math.round(stick.deadzone * 100)}%`}
          onChange={(v) => set('deadzone', v)}
        />
        <TrackKnob
          label="PAN GAIN"
          tone={tone}
          min={0.2}
          max={3}
          step={0.05}
          value={stick.pan_gain}
          onChange={(v) => set('pan_gain', v)}
        />
        <TrackKnob
          label="TILT GAIN"
          tone={tone}
          min={0.2}
          max={3}
          step={0.05}
          value={stick.tilt_gain}
          onChange={(v) => set('tilt_gain', v)}
        />
        <TrackKnob
          label="NUDGE STEP (°)"
          tone={tone}
          min={0.2}
          max={8}
          step={0.1}
          value={stick.nudge}
          readout={`${Number(stick.nudge).toFixed(1)}°`}
          onChange={(v) => set('nudge', v)}
        />
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => set('invert_pan', !stick.invert_pan)}
            className="flex-1 px-2 py-1.5 rounded border border-slate-700 bg-slate-900 text-slate-200"
          >
            PAN {stick.invert_pan ? 'REVERSED' : 'NORMAL'}
          </button>
          <button
            type="button"
            onClick={() => set('invert_tilt', !stick.invert_tilt)}
            className="flex-1 px-2 py-1.5 rounded border border-slate-700 bg-slate-900 text-slate-200"
          >
            TILT {stick.invert_tilt ? 'REVERSED' : 'NORMAL'}
          </button>
        </div>
        <span className="text-[10px] text-slate-500">
          FULL STICK {perSec(stick.pan_gain)}°/s PAN · {perSec(stick.tilt_gain)}°/s TILT
        </span>
      </div>
    );
  };
  return (
    <section className="p-4 rounded-xl bg-[#0F1318] border border-[#1E242B] flex flex-col gap-4 font-mono text-xs">
      <div>
        <span className="text-slate-200 font-semibold tracking-wider">JOYSTICK RESPONSE</span>
        <p className="text-[10px] text-slate-500 mt-1">
          Gunner and commander each have their own stick. Slew rate is the top speed at full deflection. Sensitivity 1.00 is linear; higher makes a small push move faster, lower stays finer near center. Deadzone ignores the middle of the stick. Arrow buttons step by the nudge size.
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {column('gunner', 'cyan', 'GUNNER STICK')}
        {column('commander', 'amber', 'COMMANDER STICK')}
      </div>
    </section>
  );
}

function MotorPane({ motors, onMotors, ports, onRefreshPorts }) {
  const column = (station, axis, tone, title) => {
    const block = motors[station] || {};
    const row = { ...MOTOR0[axis], ...block[axis] };
    const color = tone === 'cyan' ? 'text-cyan-400' : 'text-amber-400';
    const set = (field, value) => onMotors({
      ...motors,
      [station]: { ...block, [axis]: { ...row, [field]: value } }
    });
    const choose = (path) => onMotors({
      ...motors,
      [station]: { ...block, [axis]: { ...row, port: path } },
      reconnect: `${station}.${axis}`
    });
    const known = ports.some((item) => item.path === row.port);
    return (
      <div className="flex flex-col gap-2">
        <span className={`font-mono text-xs font-bold tracking-wider ${color}`}>{title}</span>
        <div className="flex items-center justify-between gap-2">
          <span className={row.connected ? 'text-emerald-400' : 'text-amber-400'}>
            {row.connected ? 'LINKED' : 'PORT MISSING'}
          </span>
        </div>
        <select
          value={row.port || ''}
          onChange={(event) => choose(event.target.value)}
          className="w-full px-2 py-1.5 rounded border border-slate-700 bg-slate-950 text-slate-100"
          style={{ colorScheme: 'dark' }}
        >
          <option value="">No port</option>
          {row.port && !known ? <option value={row.port}>{row.port.split('/').pop()} (missing)</option> : null}
          {ports.map((item) => (
            <option key={item.path} value={item.path}>
              {item.name}{item.present ? '' : ' (missing)'}
            </option>
          ))}
        </select>
        {row.error && !row.connected ? (
          <span className="text-[10px] text-rose-400 break-all">{row.error}</span>
        ) : null}
        <TrackKnob
          label="MAX RPM"
          tone={tone}
          min={30}
          max={600}
          step={10}
          value={row.max_rpm}
          readout={`${Math.round(row.max_rpm)} rpm`}
          onChange={(v) => set('max_rpm', v)}
        />
        <TrackKnob
          label="FULL STICK (°/s)"
          tone={tone}
          min={2}
          max={120}
          step={1}
          value={row.max_dps}
          readout={`${Number(row.max_dps).toFixed(0)}°/s = max rpm`}
          onChange={(v) => set('max_dps', v)}
        />
        <TrackKnob
          label="ACCEL (ms)"
          tone={tone}
          min={10}
          max={500}
          step={10}
          value={row.accel_ms}
          readout={`${Math.round(row.accel_ms)} ms`}
          onChange={(v) => set('accel_ms', v)}
        />
        <TrackKnob
          label="DECEL (ms)"
          tone={tone}
          min={10}
          max={500}
          step={10}
          value={row.decel_ms}
          readout={`${Math.round(row.decel_ms)} ms`}
          onChange={(v) => set('decel_ms', v)}
        />
        <button
          type="button"
          onClick={() => set('sign', row.sign >= 0 ? -1 : 1)}
          className="px-2 py-1.5 rounded border border-slate-700 bg-slate-900 text-slate-200"
        >
          SHAFT {row.sign >= 0 ? 'NORMAL' : 'REVERSED'}
        </button>
      </div>
    );
  };
  return (
    <section className="p-4 rounded-xl bg-[#0F1318] border border-[#1E242B] flex flex-col gap-4 font-mono text-xs">
      <div className="flex items-center justify-between gap-3">
        <span className="text-slate-200 font-semibold tracking-wider">MOTOR FOLLOW</span>
        <button
          type="button"
          onClick={onRefreshPorts}
          className="px-2 py-1.5 rounded border border-slate-700 bg-slate-900 text-slate-200"
        >
          REFRESH PORTS
        </button>
      </div>
      <p className="text-[10px] text-slate-500">
        Refresh reads the serial ports on this machine. Each shaft uses the same settings. Pick a port from the dropdown to connect it. No port leaves that shaft closed.
      </p>
      {['gunner', 'commander'].map((station) => (
        <div key={station} className="flex flex-col gap-3">
          <span className={`font-mono text-xs font-bold tracking-wider ${station === 'gunner' ? 'text-cyan-300' : 'text-amber-300'}`}>
            {station === 'gunner' ? 'GUNNER' : 'COMMANDER'}
          </span>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {column(station, 'pan', 'cyan', 'PAN')}
            {column(station, 'tilt', 'amber', 'TILT')}
          </div>
        </div>
      ))}
    </section>
  );
}

function rtspHost(source) {
  try {
    const host = new URL(source).hostname;
    return host || '';
  } catch {
    return '';
  }
}

function GimbalSlider({ label, readout, tone, min, max, step, value, disabled, onInput, onCommit, onDown, onUp, DownIcon, UpIcon }) {
  const accent = tone === 'cyan' ? 'accent-cyan-400' : tone === 'amber' ? 'accent-amber-400' : 'accent-emerald-400';
  const color = tone === 'cyan' ? 'text-cyan-400' : tone === 'amber' ? 'text-amber-400' : 'text-emerald-300';
  return (
    <div className="flex flex-col gap-1">
      <span className="flex items-baseline gap-2 text-[10px] min-w-0">
        <span className="truncate text-slate-500">{label}</span>
        <span className={`${color} font-bold shrink-0`}>{readout}</span>
      </span>
      <div className="flex items-center gap-1.5">
        <button type="button" disabled={disabled} onClick={onDown} className="p-1 rounded bg-slate-800 border border-slate-700 text-slate-200 disabled:opacity-50">
          <DownIcon className="w-3.5 h-3.5" />
        </button>
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          disabled={disabled}
          onChange={(e) => onInput(parseFloat(e.target.value))}
          onPointerUp={onCommit}
          onKeyUp={onCommit}
          className={`flex-1 cursor-pointer disabled:opacity-50 ${accent}`}
        />
        <button type="button" disabled={disabled} onClick={onUp} className="p-1 rounded bg-slate-800 border border-slate-700 text-slate-200 disabled:opacity-50">
          <UpIcon className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
}

function GimbalView({ host, sensor, saved, onMoved, onFollow }) {
  const sharedZoom = sensor === 'ir' ? saved?.zoomIr : saved?.zoom;
  const [pan, setPan] = useState(saved?.pan || 0);
  const [tilt, setTilt] = useState(saved?.tilt || 0);
  const [zoom, setZoom] = useState(sharedZoom || 1);
  const [follow, setFollow] = useState(!!saved?.follow);
  const [busy, setBusy] = useState(false);
  const [zoomBusy, setZoomBusy] = useState(false);
  const [followBusy, setFollowBusy] = useState(false);
  const editing = useRef(false);
  const aim = useRef({ pan: saved?.pan || 0, tilt: saved?.tilt || 0 });
  const zoomNow = useRef(sharedZoom || 1);
  const sentZoom = useRef(sharedZoom || 1);
  useEffect(() => {
    if (editing.current || busy || zoomBusy) return;
    const panNow = saved?.pan ?? 0;
    const tiltNow = saved?.tilt ?? 0;
    const zoomLevel = (sensor === 'ir' ? saved?.zoomIr : saved?.zoom) ?? 1;
    aim.current = { pan: panNow, tilt: tiltNow };
    zoomNow.current = zoomLevel;
    sentZoom.current = zoomLevel;
    setPan(panNow);
    setTilt(tiltNow);
    setZoom(zoomLevel);
    setFollow(!!saved?.follow);
  }, [saved?.pan, saved?.tilt, saved?.zoom, saved?.zoomIr, saved?.follow, saved?.rev, sensor, busy, zoomBusy]);
  const limits = {
    minPan: saved?.minPan ?? -90, maxPan: saved?.maxPan ?? 90,
    minTilt: saved?.minTilt ?? -90, maxTilt: saved?.maxTilt ?? 10
  };
  const send = (nextPan, nextTilt, save) => {
    editing.current = true;
    setBusy(true);
    api.gimbal(host, nextPan, nextTilt, save)
      .then((data) => onMoved(host, nextPan, nextTilt, save, null, data.gimbal))
      .catch((err) => onMoved(host, nextPan, nextTilt, false, err.message))
      .finally(() => {
        editing.current = false;
        setBusy(false);
      });
  };
  const showAim = (nextPan, nextTilt) => {
    editing.current = true;
    const panNow = +Math.min(limits.maxPan, Math.max(limits.minPan, nextPan)).toFixed(1);
    const tiltNow = +Math.min(limits.maxTilt, Math.max(limits.minTilt, nextTilt)).toFixed(1);
    aim.current = { pan: panNow, tilt: tiltNow };
    setPan(panNow);
    setTilt(tiltNow);
  };
  const step = (dPan, dTilt) => {
    showAim(aim.current.pan + dPan * 5, aim.current.tilt + dTilt * 5);
    send(aim.current.pan, aim.current.tilt, false);
  };
  const commitAim = () => send(aim.current.pan, aim.current.tilt, false);
  const slideZoom = (level) => {
    editing.current = true;
    const next = Math.min(30, Math.max(1, Math.round(level * 2) / 2));
    zoomNow.current = next;
    setZoom(next);
  };
  const commitZoom = () => {
    const next = zoomNow.current;
    if (next === sentZoom.current) {
      editing.current = false;
      return;
    }
    setZoomBusy(true);
    api.gimbalZoomTo(host, sensor, next)
      .then((data) => {
        const level = sensor === 'ir' ? data.gimbal?.zoomIr : data.gimbal?.zoom;
        sentZoom.current = level ?? next;
        onMoved(host, aim.current.pan, aim.current.tilt, false, null, data.gimbal);
      })
      .catch((err) => {
        zoomNow.current = sentZoom.current;
        setZoom(sentZoom.current);
        onMoved(host, aim.current.pan, aim.current.tilt, false, err.message);
      })
      .finally(() => {
        editing.current = false;
        setZoomBusy(false);
      });
  };
  const stepZoom = (dir) => {
    slideZoom(zoomNow.current + dir * 0.5);
    commitZoom();
  };
  const setMountFollow = (on) => {
    setFollowBusy(true);
    api.gimbalFollow(host, on)
      .then((data) => {
        setFollow(on);
        onFollow(host, on, data.gimbal);
      })
      .catch((err) => onMoved(host, pan, tilt, false, err.message))
      .finally(() => setFollowBusy(false));
  };
  return (
    <div className="flex flex-col gap-1.5 font-mono text-xs">
      <div className="grid grid-cols-3 gap-3">
        <GimbalSlider
          label="PAN"
          readout={`${pan.toFixed(1)}°`}
          tone="cyan"
          min={limits.minPan}
          max={limits.maxPan}
          step={0.5}
          value={pan}
          disabled={busy || zoomBusy}
          onInput={(value) => showAim(value, aim.current.tilt)}
          onCommit={commitAim}
          onDown={() => step(-1, 0)}
          onUp={() => step(1, 0)}
          DownIcon={ChevronLeft}
          UpIcon={ChevronRight}
        />
        <GimbalSlider
          label="TILT"
          readout={`${tilt.toFixed(1)}°`}
          tone="amber"
          min={limits.minTilt}
          max={limits.maxTilt}
          step={0.5}
          value={tilt}
          disabled={busy || zoomBusy}
          onInput={(value) => showAim(aim.current.pan, value)}
          onCommit={commitAim}
          onDown={() => step(0, -1)}
          onUp={() => step(0, 1)}
          DownIcon={ChevronDown}
          UpIcon={ChevronUp}
        />
        <GimbalSlider
          label="ZOOM"
          readout={`${zoom.toFixed(1)}×`}
          tone="green"
          min={1}
          max={30}
          step={0.5}
          value={zoom}
          disabled={busy || zoomBusy}
          onInput={slideZoom}
          onCommit={commitZoom}
          onDown={() => stepZoom(-1)}
          onUp={() => stepZoom(1)}
          DownIcon={Minus}
          UpIcon={Plus}
        />
      </div>
      <div className="flex items-center gap-2">
        <span className="text-[10px] text-slate-400 shrink-0">FOLLOW</span>
        <div className="flex gap-1">
          <button
            type="button"
            disabled={busy || zoomBusy || followBusy}
            onClick={() => setMountFollow(true)}
            className={`px-2 py-1 rounded text-[10px] font-bold disabled:opacity-50 ${
              follow ? 'bg-emerald-500 text-black' : 'bg-slate-800 text-slate-400 border border-slate-700'
            }`}
          >
            ENABLE
          </button>
          <button
            type="button"
            disabled={busy || zoomBusy || followBusy}
            onClick={() => setMountFollow(false)}
            className={`px-2 py-1 rounded text-[10px] font-bold disabled:opacity-50 ${
              follow ? 'bg-slate-800 text-slate-400 border border-slate-700' : 'bg-amber-500 text-black'
            }`}
          >
            DISABLE
          </button>
        </div>
        <span className="text-[10px] text-slate-500 truncate">
          {follow ? 'STAYS WITH THE MOUNT' : 'HOLDS ITS AIM'}
        </span>
        <button
          type="button"
          disabled={busy || zoomBusy}
          onClick={() => send(pan, tilt, true)}
          className="ml-auto px-2 py-1 rounded bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/40 text-[10px] font-semibold disabled:opacity-50"
        >
          SAVE
        </button>
      </div>
    </div>
  );
}

function GimbalPopup({ view, gimbals, onClose, onMoved, onFollow }) {
  const stored = (gimbals || []).find((row) => row.host === view.host) || {};
  return (
    <div className="fixed inset-0 z-50 bg-black" onClick={onClose}>
      <div className="relative w-full h-full" onClick={(e) => e.stopPropagation()}>
        <img
          src={`/stream/${view.station}/raw/${view.sensor}`}
          alt=""
          className="absolute inset-0 w-full h-full object-contain bg-black"
        />
        <div className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2">
          <svg width="72" height="72" viewBox="0 0 100 100" aria-hidden="true">
            <g stroke="#f8fafc" strokeWidth="2">
              <line x1="8" y1="50" x2="38" y2="50" />
              <line x1="62" y1="50" x2="92" y2="50" />
              <line x1="50" y1="8" x2="50" y2="38" />
              <line x1="50" y1="62" x2="50" y2="92" />
            </g>
            <circle cx="50" cy="50" r="1.4" fill="#f8fafc" />
          </svg>
        </div>
        <div className="absolute top-0 inset-x-0 flex items-center justify-between gap-3 px-3 py-2 bg-gradient-to-b from-black/75 to-transparent">
          <span className="font-mono text-xs font-bold text-amber-400 tracking-wider">
            {view.station.toUpperCase()} {view.sensor.toUpperCase()} · {view.host}
          </span>
          <button type="button" onClick={onClose} className="font-mono text-[11px] text-slate-200 hover:text-white">
            CLOSE
          </button>
        </div>
        <div className="absolute bottom-0 inset-x-0 px-3 pb-3 pt-10 bg-gradient-to-t from-black/85 via-black/55 to-transparent">
          <GimbalView host={view.host} sensor={view.sensor} saved={stored} onMoved={onMoved} onFollow={onFollow} />
        </div>
      </div>
    </div>
  );
}

/**
 * Main Fire Control & Turret HUD Application
 */
export default function App() {
  // Primary Top-Bar Navigation State ('COMMANDER' | 'GUNNER' | 'CONFIGURATION')
  const [activeTab, setActiveTab] = useState('GUNNER');
  const [eStopActive, setEStopActive] = useState(false);

  // ---------------- GUNNER STATION STATE ----------------
  const [gunnerSensor, setGunnerSensor] = useState('EO'); // 'EO' | 'IR'
  const [gunnerAiEnabled, setGunnerAiEnabled] = useState(true);
  const [gunnerTrace, setGunnerTrace] = useState(false);
  const [gunnerHold, setGunnerHold] = useState(null);
  const [gunnerAim, setGunnerAim] = useState<{ pan: number; tilt: number; onTarget: boolean } | null>(null);
  const [gunnerLockedTarget, setGunnerLockedTarget] = useState(null);
  const [gunnerServo, setGunnerServo] = useState({ pan: 0.0, tilt: 0.0 });
  const [gunnerOverride, setGunnerOverride] = useState(false);
  const [gunnerCalOffset, setGunnerCalOffset] = useState({ x: 0, y: 0 });
  const [gunnerHardwareSwitchArmed, setGunnerHardwareSwitchArmed] = useState(false);

  // ---------------- COMMANDER MMG STATION STATE ----------------
  const [cmdMmgSensor, setCmdMmgSensor] = useState('EO'); // 'EO' | 'IR'
  const [cmdMmgAiEnabled, setCmdMmgAiEnabled] = useState(true);
  const [cmdTrace, setCmdTrace] = useState(false);
  const [cmdHold, setCmdHold] = useState(null);
  const [cmdAim, setCmdAim] = useState<{ pan: number; tilt: number; onTarget: boolean } | null>(null);
  const [cmdMmgLockedTarget, setCmdMmgLockedTarget] = useState(null);
  const [cmdMmgServo, setCmdMmgServo] = useState({ pan: 0.0, tilt: 0.0 });
  const [cmdMmgCalOffset, setCmdMmgCalOffset] = useState({ x: 0, y: 0 });

  // Commander Weapon Safety & Firing State
  const [weaponSafetyUnlocked, setWeaponSafetyUnlocked] = useState(false);
  const [isFiringMmg, setIsFiringMmg] = useState(false);
  const [mmgAmmoCount, setMmgAmmoCount] = useState(250);

  // ---------------- CONFIGURATION & CALIBRATION STATE ----------------
  const [irPalette, setIrPalette] = useState('WHITE_HOT'); // 'WHITE_HOT' | 'BLACK_HOT' | 'IRONBOW'
  const [aiConfidenceThreshold, setAiConfidenceThreshold] = useState(0.75);
  const [track, setTrack] = useState(TRACK0);
  const [sticks, setSticks] = useState({ gunner: { ...STICK0 }, commander: { ...STICK0 } });
  const [motors, setMotors] = useState(motorState(null));
  const [motorPorts, setMotorPorts] = useState([]);
  const [configPane, setConfigPane] = useState('BORESIGHT');
  const [gunnerLimits, setGunnerLimits] = useState({ minPan: -120, maxPan: 120, minTilt: -20, maxTilt: 55 });
  const [cmdLimits, setCmdLimits] = useState({ minPan: -180, maxPan: 180, minTilt: -15, maxTilt: 65 });

  // Zeroing / Homing Animation States
  const [zeroingStatus, setZeroingStatus] = useState({
    gunner: 'IDLE', // 'IDLE' | 'HOMING' | 'COMPLETE'
    commander: 'IDLE'
  });
  const [configToast, setConfigToast] = useState(null);

  const [gunnerTargets, setGunnerTargets] = useState([]);
  const [cmdMmgTargets, setCmdMmgTargets] = useState([]);
  const [feeds, setFeeds] = useState(null);
  const [gimbals, setGimbals] = useState(null);
  const [gimbalView, setGimbalView] = useState(null);
  const [cameras, setCameras] = useState([]);
  const synced = useRef(false);

  useEffect(() => {
    let stop = false;
    let busy = false;
    const tick = () => {
      if (stop || busy) return;
      busy = true;
      api.state().then((s) => {
        if (stop || !s?.gunner) return;
        setEStopActive(s.estop);
        setWeaponSafetyUnlocked(s.safety);
        setIsFiringMmg(s.fire);
        setMmgAmmoCount(s.ammo);
        setGunnerServo(s.gunner.angle);
        setCmdMmgServo(s.commander.angle);
        setGunnerTargets(s.gunner.boxes || []);
        setCmdMmgTargets(s.commander.boxes || []);
        setGunnerLockedTarget(s.gunner.lock);
        setCmdMmgLockedTarget(s.commander.lock);
        setGunnerAiEnabled(s.gunner.ai);
        setCmdMmgAiEnabled(s.commander.ai);
        setGunnerTrace(!!s.gunner.trace);
        setCmdTrace(!!s.commander.trace);
        setGunnerHold(s.gunner.hold || null);
        setCmdHold(s.commander.hold || null);
        setGunnerAim(s.gunner.aim || null);
        setCmdAim(s.commander.aim || null);
        setGunnerSensor(s.gunner.sensor);
        setGunnerOverride(!!s.gunner.override);
        setCmdMmgSensor(s.commander.sensor);
        if (s.feeds) setFeeds((prev) => prev || s.feeds);
        if (s.gimbals) setGimbals((prev) => {
          if (!prev) return s.gimbals;
          return s.gimbals.map((row) => {
            const old = prev.find((item) => item.host === row.host);
            return old && (old.rev || 0) > (row.rev || 0) ? old : row;
          });
        });
        if (!synced.current && s.limits) {
          synced.current = true;
          setGunnerLimits(s.limits.gunner);
          setCmdLimits(s.limits.commander);
          setAiConfidenceThreshold(s.conf);
          if (s.track) {
            setTrack({
              ...TRACK0,
              ...s.track,
              on_target_deg: s.track.on_target_deg ?? TRACK0.on_target_deg,
              pan: { ...TRACK0.pan, ...(s.track.pan || {}) },
              tilt: { ...TRACK0.tilt, ...(s.track.tilt || {}) }
            });
          }
          if (s.sticks) {
            setSticks({
              gunner: { ...STICK0, ...s.sticks.gunner },
              commander: { ...STICK0, ...s.sticks.commander }
            });
          }
          if (s.motors) setMotors(motorState(s.motors));
        }
      }).catch(() => {}).finally(() => { busy = false; });
    };
    tick();
    const id = setInterval(tick, 200);
    return () => { stop = true; clearInterval(id); };
  }, []);

  const refreshCameras = useCallback(() => {
    api.cameras().then((c) => setCameras(c.cameras || [])).catch(() => {});
  }, []);

  useEffect(() => { refreshCameras(); }, [refreshCameras]);

  useEffect(() => {
    if (synced.current) api.limits('gunner', gunnerLimits);
  }, [gunnerLimits]);

  useEffect(() => {
    if (synced.current) api.limits('commander', cmdLimits);
  }, [cmdLimits]);

  const moveGunnerServo = useCallback((dPan, dTilt, coalesce) => { api.nudge('gunner', dPan, dTilt, 'gunner', coalesce); }, []);
  const moveGunnerFromCommander = useCallback((dPan, dTilt, coalesce) => { api.nudge('gunner', dPan, dTilt, 'commander', coalesce); }, []);
  const moveCmdMmgServo = useCallback((dPan, dTilt, coalesce) => { api.nudge('commander', dPan, dTilt, 'commander', coalesce); }, []);
  const armTrace = useCallback((station, on) => {
    if (station === 'gunner') setGunnerTrace(on);
    else setCmdTrace(on);
    api.trace(station, on);
  }, []);
  const saveTrack = useCallback((next) => {
    setTrack(next);
    api.track(next);
  }, []);
  const saveSticks = useCallback((next) => {
    setSticks(next);
    api.sticks(next);
  }, []);
  const saveMotors = useCallback((next) => {
    const { reconnect, ...rest } = next;
    setMotors(motorState(rest));
    api.motors(next).then((data) => {
      if (data && data.motors) setMotors(motorState(data.motors));
    }).catch((err) => {
      setConfigToast(err.message || 'MOTOR PORT FAILED');
      setTimeout(() => setConfigToast(null), 2600);
    });
  }, []);
  const refreshMotorPorts = useCallback(() => {
    api.motorPorts().then((data) => setMotorPorts(data.ports || [])).catch(() => setMotorPorts([]));
  }, []);

  const triggerAutoZero = (station) => {
    if (eStopActive) {
      setConfigToast('CANNOT ZERO: MASTER E-STOP ENGAGED');
      setTimeout(() => setConfigToast(null), 2600);
      return;
    }
    const which = station === 'GUNNER' ? 'gunner' : station === 'COMMANDER' ? 'commander' : 'ALL';
    api.zero(which);

    if (station === 'GUNNER' || station === 'ALL') {
      setZeroingStatus((prev) => ({ ...prev, gunner: 'HOMING' }));
      setTimeout(() => {
        setZeroingStatus((prev) => ({ ...prev, gunner: 'COMPLETE' }));
        setTimeout(() => setZeroingStatus((prev) => ({ ...prev, gunner: 'IDLE' })), 2500);
      }, 900);
    }

    if (station === 'COMMANDER' || station === 'ALL') {
      setZeroingStatus((prev) => ({ ...prev, commander: 'HOMING' }));
      setTimeout(() => {
        setZeroingStatus((prev) => ({ ...prev, commander: 'COMPLETE' }));
        setTimeout(() => setZeroingStatus((prev) => ({ ...prev, commander: 'IDLE' })), 2500);
      }, 1100);
    }

    setConfigToast(
      station === 'ALL'
        ? 'EXECUTING DUAL-TURRET SERVO ZERO HOMING...'
        : `HOMING ${station} TURRET TO 0.0° AZM / 0.0° ELV...`
    );
    setTimeout(() => setConfigToast(null), 2800);
  };

  const activeGunnerTargetObj = gunnerTargets.find((t) => t.id === gunnerLockedTarget);
  const activeCmdTargetObj = cmdMmgTargets.find((t) => t.id === cmdMmgLockedTarget);
  const noteSource = (msg) => {
    setConfigToast(msg);
    setTimeout(() => setConfigToast(null), 2600);
  };
  const openGimbal = (station, sensor, source) => {
    const host = rtspHost(source);
    if (!host) return;
    setGimbalView({ station, sensor, host });
  };
  const keepGimbal = (host, row) => {
    if (!row) return;
    setGimbals((prev) => {
      const list = prev || [];
      if (!list.some((item) => item.host === host)) return [...list, row];
      return list.map((item) => (item.host === host ? { ...item, ...row } : item));
    });
  };
  const noteGimbal = (host, pan, tilt, save, error, row) => {
    if (error) {
      noteSource(error);
      return;
    }
    keepGimbal(host, row);
    if (save) noteSource(`SAVED ${host} VIEW  PAN ${pan.toFixed(1)}°  TILT ${tilt.toFixed(1)}°`);
  };
  const noteFollow = (host, on, row) => {
    keepGimbal(host, row);
    noteSource(on ? `MOUNT FOLLOW ON  ${host}` : `MOUNT FOLLOW OFF  ${host}`);
  };

  return (
    <div className="w-full h-full min-h-0 min-w-0 overflow-hidden flex flex-col bg-[#0A0C0E] text-slate-100 font-sans select-none">
      {/* ==================== SLIM TOP NAVIGATION BAR (44px) ==================== */}
      <header className="h-[44px] shrink-0 min-w-0 px-2 lg:px-3 bg-[#0D1014] border-b border-[#1E242B] flex items-center justify-between gap-2 z-30 overflow-hidden">
        {/* Left: System Status Telemetry */}
        <div className="flex items-center gap-3 text-[11px] font-mono">
          <div className="flex items-center gap-1.5">
            <span
              className={`w-2 h-2 rounded-full ${
                eStopActive ? 'bg-red-500 animate-ping' : 'bg-emerald-400 animate-pulse'
              }`}
            />
            <span className="font-bold tracking-wider text-slate-200">
              FCS-CORE // {eStopActive ? <span className="text-red-400">HALTED</span> : <span className="text-emerald-400">ACTIVE</span>}
            </span>
          </div>
          <span className="hidden lg:inline text-slate-600">|</span>
          <span className="hidden lg:inline text-slate-400">
            BUS: <strong className="text-cyan-400">28.4V</strong>
          </span>
          <span className="hidden lg:inline text-slate-400">
            LAT: <strong className="text-slate-200">4ms</strong>
          </span>
        </div>

        {/* Center: 3 Primary Navigation Tabs */}
        <nav className="flex items-center gap-1 min-w-0 bg-[#13171D] p-1 rounded border border-[#1E242B]">
          {[
            { id: 'COMMANDER', label: 'COMMANDER', icon: Shield },
            { id: 'GUNNER', label: 'GUNNER', icon: Crosshair },
            { id: 'CONFIGURATION', label: 'CONFIGURATION', icon: Settings }
          ].map((tab) => {
            const Icon = tab.icon;
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center gap-1.5 px-2 lg:px-3 py-1 rounded text-xs font-mono font-semibold tracking-wider transition-all ${
                  isActive
                    ? 'bg-amber-500 text-black shadow-[0_0_12px_rgba(245,158,11,0.4)]'
                    : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/70'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>

        {/* Right: Master E-Stop / System Safe Indicator */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => { const next = !eStopActive; setEStopActive(next); api.estop(next); }}
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-[11px] font-mono font-bold border transition ${
              eStopActive
                ? 'bg-red-600 text-white border-red-400 shadow-[0_0_15px_rgba(239,68,68,0.65)]'
                : 'bg-slate-900 text-slate-300 border-slate-700 hover:border-red-500/70 hover:text-red-400'
            }`}
          >
            <AlertTriangle className="w-3.5 h-3.5" />
            <span className="hidden lg:inline">{eStopActive ? 'E-STOP ENGAGED (RESET)' : 'SYS SAFE // E-STOP'}</span>
            <span className="lg:hidden">{eStopActive ? 'RESET' : 'E-STOP'}</span>
          </button>
        </div>
      </header>

      {/* ==================== MAIN CONTENT VIEWPORT (95%+ AREA) ==================== */}
      <main className="relative flex-1 w-full min-h-0 min-w-0 overflow-hidden">
        {/* =====================================================================
            TAB 1: GUNNER VIEW (FULL-BLEED MAXIMIZED CAMERA VIEWPORT)
           ===================================================================== */}
        {activeTab === 'GUNNER' && (
          <div className="relative w-full h-full min-h-0 min-w-0">
            {/* Full-Viewport Primary Gunner Camera Feed */}
            <TacticalCameraFeed
              title="GUNNER PRIMARY OPTICS"
              streamUrl="/stream/gunner"
              targets={gunnerTargets}
              lockedTargetId={gunnerLockedTarget}
              onSelectTarget={(id) => api.lock('gunner', id)}
              onPick={(x, y) => api.pick('gunner', x, y)}
              panAngle={gunnerServo.pan}
              tiltAngle={gunnerServo.tilt}
              reticleOffset={gunnerCalOffset}
            />

            {/* Top-Left Floating HUD Pill: EO / IR Sensor Mode Switcher */}
            <div className="absolute top-3 left-3 z-20 flex flex-col gap-2">
              <div className="flex items-center gap-1 p-1 rounded-lg bg-black/60 backdrop-blur-md border border-slate-700/80 shadow-lg">
                <span className="px-2 text-[10px] font-mono text-slate-400">OPTICS:</span>
                <button
                  type="button"
                  onClick={() => api.sensor('gunner', 'EO')}
                  className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-mono font-semibold transition ${
                    gunnerSensor === 'EO'
                      ? 'bg-cyan-500 text-black shadow-[0_0_10px_rgba(6,182,212,0.5)]'
                      : 'text-slate-300 hover:bg-slate-800'
                  }`}
                >
                  <Eye className="w-3.5 h-3.5" />
                  <span>EO (OPTICAL)</span>
                </button>
                <button
                  type="button"
                  onClick={() => api.sensor('gunner', 'IR')}
                  className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-mono font-semibold transition ${
                    gunnerSensor === 'IR'
                      ? 'bg-amber-500 text-black shadow-[0_0_10px_rgba(245,158,11,0.5)]'
                      : 'text-slate-300 hover:bg-slate-800'
                  }`}
                >
                  <Flame className="w-3.5 h-3.5" />
                  <span>IR (THERMAL)</span>
                </button>
              </div>

              {/* Active Target Lock Telemetry Pill */}
              {gunnerAiEnabled && activeGunnerTargetObj && (
                <div className="p-2.5 rounded-lg bg-black/60 backdrop-blur-md border border-red-500/60 shadow-lg font-mono text-xs max-w-[250px]">
                  <div className="flex items-center justify-between text-red-400 font-bold mb-1">
                    <span className="flex items-center gap-1.5">
                      <Target className="w-3.5 h-3.5 animate-pulse" />
                      {gunnerTrace ? (gunnerAim?.onTarget ? 'ON TARGET' : 'TRACING') : 'LOCKED'}: {activeGunnerTargetObj.id}
                    </span>
                    <button
                      type="button"
                      onClick={() => api.lock('gunner', null)}
                      className="text-[10px] px-1.5 py-0.5 rounded bg-red-950/80 text-red-300 hover:bg-red-800"
                    >
                      DROP
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-x-3 gap-y-0.5 text-[11px] text-slate-300">
                    <span className="text-slate-500">CLASS:</span>
                    <span className="text-right font-semibold">{activeGunnerTargetObj.label}</span>
                    <span className="text-slate-500">CONF:</span>
                    <span className="text-right text-cyan-400">
                      {Math.round(activeGunnerTargetObj.confidence * 100)}%
                    </span>
                  </div>
                </div>
              )}
            </div>

            {/* Top-Right Floating HUD Pill: AI Detection Stream Toggle + Quick Target Selector */}
            <div className="absolute top-3 right-3 z-20 flex flex-col items-end gap-2">
              <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-black/60 backdrop-blur-md border border-slate-700/80 shadow-lg">
                <Cpu className="w-3.5 h-3.5 text-cyan-400" />
                <span className="text-[11px] font-mono text-slate-300">AI DETECTION STREAM:</span>
                <button
                  type="button"
                  onClick={() => api.ai('gunner', !gunnerAiEnabled)}
                  className={`px-2.5 py-0.5 rounded text-xs font-mono font-bold transition ${
                    gunnerAiEnabled
                      ? 'bg-emerald-500 text-black shadow-[0_0_10px_rgba(16,185,129,0.5)]'
                      : 'bg-slate-800 text-slate-400 border border-slate-700'
                  }`}
                >
                  {gunnerAiEnabled ? 'ON' : 'OFF'}
                </button>
              </div>
              <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-black/60 backdrop-blur-md border border-slate-700/80 shadow-lg">
                <Crosshair className="w-3.5 h-3.5 text-emerald-400" />
                <span className="text-[11px] font-mono text-slate-300">AUTO TRACE:</span>
                <button
                  type="button"
                  disabled={!gunnerAiEnabled || gunnerOverride}
                  onClick={() => armTrace('gunner', !gunnerTrace)}
                  className={`px-2.5 py-0.5 rounded text-xs font-mono font-bold transition disabled:opacity-40 ${
                    gunnerTrace
                      ? 'bg-emerald-500 text-black shadow-[0_0_10px_rgba(16,185,129,0.5)]'
                      : 'bg-slate-800 text-slate-400 border border-slate-700'
                  }`}
                >
                  {gunnerOverride ? 'CMD' : gunnerTrace ? (gunnerHold?.src === 'trk' ? 'ON · VIT' : 'ON · YOLO') : 'OFF'}
                </button>
              </div>

              {/* Compact Target Selection List (Click target on video OR pick from list) */}
              {(gunnerAiEnabled || gunnerTargets.some((t) => t.id === 'C1')) && (
                <div className="flex flex-col gap-1 p-2 rounded-lg bg-black/55 backdrop-blur-md border border-slate-700/70 font-mono text-[11px] min-w-[205px]">
                  <div className="text-[10px] text-slate-400 flex items-center justify-between px-1">
                    <span>DETECTED TARGETS</span>
                    <span className="text-cyan-400">{gunnerTargets.length} ACT</span>
                  </div>
                  {gunnerTrace && (
                    <span className="text-[9px] text-emerald-400 px-1">
                      {gunnerLockedTarget ? 'SLEWING SELECTED TARGET TO CENTER' : 'SELECT A TARGET TO TRACE'}
                    </span>
                  )}
                  {gunnerTargets.map((t) => {
                    const selected = gunnerLockedTarget === t.id;
                    return (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => (t.id === 'C1' ? api.pick('gunner') : api.lock('gunner', selected ? null : t.id))}
                        className={`flex items-center justify-between px-2 py-1 rounded text-left transition ${
                          selected
                            ? 'bg-red-500/25 border border-red-500/80 text-white'
                            : 'bg-slate-900/70 hover:bg-slate-800 text-slate-300 border border-transparent'
                        }`}
                      >
                        <span className="font-semibold">
                          {selected ? '◉ ' : '○ '}
                          {t.id} · {t.label}
                        </span>
                        <span className="text-[10px] text-amber-400">{Math.round(t.confidence * 100)}%</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Bottom-Left Status Badge: Hardware-Only Trigger Notice (NO Software Fire Button) */}
            <div className="absolute bottom-3 left-3 z-20 flex items-center gap-2.5 px-3 py-2 rounded-lg bg-black/65 backdrop-blur-md border border-slate-700/80 shadow-lg font-mono">
              <div
                className={`p-1.5 rounded ${
                  gunnerHardwareSwitchArmed
                    ? 'bg-amber-500/20 text-amber-400 border border-amber-500/50'
                    : 'bg-slate-800 text-slate-400'
                }`}
              >
                <Zap className="w-4 h-4" />
              </div>
              <div className="flex flex-col">
                <span className="text-[10px] text-slate-400 tracking-wider">
                  FIRING CONTROL: EXTERNAL PHYSICAL SWITCH ONLY
                </span>
                <div className="flex items-center gap-2 mt-0.5">
                  <span
                    className={`text-xs font-bold ${
                      gunnerHardwareSwitchArmed ? 'text-amber-400' : 'text-emerald-400'
                    }`}
                  >
                    HW TRIGGER: {gunnerHardwareSwitchArmed ? 'ARMED BY GRIP SWITCH' : 'HARDWARE SAFE'}
                  </span>
                  {/* Small simulation toggle to test external physical switch telemetry */}
                  <button
                    type="button"
                    onClick={() => setGunnerHardwareSwitchArmed((p) => !p)}
                    className="text-[9px] px-1.5 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-600"
                    title="Simulate external physical grip switch state"
                  >
                    SIM HW-SW
                  </button>
                </div>
              </div>
            </div>

            {/* Bottom-Right Floating Translucent 2-Axis Pan/Tilt Servo Joystick */}
            <div className="absolute bottom-3 right-3 z-20">
              <ServoJoystickOverlay
                label="GUNNER GIMBAL"
                pan={gunnerServo.pan}
                tilt={gunnerServo.tilt}
                onMoveServo={moveGunnerServo}
                onGrab={() => { if (gunnerTrace) armTrace('gunner', false); }}
                panLimits={{ min: gunnerLimits.minPan, max: gunnerLimits.maxPan }}
                tiltLimits={{ min: gunnerLimits.minTilt, max: gunnerLimits.maxTilt }}
                stick={sticks.gunner}
                blocked={gunnerOverride}
              />
            </div>
          </div>
        )}

        {/* =====================================================================
            TAB 2: COMMANDER VIEW (50% / 50% SPLIT SCREEN + FIRE INTERLOCK)
           ===================================================================== */}
        {activeTab === 'COMMANDER' && (
          <div className="relative w-full h-full min-h-0 min-w-0 grid grid-rows-2 lg:grid-rows-1 lg:grid-cols-2 divide-y lg:divide-y-0 lg:divide-x divide-[#1E242B]">
            {/* ---------------- LEFT PANE (50%): GUNNER FEED + PRIORITY STICK ---------------- */}
            <div className="relative w-full h-full min-h-0 min-w-0 overflow-hidden">
              <TacticalCameraFeed
                title={`GUNNER FEED [${gunnerSensor}]`}
                streamUrl="/stream/gunner"
                targets={gunnerTargets}
                lockedTargetId={gunnerLockedTarget}
                panAngle={gunnerServo.pan}
                tiltAngle={gunnerServo.tilt}
                reticleOffset={gunnerCalOffset}
                isReadOnly
              />

              <div className="absolute top-3 left-3 z-20 flex flex-col gap-1.5">
                <div className="flex items-center gap-1 p-1 rounded-lg bg-black/60 backdrop-blur-md border border-slate-700/80 shadow-lg">
                  <span className="px-2 text-[10px] font-mono text-slate-400">OPTICS:</span>
                  <button
                    type="button"
                    onClick={() => api.sensor('gunner', 'EO')}
                    className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-mono font-semibold transition ${
                      gunnerSensor === 'EO'
                        ? 'bg-cyan-500 text-black shadow-[0_0_10px_rgba(6,182,212,0.5)]'
                        : 'text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    <Eye className="w-3.5 h-3.5" />
                    <span>EO</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => api.sensor('gunner', 'IR')}
                    className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-mono font-semibold transition ${
                      gunnerSensor === 'IR'
                        ? 'bg-amber-500 text-black shadow-[0_0_10px_rgba(245,158,11,0.5)]'
                        : 'text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    <Flame className="w-3.5 h-3.5" />
                    <span>IR</span>
                  </button>
                </div>
                <div className="flex items-center gap-2 px-2.5 py-1 rounded bg-black/60 backdrop-blur-md border border-slate-700/80 font-mono text-[11px] w-fit">
                  <Radio className={`w-3.5 h-3.5 ${gunnerOverride ? 'text-amber-400' : 'text-cyan-400'} animate-pulse`} />
                  <span className="text-slate-200 font-semibold">GUNNER SYNC</span>
                  <span className="px-1.5 py-0.2 rounded bg-slate-800 text-slate-300 text-[10px]">
                    AI:{gunnerAiEnabled ? 'ON' : 'OFF'} · {gunnerOverride ? 'CMD OWNS STICK' : 'GUNNER STICK READY'}
                  </span>
                </div>
                {gunnerAiEnabled && activeGunnerTargetObj && (
                  <div className="px-2.5 py-1 rounded bg-black/60 backdrop-blur-md border border-red-500/50 font-mono text-[11px] text-red-300 w-fit">
                    GUNNER LOCK: <strong>{activeGunnerTargetObj.id}</strong> ({Math.round(activeGunnerTargetObj.confidence * 100)}%)
                  </div>
                )}
              </div>

              <div className="absolute bottom-3 left-3 z-20">
                <ServoJoystickOverlay
                  label="GUNNER GIMBAL"
                  priority
                  pan={gunnerServo.pan}
                  tilt={gunnerServo.tilt}
                  onMoveServo={moveGunnerFromCommander}
                  onGrab={() => { if (gunnerTrace) armTrace('gunner', false); }}
                  panLimits={{ min: gunnerLimits.minPan, max: gunnerLimits.maxPan }}
                  tiltLimits={{ min: gunnerLimits.minTilt, max: gunnerLimits.maxTilt }}
                  stick={sticks.commander}
                />
              </div>
            </div>

            {/* ---------------- RIGHT PANE (50%): COMMANDER MMG FEED ---------------- */}
            <div className="relative w-full h-full min-h-0 min-w-0 overflow-hidden">
              <TacticalCameraFeed
                title={`COMMANDER MMG [${cmdMmgSensor}]`}
                streamUrl="/stream/commander"
                targets={cmdMmgTargets}
                lockedTargetId={cmdMmgLockedTarget}
                onSelectTarget={(id) => api.lock('commander', id)}
                onPick={(x, y) => api.pick('commander', x, y)}
                panAngle={cmdMmgServo.pan}
                tiltAngle={cmdMmgServo.tilt}
                reticleOffset={cmdMmgCalOffset}
                isFiring={isFiringMmg}
              />

              <div className="absolute top-3 left-3 z-20 flex flex-col gap-1.5">
                <div className="flex items-center gap-1 p-1 rounded-lg bg-black/60 backdrop-blur-md border border-slate-700/80 shadow-lg">
                  <span className="px-2 text-[10px] font-mono text-slate-400">OPTICS:</span>
                  <button
                    type="button"
                    onClick={() => api.sensor('commander', 'EO')}
                    className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-mono font-semibold transition ${
                      cmdMmgSensor === 'EO'
                        ? 'bg-cyan-500 text-black shadow-[0_0_10px_rgba(6,182,212,0.5)]'
                        : 'text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    <Eye className="w-3.5 h-3.5" />
                    <span>EO</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => api.sensor('commander', 'IR')}
                    className={`flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-mono font-semibold transition ${
                      cmdMmgSensor === 'IR'
                        ? 'bg-amber-500 text-black shadow-[0_0_10px_rgba(245,158,11,0.5)]'
                        : 'text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    <Flame className="w-3.5 h-3.5" />
                    <span>IR</span>
                  </button>
                </div>
                {cmdMmgAiEnabled && activeCmdTargetObj && (
                  <div className="px-2.5 py-1 rounded bg-black/65 backdrop-blur-md border border-red-500/60 font-mono text-[11px] text-red-300 flex items-center gap-2 w-fit">
                    <span>
                      MMG LOCK: <strong>{activeCmdTargetObj.id}</strong> ({Math.round(activeCmdTargetObj.confidence * 100)}%)
                    </span>
                    <button
                      type="button"
                      onClick={() => api.lock('commander', null)}
                      className="text-[9px] px-1 rounded bg-red-950 text-red-200 hover:bg-red-800"
                    >
                      X
                    </button>
                  </div>
                )}
              </div>

              {/* Top-Right MMG AI Detection Stream Toggle + Target Selector */}
              <div className="absolute top-3 right-3 z-20 flex flex-col items-end gap-1.5">
                <div className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-black/60 backdrop-blur-md border border-slate-700/80 font-mono text-[11px]">
                  <span className="text-slate-300">MMG AI:</span>
                  <button
                    type="button"
                    onClick={() => api.ai('commander', !cmdMmgAiEnabled)}
                    className={`px-2 py-0.5 rounded font-bold transition ${
                      cmdMmgAiEnabled ? 'bg-emerald-500 text-black' : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {cmdMmgAiEnabled ? 'ON' : 'OFF'}
                  </button>
                  <span className="text-slate-500">TRACE:</span>
                  <button
                    type="button"
                    disabled={!cmdMmgAiEnabled}
                    onClick={() => armTrace('commander', !cmdTrace)}
                    className={`px-2 py-0.5 rounded font-bold transition disabled:opacity-40 ${
                      cmdTrace ? 'bg-emerald-500 text-black' : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {cmdTrace ? (cmdHold?.src === 'trk' ? 'ON · VIT' : 'ON · YOLO') : 'OFF'}
                  </button>
                </div>

                {(cmdMmgAiEnabled || cmdMmgTargets.some((t) => t.id === 'C1')) && (
                  <div className="flex flex-col gap-1 p-1.5 rounded bg-black/55 backdrop-blur-md border border-slate-700/70 font-mono text-[10px]">
                    {cmdMmgTargets.map((t) => {
                      const isSel = cmdMmgLockedTarget === t.id;
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => (t.id === 'C1' ? api.pick('commander') : api.lock('commander', isSel ? null : t.id))}
                          className={`px-2 py-0.5 rounded text-left transition ${
                            isSel
                              ? 'bg-red-500/30 border border-red-500 text-white'
                              : 'bg-slate-900/70 text-slate-300 hover:bg-slate-800'
                          }`}
                        >
                          {isSel ? '◉ ' : '○ '}
                          {t.id} ({Math.round(t.confidence * 100)}%)
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Bottom-Right MMG Pan/Tilt Joystick Overlay */}
              <div className="absolute bottom-3 right-3 z-20">
                <ServoJoystickOverlay
                  label="MMG TURRET"
                  pan={cmdMmgServo.pan}
                  tilt={cmdMmgServo.tilt}
                  onMoveServo={moveCmdMmgServo}
                  onGrab={() => { if (cmdTrace) armTrace('commander', false); }}
                  panLimits={{ min: cmdLimits.minPan, max: cmdLimits.maxPan }}
                  tiltLimits={{ min: cmdLimits.minTilt, max: cmdLimits.maxTilt }}
                  stick={sticks.commander}
                />
              </div>
            </div>

            {/* ---------------- BOTTOM-CENTER FLOATING WEAPON SAFETY & FIRE BAR ---------------- */}
            <div className="absolute bottom-3 left-1/2 -translate-x-1/2 z-30 flex items-center gap-3 px-3.5 py-2 rounded-xl bg-black/75 backdrop-blur-lg border border-slate-700/90 shadow-2xl font-mono">
              {/* Guarded Weapon Safety Lock / Unlock Toggle */}
              <div className="flex items-center gap-2">
                <span className="text-[10px] text-slate-400 hidden sm:inline">MMG SAFETY:</span>
                <button
                  type="button"
                  disabled={eStopActive}
                  onClick={() => api.safety(!weaponSafetyUnlocked)}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold border transition-all ${
                    weaponSafetyUnlocked
                      ? 'bg-amber-500/20 text-amber-300 border-amber-400 shadow-[0_0_12px_rgba(245,158,11,0.35)]'
                      : 'bg-slate-900 text-slate-300 border-slate-600 hover:border-slate-400'
                  } disabled:opacity-40`}
                >
                  {weaponSafetyUnlocked ? (
                    <>
                      <Unlock className="w-3.5 h-3.5 text-amber-400" />
                      <span>UNLOCKED</span>
                    </>
                  ) : (
                    <>
                      <Lock className="w-3.5 h-3.5 text-emerald-400" />
                      <span>LOCKED</span>
                    </>
                  )}
                </button>
              </div>

              {/* Fire MMG Action Button (Enabled ONLY when Safety is UNLOCKED) */}
              <button
                type="button"
                disabled={!weaponSafetyUnlocked || eStopActive || mmgAmmoCount <= 0}
                onMouseDown={() => weaponSafetyUnlocked && !eStopActive && api.fire(true)}
                onMouseUp={() => api.fire(false)}
                onMouseLeave={() => api.fire(false)}
                onTouchStart={(e) => {
                  e.preventDefault();
                  if (weaponSafetyUnlocked && !eStopActive) api.fire(true);
                }}
                onTouchEnd={() => api.fire(false)}
                className={`flex items-center gap-2 px-5 py-2 rounded-lg text-xs font-extrabold tracking-wider border transition-all ${
                  !weaponSafetyUnlocked || eStopActive
                    ? 'bg-slate-900/90 text-slate-600 border-slate-800 cursor-not-allowed'
                    : isFiringMmg
                    ? 'bg-red-600 text-white border-red-300 scale-95 shadow-[0_0_24px_rgba(239,68,68,0.9)]'
                    : 'bg-red-600/90 hover:bg-red-500 text-white border-red-400 shadow-[0_0_15px_rgba(239,68,68,0.5)] cursor-pointer'
                }`}
              >
                <Flame className={`w-4 h-4 ${isFiringMmg ? 'animate-bounce' : ''}`} />
                <span>{isFiringMmg ? 'FIRING MMG...' : 'FIRE MMG'}</span>
              </button>

              {/* Ammo Counter & Quick Reload */}
              <div className="flex items-center gap-1.5 pl-2 border-l border-slate-700 text-[11px]">
                <div>
                  <span className="text-[9px] text-slate-500 block">7.62MM</span>
                  <span className={`font-bold ${mmgAmmoCount < 50 ? 'text-red-400' : 'text-cyan-400'}`}>
                    {mmgAmmoCount} RDS
                  </span>
                </div>
                {mmgAmmoCount < 250 && (
                  <button
                    type="button"
                    onClick={() => api.reload()}
                    title="Reload 250-rd Belt"
                    className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
                  >
                    <RotateCcw className="w-3 h-3" />
                  </button>
                )}
              </div>
            </div>
          </div>
        )}

        {/* =====================================================================
            TAB 3: CONFIGURATION & BORESIGHT CALIBRATION VIEW
           ===================================================================== */}
        {activeTab === 'CONFIGURATION' && (
          <div className="w-full h-full overflow-y-auto p-4 md:p-6 bg-[#0A0C0E]">
            <div className="max-w-7xl mx-auto flex flex-col gap-5">
              {/* Top Section Header + Master Dual-Station Auto-Zero Button */}
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[#1E242B]">
                <div>
                  <h1 className="text-base font-mono font-bold tracking-wider text-amber-400 flex items-center gap-2">
                    <Sliders className="w-4 h-4" />
                    BALLISTIC BORESIGHT & DUAL-TURRET SERVO CONFIGURATION
                  </h1>
                  <p className="text-xs text-slate-400 font-mono mt-0.5">
                    Align optical crosshairs to ballistic impact point and execute automated servo zero-point homing.
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => triggerAutoZero('ALL')}
                  className="flex items-center justify-center gap-2 px-4 py-2 rounded-lg bg-amber-500 hover:bg-amber-400 text-black font-mono text-xs font-bold shadow-[0_0_16px_rgba(245,158,11,0.35)] transition"
                >
                  <Compass className="w-4 h-4" />
                  <span>ZERO ALL STATIONS (AUTO-HOME)</span>
                </button>
              </div>

              {/* Status Banner Feedback */}
              {configToast && (
                <div className="flex items-center gap-2 px-4 py-2.5 rounded-lg bg-cyan-950/70 border border-cyan-500/60 text-cyan-200 font-mono text-xs">
                  <Activity className="w-4 h-4 text-cyan-400 animate-spin" />
                  <span>{configToast}</span>
                </div>
              )}

              <div className="flex items-center gap-1 bg-[#13171D] p-1 rounded border border-[#1E242B] w-fit">
                {[
                  { id: 'BORESIGHT', label: 'BORESIGHT' },
                  { id: 'JOYSTICK', label: 'JOYSTICK' },
                  { id: 'MOTORS', label: 'MOTORS' },
                  { id: 'TRACE', label: 'TRACE' }
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => {
                      setConfigPane(tab.id);
                      if (tab.id === 'MOTORS') refreshMotorPorts();
                    }}
                    className={`px-3 py-1 rounded text-[11px] font-mono font-bold tracking-wider ${
                      configPane === tab.id ? 'bg-amber-500 text-black' : 'text-slate-400 hover:text-slate-100'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              {configPane === 'TRACE' ? (
                <TrackPane
                  track={track}
                  onTrack={saveTrack}
                  gunnerTrace={gunnerTrace}
                  cmdTrace={cmdTrace}
                  gunnerAi={gunnerAiEnabled}
                  cmdAi={cmdMmgAiEnabled}
                  gunnerAim={gunnerAim}
                  cmdAim={cmdAim}
                  gunnerHold={gunnerHold}
                  cmdHold={cmdHold}
                  onTrace={armTrace}
                />
              ) : configPane === 'JOYSTICK' ? (
                <StickPane sticks={sticks} onSticks={saveSticks} />
              ) : configPane === 'MOTORS' ? (
                <MotorPane motors={motors} onMotors={saveMotors} ports={motorPorts} onRefreshPorts={refreshMotorPorts} />
              ) : (
              <>
              {/* Two-Column Station Calibration Grid: Gunner vs Commander MMG */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                {/* ---------- COLUMN 1: GUNNER TURRET & RETICLE CALIBRATION ---------- */}
                <section className="p-4 rounded-xl bg-[#0F1318] border border-[#1E242B] flex flex-col gap-4">
                  <div className="flex items-center justify-between border-b border-slate-800 pb-2.5">
                    <span className="font-mono text-xs font-bold text-cyan-400 tracking-wider">
                      01 // GUNNER PRIMARY STATION
                    </span>
                    <span className="text-[11px] font-mono text-slate-400">
                      SERVO: {gunnerServo.pan.toFixed(1)}° PAN / {gunnerServo.tilt.toFixed(1)}° TILT
                    </span>
                  </div>

                  <FeedSources
                    station="gunner"
                    accent="cyan"
                    feeds={feeds}
                    setFeeds={setFeeds}
                    cameras={cameras}
                    active={gunnerSensor}
                    onRefresh={refreshCameras}
                    onSaved={noteSource}
                    onGimbal={openGimbal}
                  />

                  {/* Interactive Crosshair Boresight Alignment Preview */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-center">
                    <div className="relative h-44 rounded-lg bg-[#07090B] border border-slate-800 overflow-hidden flex items-center justify-center">
                      {/* Fixed Ballistic Impact Reference Point (True Barrel Axis) */}
                      <div className="absolute flex flex-col items-center pointer-events-none">
                        <div className="w-3 h-3 rounded-full border border-emerald-400/80 flex items-center justify-center">
                          <div className="w-1 h-1 rounded-full bg-emerald-400" />
                        </div>
                        <span className="text-[9px] font-mono text-emerald-400/80 mt-0.5">IMPACT POI</span>
                      </div>

                      {/* Adjustable Screen Crosshair Overlay */}
                      <div
                        style={{
                          transform: `translate(${gunnerCalOffset.x}px, ${gunnerCalOffset.y}px)`
                        }}
                        className="relative flex items-center justify-center pointer-events-none transition-transform duration-75"
                      >
                        <div className="w-16 h-[1px] bg-amber-400" />
                        <div className="h-16 w-[1px] bg-amber-400 absolute" />
                        <div className="w-6 h-6 rounded-full border border-amber-400/70 absolute" />
                      </div>

                      <span className="absolute bottom-1.5 left-2 text-[9px] font-mono text-slate-500">
                        OFFSET: X={gunnerCalOffset.x}px, Y={gunnerCalOffset.y}px
                      </span>
                    </div>

                    {/* Fine X/Y Offset Stepper Controls */}
                    <div className="flex flex-col gap-2 font-mono text-xs">
                      <span className="text-[11px] text-slate-300 font-semibold">
                        CROSSHAIR BORESIGHT ALIGNMENT
                      </span>
                      <div className="grid grid-cols-3 gap-1.5 w-32 mx-auto my-1">
                        <div />
                        <button
                          type="button"
                          onClick={() => setGunnerCalOffset((p) => ({ ...p, y: p.y - 2 }))}
                          className="p-2 rounded bg-slate-800 hover:bg-amber-500/30 border border-slate-700 flex justify-center"
                        >
                          <ChevronUp className="w-4 h-4" />
                        </button>
                        <div />
                        <button
                          type="button"
                          onClick={() => setGunnerCalOffset((p) => ({ ...p, x: p.x - 2 }))}
                          className="p-2 rounded bg-slate-800 hover:bg-amber-500/30 border border-slate-700 flex justify-center"
                        >
                          <ChevronLeft className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setGunnerCalOffset({ x: 0, y: 0 })}
                          title="Reset Offset to 0,0"
                          className="p-2 rounded bg-slate-900 hover:bg-slate-700 border border-slate-700 text-[10px] text-amber-400 font-bold"
                        >
                          0,0
                        </button>
                        <button
                          type="button"
                          onClick={() => setGunnerCalOffset((p) => ({ ...p, x: p.x + 2 }))}
                          className="p-2 rounded bg-slate-800 hover:bg-amber-500/30 border border-slate-700 flex justify-center"
                        >
                          <ChevronRight className="w-4 h-4" />
                        </button>
                        <div />
                        <button
                          type="button"
                          onClick={() => setGunnerCalOffset((p) => ({ ...p, y: p.y + 2 }))}
                          className="p-2 rounded bg-slate-800 hover:bg-amber-500/30 border border-slate-700 flex justify-center"
                        >
                          <ChevronDown className="w-4 h-4" />
                        </button>
                        <div />
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          setConfigToast(
                            `GUNNER BORESIGHT SAVED (X: ${gunnerCalOffset.x}px, Y: ${gunnerCalOffset.y}px)`
                          );
                          setTimeout(() => setConfigToast(null), 2400);
                        }}
                        className="w-full py-1.5 rounded bg-cyan-500/20 hover:bg-cyan-500/30 text-cyan-300 border border-cyan-500/50 text-[11px] font-semibold"
                      >
                        SAVE GUNNER BORESIGHT
                      </button>
                    </div>
                  </div>

                  {/* Gunner Automated Zeroing & Gimbal Stops */}
                  <div className="pt-3 border-t border-slate-800 flex flex-col gap-3 font-mono text-xs">
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="text-slate-200 font-semibold block">GUNNER SERVO AUTO-ZERO</span>
                        <span className="text-[10px] text-slate-400">
                          Commands pan/tilt actuators to mechanical 0.0° home
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => triggerAutoZero('GUNNER')}
                        className="px-3 py-1.5 rounded bg-slate-800 hover:bg-amber-500 hover:text-black text-amber-400 border border-amber-500/40 font-bold text-[11px] transition"
                      >
                        {zeroingStatus.gunner === 'HOMING'
                          ? 'HOMING...'
                          : zeroingStatus.gunner === 'COMPLETE'
                          ? 'ZEROED ✓'
                          : 'ZERO GUNNER'}
                      </button>
                    </div>

                    <div className="grid grid-cols-2 gap-2 text-[11px]">
                      <label className="bg-slate-900/90 p-2 rounded border border-slate-800">
                        <span className="text-slate-500 block text-[10px]">PAN TRAVEL LIMITS (°)</span>
                        <div className="flex items-center gap-1 mt-1">
                          <input
                            type="number"
                            value={gunnerLimits.minPan}
                            onChange={(e) =>
                              setGunnerLimits((p) => ({ ...p, minPan: Number(e.target.value) }))
                            }
                            className="w-full bg-black border border-slate-700 rounded px-1.5 py-0.5 text-cyan-400"
                          />
                          <span>to</span>
                          <input
                            type="number"
                            value={gunnerLimits.maxPan}
                            onChange={(e) =>
                              setGunnerLimits((p) => ({ ...p, maxPan: Number(e.target.value) }))
                            }
                            className="w-full bg-black border border-slate-700 rounded px-1.5 py-0.5 text-cyan-400"
                          />
                        </div>
                      </label>
                      <label className="bg-slate-900/90 p-2 rounded border border-slate-800">
                        <span className="text-slate-500 block text-[10px]">TILT ELEVATION LIMITS (°)</span>
                        <div className="flex items-center gap-1 mt-1">
                          <input
                            type="number"
                            value={gunnerLimits.minTilt}
                            onChange={(e) =>
                              setGunnerLimits((p) => ({ ...p, minTilt: Number(e.target.value) }))
                            }
                            className="w-full bg-black border border-slate-700 rounded px-1.5 py-0.5 text-cyan-400"
                          />
                          <span>to</span>
                          <input
                            type="number"
                            value={gunnerLimits.maxTilt}
                            onChange={(e) =>
                              setGunnerLimits((p) => ({ ...p, maxTilt: Number(e.target.value) }))
                            }
                            className="w-full bg-black border border-slate-700 rounded px-1.5 py-0.5 text-cyan-400"
                          />
                        </div>
                      </label>
                    </div>
                  </div>
                </section>

                {/* ---------- COLUMN 2: COMMANDER MMG TURRET & RETICLE CALIBRATION ---------- */}
                <section className="p-4 rounded-xl bg-[#0F1318] border border-[#1E242B] flex flex-col gap-4">
                  <div className="flex items-center justify-between border-b border-slate-800 pb-2.5">
                    <span className="font-mono text-xs font-bold text-amber-400 tracking-wider">
                      02 // COMMANDER MMG STATION
                    </span>
                    <span className="text-[11px] font-mono text-slate-400">
                      SERVO: {cmdMmgServo.pan.toFixed(1)}° PAN / {cmdMmgServo.tilt.toFixed(1)}° TILT
                    </span>
                  </div>

                  <FeedSources
                    station="commander"
                    accent="amber"
                    feeds={feeds}
                    setFeeds={setFeeds}
                    cameras={cameras}
                    active={cmdMmgSensor}
                    onRefresh={refreshCameras}
                    onSaved={noteSource}
                    onGimbal={openGimbal}
                  />

                  {/* Interactive MMG Crosshair Boresight Alignment Preview */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-center">
                    <div className="relative h-44 rounded-lg bg-[#07090B] border border-slate-800 overflow-hidden flex items-center justify-center">
                      <div className="absolute flex flex-col items-center pointer-events-none">
                        <div className="w-3 h-3 rounded-full border border-emerald-400/80 flex items-center justify-center">
                          <div className="w-1 h-1 rounded-full bg-emerald-400" />
                        </div>
                        <span className="text-[9px] font-mono text-emerald-400/80 mt-0.5">MMG POI</span>
                      </div>

                      <div
                        style={{
                          transform: `translate(${cmdMmgCalOffset.x}px, ${cmdMmgCalOffset.y}px)`
                        }}
                        className="relative flex items-center justify-center pointer-events-none transition-transform duration-75"
                      >
                        <div className="w-16 h-[1px] bg-red-400" />
                        <div className="h-16 w-[1px] bg-red-400 absolute" />
                        <div className="w-6 h-6 rounded-full border border-red-400/70 absolute" />
                      </div>

                      <span className="absolute bottom-1.5 left-2 text-[9px] font-mono text-slate-500">
                        OFFSET: X={cmdMmgCalOffset.x}px, Y={cmdMmgCalOffset.y}px
                      </span>
                    </div>

                    {/* Fine X/Y Offset Stepper Controls */}
                    <div className="flex flex-col gap-2 font-mono text-xs">
                      <span className="text-[11px] text-slate-300 font-semibold">
                        MMG RETICLE BORESIGHT
                      </span>
                      <div className="grid grid-cols-3 gap-1.5 w-32 mx-auto my-1">
                        <div />
                        <button
                          type="button"
                          onClick={() => setCmdMmgCalOffset((p) => ({ ...p, y: p.y - 2 }))}
                          className="p-2 rounded bg-slate-800 hover:bg-amber-500/30 border border-slate-700 flex justify-center"
                        >
                          <ChevronUp className="w-4 h-4" />
                        </button>
                        <div />
                        <button
                          type="button"
                          onClick={() => setCmdMmgCalOffset((p) => ({ ...p, x: p.x - 2 }))}
                          className="p-2 rounded bg-slate-800 hover:bg-amber-500/30 border border-slate-700 flex justify-center"
                        >
                          <ChevronLeft className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setCmdMmgCalOffset({ x: 0, y: 0 })}
                          title="Reset Offset to 0,0"
                          className="p-2 rounded bg-slate-900 hover:bg-slate-700 border border-slate-700 text-[10px] text-amber-400 font-bold"
                        >
                          0,0
                        </button>
                        <button
                          type="button"
                          onClick={() => setCmdMmgCalOffset((p) => ({ ...p, x: p.x + 2 }))}
                          className="p-2 rounded bg-slate-800 hover:bg-amber-500/30 border border-slate-700 flex justify-center"
                        >
                          <ChevronRight className="w-4 h-4" />
                        </button>
                        <div />
                        <button
                          type="button"
                          onClick={() => setCmdMmgCalOffset((p) => ({ ...p, y: p.y + 2 }))}
                          className="p-2 rounded bg-slate-800 hover:bg-amber-500/30 border border-slate-700 flex justify-center"
                        >
                          <ChevronDown className="w-4 h-4" />
                        </button>
                        <div />
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          setConfigToast(
                            `COMMANDER MMG BORESIGHT SAVED (X: ${cmdMmgCalOffset.x}px, Y: ${cmdMmgCalOffset.y}px)`
                          );
                          setTimeout(() => setConfigToast(null), 2400);
                        }}
                        className="w-full py-1.5 rounded bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/50 text-[11px] font-semibold"
                      >
                        SAVE MMG BORESIGHT
                      </button>
                    </div>
                  </div>

                  {/* Commander Automated Zeroing & Gimbal Stops */}
                  <div className="pt-3 border-t border-slate-800 flex flex-col gap-3 font-mono text-xs">
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="text-slate-200 font-semibold block">MMG SERVO AUTO-ZERO</span>
                        <span className="text-[10px] text-slate-400">
                          Commands MMG pan/tilt servos to 0.0° reference home
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => triggerAutoZero('COMMANDER')}
                        className="px-3 py-1.5 rounded bg-slate-800 hover:bg-amber-500 hover:text-black text-amber-400 border border-amber-500/40 font-bold text-[11px] transition"
                      >
                        {zeroingStatus.commander === 'HOMING'
                          ? 'HOMING...'
                          : zeroingStatus.commander === 'COMPLETE'
                          ? 'ZEROED ✓'
                          : 'ZERO MMG'}
                      </button>
                    </div>

                    <div className="grid grid-cols-2 gap-2 text-[11px]">
                      <label className="bg-slate-900/90 p-2 rounded border border-slate-800">
                        <span className="text-slate-500 block text-[10px]">MMG PAN LIMITS (°)</span>
                        <div className="flex items-center gap-1 mt-1">
                          <input
                            type="number"
                            value={cmdLimits.minPan}
                            onChange={(e) =>
                              setCmdLimits((p) => ({ ...p, minPan: Number(e.target.value) }))
                            }
                            className="w-full bg-black border border-slate-700 rounded px-1.5 py-0.5 text-amber-400"
                          />
                          <span>to</span>
                          <input
                            type="number"
                            value={cmdLimits.maxPan}
                            onChange={(e) =>
                              setCmdLimits((p) => ({ ...p, maxPan: Number(e.target.value) }))
                            }
                            className="w-full bg-black border border-slate-700 rounded px-1.5 py-0.5 text-amber-400"
                          />
                        </div>
                      </label>
                      <label className="bg-slate-900/90 p-2 rounded border border-slate-800">
                        <span className="text-slate-500 block text-[10px]">MMG TILT LIMITS (°)</span>
                        <div className="flex items-center gap-1 mt-1">
                          <input
                            type="number"
                            value={cmdLimits.minTilt}
                            onChange={(e) =>
                              setCmdLimits((p) => ({ ...p, minTilt: Number(e.target.value) }))
                            }
                            className="w-full bg-black border border-slate-700 rounded px-1.5 py-0.5 text-amber-400"
                          />
                          <span>to</span>
                          <input
                            type="number"
                            value={cmdLimits.maxTilt}
                            onChange={(e) =>
                              setCmdLimits((p) => ({ ...p, maxTilt: Number(e.target.value) }))
                            }
                            className="w-full bg-black border border-slate-700 rounded px-1.5 py-0.5 text-amber-400"
                          />
                        </div>
                      </label>
                    </div>
                  </div>
                </section>
              </div>

              {/* Bottom Shared Sensor & AI Panel */}
              <section className="p-4 rounded-xl bg-[#0F1318] border border-[#1E242B] grid grid-cols-1 md:grid-cols-2 gap-5 font-mono text-xs">
                {/* IR Thermal Color Palette */}
                <div className="flex flex-col gap-2">
                  <span className="text-slate-300 font-semibold">IR THERMAL SENSOR PALETTE</span>
                  <div className="grid grid-cols-3 gap-1.5">
                    {[
                      { id: 'WHITE_HOT', label: 'WHITE-HOT' },
                      { id: 'BLACK_HOT', label: 'BLACK-HOT' },
                      { id: 'IRONBOW', label: 'IRONBOW' }
                    ].map((pal) => (
                      <button
                        key={pal.id}
                        type="button"
                        onClick={() => setIrPalette(pal.id)}
                        className={`py-2 px-2 rounded text-[10px] font-bold border transition ${
                          irPalette === pal.id
                            ? 'bg-amber-500 text-black border-amber-300'
                            : 'bg-slate-900 text-slate-400 border-slate-800 hover:text-slate-200'
                        }`}
                      >
                        {pal.label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* AI Confidence Threshold */}
                <div className="flex flex-col gap-2">
                  <div className="flex justify-between">
                    <span className="text-slate-300 font-semibold">AI DETECTION THRESHOLD</span>
                    <span className="text-cyan-400 font-bold">{Math.round(aiConfidenceThreshold * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min="0.4"
                    max="0.95"
                    step="0.05"
                    value={aiConfidenceThreshold}
                    onChange={(e) => {
                      const value = parseFloat(e.target.value);
                      setAiConfidenceThreshold(value);
                      api.conf(value);
                    }}
                    className="w-full accent-cyan-400 cursor-pointer mt-1"
                  />
                  <span className="text-[10px] text-slate-500">
                    Filters bounding boxes below confidence score on both feeds
                  </span>
                </div>
              </section>
              </>
              )}
            </div>
          </div>
        )}
      </main>
      {gimbalView && (
        <GimbalPopup
          view={gimbalView}
          gimbals={gimbals}
          onClose={() => setGimbalView(null)}
          onMoved={noteGimbal}
          onFollow={noteFollow}
        />
      )}
    </div>
  );
}