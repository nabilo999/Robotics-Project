"""Verify map coordinates using rectified texture pairs, ROS messages and a known optical pose."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import cv2
import numpy as np
from geometry_msgs.msg import TransformStamped
from sensor_msgs.msg import CameraInfo, Image
from tf2_ros import Buffer
from stretch4_nav_webapp.landmarks import Landmarks
from stretch4_nav_webapp.paths import occupancy_yaml
from stretch4_nav_webapp.perception import stereo_projection


def main():
    tf = Buffer()
    pose = TransformStamped()
    pose.header.frame_id = "map"
    pose.child_frame_id = "left"
    pose.transform.translation.x = 1.
    pose.transform.translation.y = 2.
    q = pose.transform.rotation
    q.x, q.y, q.z, q.w = -.5, .5, -.5, .5
    tf.set_transform_static(pose, "fixture")
    image = np.random.default_rng(43).integers(0,256,(240,320,3),dtype=np.uint8)
    decoder = SimpleNamespace(cv=cv2, np=np)
    with TemporaryDirectory() as folder:
        root = Path(folder)
        path = occupancy_yaml(root,"lab")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        tracker = Landmarks(root)
        for shift in (8,16,32):
            frames = {}
            for side, data, key in [("left",image,"color"),("right",np.roll(image,-shift,axis=1),"right")]:
                msg = Image(width=320,height=240,step=960,encoding="bgr8",data=data.tobytes())
                msg.header.frame_id = side
                msg.header.stamp.sec = 10
                info = CameraInfo(header=msg.header,width=320,height=240)
                info.p[0] = info.p[5] = 320.
                info.p[2],info.p[6] = 160.,120.
                if side == "right":
                    info.p[3] = -32.
                frames[key],frames[side+"_info"] = msg,info
            project = stereo_projection(decoder,image,frames,tf)
            xy = project([180,100,204,140])
            depth = 32/shift
            expected = (1+depth,2-depth*.1)
            print("Expected",expected,"measured",xy)
            assert np.linalg.norm(np.subtract(xy,expected)) < .025
            if shift == 16:
                for stamp in (1,3,5,7):
                    tracker.observe("lab",[dict(label=label,map_xy=xy) for label in ("chair","person")],stamp)
                [saved] = Landmarks(root).read("lab")
                assert saved["label"] == "chair" and saved["sightings"] == 4
                assert np.allclose([saved["x"],saved["y"]],expected,atol=.025)
            assert stereo_projection(decoder,image,frames,Buffer()) is None
            frames["right"].header.stamp.nanosec = 50000000
            assert stereo_projection(decoder,image,frames,tf) is None
    print("Stereo, landmark persistence, stale pair and missing transform checks passed")


if __name__ == "__main__":
    main()
