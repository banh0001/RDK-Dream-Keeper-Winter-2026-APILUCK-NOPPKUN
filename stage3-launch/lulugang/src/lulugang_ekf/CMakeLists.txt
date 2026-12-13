cmake_minimum_required(VERSION 3.5)
project(lulugang_ekf)

find_package(ament_cmake REQUIRED)

install(DIRECTORY config
  DESTINATION share/${PROJECT_NAME}
)

ament_package()