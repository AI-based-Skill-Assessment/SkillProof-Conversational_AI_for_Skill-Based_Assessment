/**
 * Liveness check helpers (browser side).
 *
 * The server hands out a random order of actions (turn_left, turn_right,
 * blink). This module turns face-api.js 68-point landmarks into the two numbers
 * the server needs per frame (head yaw and eye openness) and tracks progress
 * through the steps so the UI can move on as soon as each action is seen.
 *
 * The server repeats the same analysis (backend/app/core/liveness.py), so this
 * file only drives the on-screen guidance; it is not what decides pass/fail.
 * Keep the thresholds here in step with the server's.
 */
import { headPose } from './faceProctor.js';

export const LIVENESS = {
  baselineFrames: 5,
  turnDelta: 0.14,
  centreDelta: 0.08,
  turnHold: 2,
  blinkDrop: 0.8,
  blinkRecover: 0.9,
  blinkMaxMs: 2000,
  blinkWindow: 10,
  blinkSteady: 0.05,
  // After this long on one step, show a more explicit hint
  hintAfterMs: 5000,
  timeLimitMs: 30000,
};

/**
 * What to show for each action. Turns are from the candidate's own point of
 * view; the preview is mirrored, so "left" also moves left on screen.
 * On the raw camera frame, turning to the candidate's left makes yaw go UP.
 */
export const STEP_INFO = {
  turn_left: { label: 'Turn your head to the left', icon: '←', direction: +1 },
  turn_right: { label: 'Turn your head to the right', icon: '→', direction: -1 },
  blink: { label: 'Blink slowly', icon: '◉', direction: 0 },
};

function dist(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

/** Eye aspect ratio for one eye: 6 landmarks, open ≈ 0.25–0.35, closed ≈ 0.1. */
function eyeAspect(p) {
  const horizontal = dist(p[0], p[3]);
  if (horizontal < 1e-6) return 0;
  return (dist(p[1], p[5]) + dist(p[2], p[4])) / (2 * horizontal);
}

/** Per-frame measurement from 68 landmark points, or null if unusable. */
export function measureFrame(points) {
  const pose = headPose(points);
  if (!pose) return null;
  const left = eyeAspect(points.slice(36, 42));
  const right = eyeAspect(points.slice(42, 48));
  const ear = (left + right) / 2;
  if (!Number.isFinite(pose.yaw) || !Number.isFinite(ear)) return null;
  return {
    yaw: Math.min(1.5, Math.max(-0.5, pose.yaw)),
    ear: Math.min(1, Math.max(0, ear)),
  };
}

function median(values) {
  const s = [...values].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/**
 * Tracks progress through the steps. Feed it every sample; it reports which
 * step is current and when all are done. Mirrors the server's rules.
 */
export function createStepTracker(steps) {
  const st = {
    steps,
    index: 0,
    samples: [],
    centre: null,
    baseEar: null,
    turnRun: 0,
    turned: false,
    closedAt: null,
    shutTooLong: false,
    openLevel: 0,
    recentEar: [],
    recentYaw: [],
    stepStart: null,
    lowestRatio: 1,
  };

  const keep = (arr, v) => [...arr, v].slice(-LIVENESS.blinkWindow);

  function push(sample) {
    st.samples.push(sample);
    const { baselineFrames: n } = LIVENESS;

    if (st.centre === null) {
      if (st.samples.length >= n) {
        const head = st.samples.slice(0, n);
        st.centre = median(head.map((s) => s.yaw));
        st.baseEar = median(head.map((s) => s.ear));
        st.recentEar = head.map((s) => s.ear);
        st.recentYaw = head.map((s) => s.yaw);
        st.stepStart = sample.t;
      }
      st.lastT = sample.t;
      return status();
    }
    st.lastT = sample.t;
    if (st.index >= steps.length) return status();

    const step = steps[st.index];
    const offset = sample.yaw - st.centre;

    if (step === 'blink') {
      // Same rule as the server's _find_blink: "open" is the median of recent
      // steady frames, and only frames with the head still can start a blink.
      const steady = Math.abs(sample.yaw - median(st.recentYaw)) <= LIVENESS.blinkSteady;
      if (st.closedAt !== null) {
        if (sample.t - st.closedAt > LIVENESS.blinkMaxMs) {
          st.closedAt = null;
          st.shutTooLong = true;
        } else if (sample.ear >= st.openLevel * LIVENESS.blinkRecover) {
          advance();
        }
      } else if (st.shutTooLong && sample.ear < st.openLevel * LIVENESS.blinkRecover) {
        // Eyes were shut too long: wait for them to open before a new try
      } else if (!steady) {
        st.shutTooLong = false;
        st.recentYaw = keep(st.recentYaw, sample.yaw);
      } else {
        st.shutTooLong = false;
        st.openLevel = median(st.recentEar);
        if (st.openLevel > 0) st.lowestRatio = Math.min(st.lowestRatio, sample.ear / st.openLevel);
        if (sample.ear <= st.openLevel * LIVENESS.blinkDrop) {
          st.closedAt = sample.t;
        } else {
          st.recentEar = keep(st.recentEar, sample.ear);
          st.recentYaw = keep(st.recentYaw, sample.yaw);
        }
      }
    } else {
      const dir = STEP_INFO[step].direction;
      if (!st.turned) {
        st.turnRun = dir * offset >= LIVENESS.turnDelta ? st.turnRun + 1 : 0;
        if (st.turnRun >= LIVENESS.turnHold) st.turned = true;
      } else if (Math.abs(offset) <= LIVENESS.centreDelta) {
        advance();
      }
    }
    return status();
  }

  function advance() {
    st.index += 1;
    st.turnRun = 0;
    st.turned = false;
    st.closedAt = null;
    st.shutTooLong = false;
    st.stepStart = st.lastT;
    st.lowestRatio = 1;
  }

  function status() {
    return {
      ready: st.centre !== null,
      index: st.index,
      current: steps[st.index] || null,
      // Halfway through a turn: tell the candidate to come back to centre
      returnToCentre: st.turned,
      // Stuck on this step for a while: the UI shows a more explicit hint
      needsHint: st.stepStart !== null && st.lastT - st.stepStart > LIVENESS.hintAfterMs,
      done: st.index >= steps.length,
    };
  }

  /** For the console when a check times out: how far the eyes closed, 1 = not at all. */
  function blinkDebug() {
    return { openLevel: Number(st.openLevel.toFixed(3)), lowestRatio: Number(st.lowestRatio.toFixed(3)) };
  }

  return { push, status, blinkDebug, samples: st.samples };
}
