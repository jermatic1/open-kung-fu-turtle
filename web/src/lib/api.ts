// Typed helpers for the robot's JSON API (firmware/py/robot/webapp.py).

export type JoinState = "connecting" | "connected" | "failed";

export interface WifiStatus {
  name: string;
  ap: { on: boolean; ssid: string; ip: string; open: boolean };
  sta: { ssid: string | null; connected: boolean; ip?: string; rssi?: number };
  /** The latest join attempt, or null if none since boot. */
  join: { ssid: string; state: JoinState; ip?: string; error?: string } | null;
}

export interface Status {
  name: string;
  version: string;
  battery_mv: number;
  charging: boolean;
  battery: 'ok' | 'low' | 'empty';
  wifi: WifiStatus;
  running: boolean;
  error: string | null;
  mover: MoverStatus;
  imu: { running: boolean; roll: number | null; pitch: number | null };
  actions_busy: boolean;
}

export interface MoverStatus {
  program: "frames" | "walk" | "hold" | null;
  busy: boolean;
  holding: boolean;
  source: "app" | "companion" | null;
  /** Per-leg stall flags, or a message. */
  fault: null | boolean[] | string;
  app_idle_ms: number | null;
}

export interface Action {
  name: string;
  label: string;
  seconds: number;
  /** Full-power moves that throw the robot around: soft floor, supervised. */
  stunt: boolean;
}

export interface Recording {
  name: string;
  bytes: number;
}

export interface RecordStatus {
  running: boolean;
  name: string | null;
  elapsed_ms: number;
}

export interface TouchPad {
  raw: number;
  /** Resting baseline, null while learning. */
  mean: number | null;
  z: number | null;
  on: boolean;
}

export interface Network {
  ssid: string;
  rssi: number;
  secure: boolean;
}

/** A non-2xx reply; `status` is the HTTP code (409 means the robot refused). */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function call<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const r = await fetch(path, {
    method,
    headers:
      body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok)
    throw new ApiError(data?.error ?? `${r.status} ${r.statusText}`, r.status);
  return data as T;
}

export const getStatus = () => call<Status>("GET", "/api/status");
export const scanWifi = () => call<Network[]>("GET", "/api/wifi/scan");
/** Starts joining; follow the outcome in Status.wifi.join. */
export const joinWifi = (ssid: string, key: string) =>
  call<object>("POST", "/api/wifi/join", { ssid, key });
export const forgetWifi = () => call<object>("POST", "/api/wifi/forget");
/** "" resets the name / makes the hotspot open; an omitted field is unchanged. */
export const setHotspot = (opts: { ssid?: string; key?: string }) =>
  call<object>("POST", "/api/wifi/hotspot", opts);

/** x turns (positive right), y is forward speed; both -1..1. The robot stops by itself
 * 0.8 s after the last call, so repeat while driving. */
export const drive = (x: number, y: number) =>
  call<MoverStatus>("POST", "/api/drive", { x, y });
/** Emergency stop: the legs go limp. */
export const stop = () => call<object>("POST", "/api/stop");
export const powerOff = () => call<object>("POST", "/api/sleep");
export const getActions = () => call<Action[]>("GET", "/api/actions");
/** Throws an ApiError with status 409 if the robot is busy. */
export const runAction = (name: string) =>
  call<{ name: string; seconds: number }>("POST", "/api/action", { name });
/** The robot must be flat and still; takes a couple of seconds. */
export const calibrateImu = () =>
  call<{ roll: number; pitch: number }>("POST", "/api/imu/calibrate");

export const listRecordings = () => call<Recording[]>("GET", "/api/record");
export const startRecording = (name: string, seconds: number) =>
  call<{ name: string; seconds: number }>("POST", "/api/record", {
    name,
    seconds,
  });
export const recordStatus = () =>
  call<RecordStatus>("GET", "/api/record/status");
export const recordingUrl = (name: string) =>
  `/api/record/${encodeURIComponent(name)}`;
export const deleteRecording = (name: string) =>
  call<object>("DELETE", recordingUrl(name));

// Rough single-cell Li-ion charge from voltage; the firmware reports millivolts only.
const EMPTY_MV = 3450; // where the robot parks itself
const FULL_MV = 4150;

export function batteryPercent(mv: number): number {
  const pct = Math.round(((mv - EMPTY_MV) / (FULL_MV - EMPTY_MV)) * 100);
  return Math.max(0, Math.min(100, pct));
}
