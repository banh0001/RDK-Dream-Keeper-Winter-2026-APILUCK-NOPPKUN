# LULU robot runtime (ROS 2 Jazzy) for RDK X5 (Ubuntu 22.04 host)
# base already has ROS 2 Jazzy + micro_ros_agent (/uros_ws)
FROM microros/micro-ros-agent:jazzy

RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential python3-colcon-common-extensions \
      ros-jazzy-robot-localization \
      ros-jazzy-robot-state-publisher \
      ros-jazzy-joint-state-publisher \
      ros-jazzy-xacro \
      ros-jazzy-teleop-twist-keyboard \
    && rm -rf /var/lib/apt/lists/*

COPY entrypoint.sh /lulugang_entrypoint.sh
RUN chmod +x /lulugang_entrypoint.sh
WORKDIR /lulugang
ENTRYPOINT ["/lulugang_entrypoint.sh"]
CMD ["bash"]

# extra packages (separate layer so the big layer above stays cached)
RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-jazzy-vision-msgs \
    && rm -rf /var/lib/apt/lists/*
