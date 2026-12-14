"""Cup pickup experiment. No driver imports, ROS publishers or motion API calls."""
import math
from pathlib import Path
import time


def alignment(fetch, source):
    """Require a stable, isolated cup on three different gripper images."""
    centers = []
    previous = 0
    for _ in range(32):
        status = fetch()
        if status.get("state") != "active" or not status.get("object_model"):
            raise ValueError("Start general object detection on the selected gripper camera.")
        seen = [o for o in status["observations"] if o["source"] == source]
        if len(seen) != 1 or seen[0]["label"] != "cup" or seen[0].get("kind") != "object":
            raise ValueError("Expected one cup alone in the selected view.")
        cup = seen[0]
        stamp = float(cup["stamp"])
        if not (0 <= time.time() - stamp <= 1 and .70 <= (cup.get("confidence") or 0) <= 1):
            raise ValueError("Cup image is stale or uncertain.")
        w, h = cup["frame_size"]
        x1, y1, x2, y2 = cup["box"]
        if not (0 < x1 < x2 < w and 0 < y1 < y2 < h and x2-x1 >= .1*w and y2-y1 >= .1*h):
            raise ValueError("Cup is clipped or too small.")
        x, y = (x1+x2)/(2*w), (y1+y2)/(2*h)
        if max(abs(x-.5), abs(y-.5)) > .1:
            raise ValueError("Center the cup in the camera.")
        if stamp < previous:
            raise ValueError("Camera timestamp moved backwards.")
        if stamp > previous:
            if centers and math.dist(centers[0], (x, y)) > .03:
                raise ValueError("Cup is moving in the image.")
            centers.append((x, y))
            previous = stamp
            if len(centers) == 3:
                return {"state": "centered", "camera": source, "center": centers[-1],
                        "note": "Image check only. Depth and grasp are unverified. No motion."}
        time.sleep(.15)
    raise ValueError("Waiting for distinct cup images timed out.")


def simulate(offset_mm=15, mass_g=40):
    """Autonomous pick on a bench using simulated pose and contact sensors."""
    try:
        import mujoco as mj
    except ImportError as exc:
        raise ValueError("Install mujoco==3.3.7 in a separate simulation environment.") from exc
    if not (-80 <= offset_mm <= 80 and 1 <= mass_g <= 500):
        raise ValueError("Use offsets within ±80 mm and mass from 1 to 500 g.")
    model = mj.MjModel.from_xml_path(str(Path(__file__).with_name("pickup.xml")))
    data = mj.MjData(model)
    cup = model.body("cup").id
    scale = mass_g / 40
    model.body_mass[cup] *= scale
    model.body_inertia[cup] *= scale
    mj.mj_setConst(model, data)
    mj.mj_resetData(model, data)
    data.joint("prop").qpos[0] = offset_mm / 1000
    data.ctrl[:] = [0, 0, .11, 0, 0]
    mj.mj_step(model, data, nstep=250)
    start = data.body("cup").xpos.copy()
    x, y, z = start
    phases = []

    def result(state, reason):
        return dict(state=state, simulation=True, phases=phases, reason=reason,
                    lift_mm=round(float(data.body("cup").xpos[2]-z)*1000, 1))

    if abs(x) > .045 or not .05 <= y <= .12:
        return result("failed", "Outside bench workspace.")
    target = model.geom("target").id
    fingers = {model.geom(side).id for side in ("left", "right")}

    def touching():
        return {int(g) for c in data.contact if target in c.geom for g in c.geom if g in fingers}

    # Move only over the table, descend open, then close with limited force.
    for phase, goal, steps in [
        ("approach", [x, y, .11, 0, 0], 750),
        ("lower", [x, y, z, 0, 0], 750),
        ("close", [x, y, z, .024, .024], 500),
        ("lift", [x, y, z+.03, .024, .024], 750),
        ("hold", [x, y, z+.03, .024, .024], 500),
    ]:
        phases.append(phase)
        origin = data.ctrl.copy()
        for i in range(steps):
            t = min(1., (i+1)/(.8*steps))
            data.ctrl[:] = origin + (goal-origin)*(t*t*(3-2*t))
            mj.mj_step(model, data)
            if phase in ("approach", "lower") and touching():
                return result("failed", "Premature contact.")
            if phase in ("lift", "hold") and (touching() != fingers or
                    abs(data.body("cup").xpos[2]-data.body("hand").xpos[2]) > .006):
                return result("failed", "Lost grip or slipped.")
        if phase == "close" and touching() != fingers:
            return result("failed", "Missing bilateral contact.")
    if data.body("cup").xpos[2]-z < .027:
        return result("failed", "Insufficient lift.")
    return result("held", "Both fingers retained the simulated cup.")
