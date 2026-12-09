const send = (url, body) =>
  fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {})
  });

const nudgeLanes = {};

const nudgeLane = (station) => {
  if (!nudgeLanes[station]) nudgeLanes[station] = { seq: 0, pending: null, queue: [], busy: false };
  return nudgeLanes[station];
};

const pumpNudge = (station) => {
  const lane = nudgeLane(station);
  if (lane.busy) return;
  const sample = lane.queue.shift() || lane.pending;
  if (!sample) return;
  if (sample === lane.pending) lane.pending = null;
  lane.busy = true;
  const body = { pan: sample.pan, tilt: sample.tilt, seq: sample.seq };
  if (sample.by) body.by = sample.by;
  send(`/api/station/${station}/nudge`, body).finally(() => {
    lane.busy = false;
    pumpNudge(station);
  });
};

export const state = () => fetch("/api/state").then((r) => r.json());
export const nudge = (station, pan, tilt, by, coalesce) => {
  const lane = nudgeLane(station);
  lane.seq += 1;
  const sample = { pan, tilt, by, seq: lane.seq };
  if (coalesce) lane.pending = sample;
  else lane.queue.push(sample);
  pumpNudge(station);
};
export const sensor = (station, mode) => send(`/api/station/${station}/sensor`, { mode });
export const cameras = () => fetch("/api/cameras").then((r) => r.json());
export const source = (station, sensor, kind, value) =>
  fetch(`/api/station/${station}/source`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sensor, kind, source: value })
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "could not set source");
    return data;
  });
export const lock = (station, id) => send(`/api/station/${station}/lock`, { id });
export const pick = (station, x, y) =>
  send(`/api/station/${station}/pick`, x == null ? { drop: true } : { x, y });
export const ai = (station, on) => send(`/api/station/${station}/ai`, { on });
export const trace = (station, on) => send(`/api/station/${station}/trace`, { on });
export const track = (gains) => send("/api/track", gains);
export const sticks = (profiles) => send("/api/sticks", profiles);
export const motors = (profiles) =>
  fetch("/api/motors", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(profiles || {})
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "motor port did not connect");
    return data;
  });
export const motorPorts = () =>
  fetch("/api/motor-ports").then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "could not list ports");
    return data;
  });
export const gimbalZoomSteps = (host, sensor, steps) =>
  fetch("/api/gimbal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ host, sensor, steps })
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "zoom did not change");
    return data;
  });
export const gimbalZoomTo = (host, sensor, zoom) =>
  fetch("/api/gimbal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ host, sensor, zoom })
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "zoom did not change");
    return data;
  });
export const gimbalZoom = (host, sensor, direction) =>
  fetch("/api/gimbal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ host, sensor, zoom: direction })
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "zoom did not change");
    return data;
  });
export const gimbalFollow = (host, follow) =>
  fetch("/api/gimbal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ host, follow: !!follow })
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "mount follow did not change");
    return data;
  });
export const gimbal = (host, pan, tilt, save) =>
  fetch("/api/gimbal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ host, pan, tilt, save: !!save })
  }).then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "gimbal did not move");
    return data;
  });
export const zero = (which) => send("/api/zero", { which });
export const limits = (station, lim) => send(`/api/station/${station}/limits`, lim);
export const fire = (on) => send("/api/commander/fire", { on });
export const safety = (on) => send("/api/safety", { on });
export const estop = (on) => send("/api/estop", { on });
export const reload = () => send("/api/reload");
export const conf = (value) => send("/api/conf", { value });
