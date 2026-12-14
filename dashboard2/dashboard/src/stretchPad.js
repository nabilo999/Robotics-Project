// Standard browser Gamepad indices. Joint-space layout based on Hello Robot
// stretch4_body/core/gamepad_control_mappings.py. LT is the browser enable.
const axis = n => Math.abs(n) > 0.16 ? Math.round(n * 12) / 12 : 0;

export function stretchCommand(pad) {
  const down = i => pad.buttons[i].pressed;
  const left = down(4), right = down(5), lock = pad.buttons[7].value > 0.9;
  let [side, forward, yaw, pitch] = Array.from(pad.axes, axis);
  if (lock) {
    if (Math.abs(side) > Math.abs(forward)) forward = 0;
    else side = 0;
    if (Math.abs(yaw) > Math.abs(pitch)) pitch = 0;
    else yaw = 0;
  }
  // One held action at a time. Ambiguous input stops instead of moving a different joint.
  const actions = [];
  const joint = (name, speed) => { if (speed) actions.push([name, speed]); };
  if ((down(0) && down(1)) || (down(12) && down(13)) || (down(14) && down(15))) return null;
  joint("gripper_joint", (Number(down(1)) - Number(down(0))) * 0.015);
  joint("lift_joint", (Number(down(12)) - Number(down(13))) * 0.035);
  joint("arm_joint", (Number(down(15)) - Number(down(14))) * 0.035);
  let rotation = 0;
  if (left && right) rotation = -yaw;
  else {
    if (lock) joint("wrist_roll_joint", (Number(right) - Number(left)) * 0.18);
    else rotation = Number(left) - Number(right);
    if (Math.abs(yaw) > Math.abs(pitch)) joint("wrist_yaw_joint", -yaw * 0.18);
    else joint("wrist_pitch_joint", pitch * 0.18);
  }
  if (side || forward || rotation) actions.push(["base", -forward * 0.12, -side * 0.10, rotation * 0.25]);
  return actions.length === 1 ? actions[0] : null;
}

export function makeStretchReader() {
  let identity, armed = false;
  return (pad, permitted) => {
    if (!permitted || !pad?.connected || pad.mapping !== "standard" ||
        pad.axes.length < 4 || pad.buttons.length < 16 ||
        !Array.from(pad.axes).every(n => Number.isFinite(n) && Math.abs(n) <= 1) ||
        !Array.from(pad.buttons).every(b => Number.isFinite(b?.value) && b.value >= 0 && b.value <= 1)) {
      armed = false;
      return null;
    }
    const id = pad.index + ":" + pad.id;
    if (identity !== id) { identity = id; armed = false; }
    if (pad.buttons[6].value < 0.5) {
      armed = pad.buttons[6].value < 0.1 && !pad.buttons.some(b => b.pressed) &&
        !pad.axes.slice(0,4).some(axis);
      return null;
    }
    return armed ? stretchCommand(pad) : null;
  };
}

export function sendStretchCommand(remote, [name, ...args]) {
  return name === "base" ? remote.driveBase(...args) : remote.setJointVelocity(name, ...args);
}
