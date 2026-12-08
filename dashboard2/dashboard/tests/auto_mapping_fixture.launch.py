"""Nav2, map saver and real costmap filters for the isolated Auto Map loopback."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction, IncludeLaunchDescription
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node, SetRemap


def generate_launch_description():
    nav2 = Path(get_package_share_directory("nav2_bringup"))
    return LaunchDescription([
        DeclareLaunchArgument("params"),
        DeclareLaunchArgument("mask"),
        Node(package="nav2_map_server", executable="map_server", name="auto_keepout_mask",
             parameters=[{"yaml_filename": LaunchConfiguration("mask"), "topic_name": "/auto_keepout_mask",
                          "frame_id": "map"}]),
        Node(package="nav2_map_server", executable="costmap_filter_info_server", name="auto_keepout_info",
             parameters=[{"type": 0, "filter_info_topic": "/auto_keepout_info",
                          "mask_topic": "/auto_keepout_mask", "base": 0.0, "multiplier": 1.0}]),
        Node(package="nav2_map_server", executable="map_saver_server", name="map_saver"),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="fixture_lifecycle",
             parameters=[{"autostart": True, "node_names": ["auto_keepout_mask", "auto_keepout_info", "map_saver"]}]),
        GroupAction([
            SetRemap(src="/cmd_vel", dst="/fixture/nav_without_lease"),
            IncludeLaunchDescription(str(nav2 / "launch/navigation_launch.py"),
                                     launch_arguments={"params_file": LaunchConfiguration("params"),
                                                       "use_composition": "False"}.items()),
        ]),
    ])
