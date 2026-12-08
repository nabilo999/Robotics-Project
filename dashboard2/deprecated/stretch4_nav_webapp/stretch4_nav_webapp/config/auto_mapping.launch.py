"""Compose Stretch manual SLAM with the vendor's non-composed Nav2 servers."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from hello_helpers.multi_yaml import MultiYaml
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction, IncludeLaunchDescription
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    nav = Path(get_package_share_directory("stretch_nav2"))
    core = Path(get_package_share_directory("stretch_core"))
    config = Path(__file__).parent
    params = MultiYaml([
        str(nav / "config" / name) for name in
        ("original_nav2_params.yaml", "nav2_params_core.yaml", "nav2_params_mppi.yaml", "mppi_params.yaml")
    ] + [str(config / "auto_mapping.yaml")])
    return LaunchDescription([
        DeclareLaunchArgument("mask"),
        GroupAction([IncludeLaunchDescription(str(nav / "launch/offline_mapping.launch.py"),
                                              launch_arguments={"use_rviz": "false"}.items())]),
        GroupAction([IncludeLaunchDescription(str(core / "launch/robot_footprint.launch.py"),
                                              launch_arguments={"tool_preset": "auto"}.items())]),
        Node(package="nav2_map_server", executable="map_server", name="auto_keepout_mask",
             parameters=[{"yaml_filename": LaunchConfiguration("mask"), "topic_name": "/auto_keepout_mask",
                          "frame_id": "map"}]),
        Node(package="nav2_map_server", executable="costmap_filter_info_server", name="auto_keepout_info",
             parameters=[{"type": 0, "filter_info_topic": "/auto_keepout_info",
                          "mask_topic": "/auto_keepout_mask", "base": 0.0, "multiplier": 1.0}]),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="auto_keepout_manager",
             parameters=[{"autostart": True, "node_names": ["auto_keepout_mask", "auto_keepout_info"]}]),
        GroupAction([IncludeLaunchDescription(str(nav / "launch/include/navigation_launch.py"),
                                              launch_arguments={"params_file": params,
                                                                "use_composition": "False"}.items())]),
    ])
