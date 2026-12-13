cmake_minimum_required(VERSION 3.5)
project(lulugang_gazebo)

find_package(ament_cmake REQUIRED)

# install ทุกโฟลเดอร์ไปที่ share/lulugang_navigation/
# FindPackageShare จะหาไฟล์จากตรงนี้ตอน launch
install(DIRECTORY launch worlds config rviz models
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
