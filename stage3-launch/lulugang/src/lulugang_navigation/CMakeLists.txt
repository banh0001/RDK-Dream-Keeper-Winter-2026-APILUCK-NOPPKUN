cmake_minimum_required(VERSION 3.5)
project(lulugang_navigation)

find_package(ament_cmake REQUIRED)

# install ทุกโฟลเดอร์ไปที่ share/lulugang_navigation/
# FindPackageShare จะหาไฟล์จากตรงนี้ตอน launch
install(DIRECTORY config maps launch rviz
  DESTINATION share/${PROJECT_NAME}
)

ament_package()