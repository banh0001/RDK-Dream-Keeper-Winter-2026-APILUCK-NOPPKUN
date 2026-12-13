cmake_minimum_required(VERSION 3.8)
project(lulugang_description)

# find dependencies
find_package(ament_cmake REQUIRED)
find_package(urdf REQUIRED)
install(
    DIRECTORY launch urdf rviz meshes
    DESTINATION share/${PROJECT_NAME}
)

ament_package()
