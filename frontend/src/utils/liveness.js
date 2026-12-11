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
  blinkDrop: 0.75,
  blinkRecover: 0.9,
  blinkMaxMs: 1200,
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
  blink: { label: 'Blink once', icon: '◉', direction: 0 },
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
    prevEar: null,
  };

  function push(sample) {
    st.samples.push(sample);
    const { baselineFrames: n } = LIVENESS;

    if (st.centre === null) {
      if (st.samples.length >= n) {
        const head = st.samples.slice(0, n);
        st.centre = median(head.map((s) => s.yaw));
        st.baseEar = median(head.map((s) => s.ear));
      }
      st.prevEar = sample.ear;
      return status();
    }
    if (st.index >= steps.length) return status();

    const step = steps[st.index];
    const offset = sample.yaw - st.centre;

    if (step === 'blink') {
      const low = st.baseEar * LIVENESS.blinkDrop;
      const high = st.baseEar * LIVENESS.blinkRecover;
      const facing = Math.abs(offset) <= LIVENESS.centreDelta;
      if (facing && sample.ear <= low && st.prevEar > low) st.closedAt = sample.t;
      if (st.closedAt !== null) {
        if (sample.t - st.closedAt > LIVENESS.blinkMaxMs) st.closedAt = null;
        else if (sample.ear >= high) advance();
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
    st.prevEar = sample.ear;
    return status();
  }

  function advance() {
    st.index += 1;
    st.turnRun = 0;
    st.turned = false;
    st.closedAt = null;
  }

  function status() {
    return {
      ready: st.centre !== null,
      index: st.index,
      current: steps[st.index] || null,
      // Halfway through a turn: tell the candidate to come back to centre
      returnToCentre: st.turned,
      done: st.index >= steps.length,
    };
  }

  return { push, status, samples: st.samples };
}
