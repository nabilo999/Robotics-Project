"""Start map localization and LiDAR alongside the existing Teleoperate driver."""

from ament_index_python.packages import get_package_share_path
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def localization_nodes(context):
    map_yaml = LaunchConfiguration("map_yaml").perform(context)
    if not map_yaml:
        return []

    nav_config = get_package_share_path("stretch_nav2") / "config"
    pose = LaunchConfiguration("initial_pose").perform(context)
    amcl_params = []
    if pose:
        x, y, yaw = map(float, pose.split())
        amcl_params = [{"set_initial_pose": True, "initial_pose": {"x": x, "y": y, "yaw": yaw}}]

    return [
        Node(package="nav2_map_server", executable="map_server", name="map_server",
             parameters=[{"yaml_filename": map_yaml}], output="screen"),
        Node(package="nav2_amcl", executable="amcl", name="amcl", output="screen",
             parameters=[str(nav_config / "original_nav2_params.yaml"),
                         str(nav_config / "nav2_params_core.yaml"), *amcl_params],
             # The stock Web Teleoperation launcher requests global relocalization
             # unconditionally. Preserve the position handed over from Patrol.
             remappings=[("/reinitialize_global_localization",
                          "/dashboard_teleop/reinitialize_global_localization")]),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
             name="lifecycle_manager_localization", output="screen",
             parameters=[{"autostart": True, "node_names": ["map_server", "amcl"]}]),
    ]


def generate_launch_description():
    core_launch = get_package_share_path("stretch_core") / "launch"
    lidar = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(str(core_launch / "dual_hesai.launch.py")),
        launch_arguments={"filter_type": "sor_ransac"}.items(),
    )
    return LaunchDescription([
        DeclareLaunchArgument("map_yaml", default_value=""),
        DeclareLaunchArgument("initial_pose", default_value="", description="Map pose: x y yaw"),
        lidar,
        OpaqueFunction(function=localization_nodes),
    ])
