# ros_worker.py
import rclpy
from rclpy.node import Node

from geometry_msgs.msg import Twist, PoseStamped
from sensor_msgs.msg import Image
from std_msgs.msg import Bool, Int32, String

from PySide6.QtCore import QThread, Signal

# ───────── 카메라 (cv_bridge / cv2) ─────────
try:
    from cv_bridge import CvBridge
    import cv2  # noqa: F401
    CV_AVAILABLE = True
    print("[INFO] cv_bridge/cv2 사용 가능 → 카메라 표시 활성")
except Exception as e:
    CvBridge = None
    CV_AVAILABLE = False
    print(f"[WARN] cv_bridge/cv2 사용 불가 → 카메라는 비활성 ({e})")

# ───────── Nav2 액션 (QR 위치로 이동) ─────────
try:
    from nav2_msgs.action import NavigateToPose
    from rclpy.action import ActionClient
    NAV2_AVAILABLE = True
    print("[INFO] nav2_msgs 사용 가능 → QR 목적지 이동 활성")
except Exception as e:
    NavigateToPose = None
    ActionClient = None
    NAV2_AVAILABLE = False
    print(f"[WARN] nav2_msgs 사용 불가 → QR 이동은 로그만 ({e})")


class GuiRosNode(Node):
    def __init__(self, worker):
        super().__init__('gui_ros_node')

        self.worker = worker
        self.active_robot = 1  # 1 또는 2

        # ───────── 퍼블리셔 ─────────
        self.cmd_vel_pub_1 = self.create_publisher(Twist, '/robot1/cmd_vel', 10)
        self.cmd_vel_pub_2 = self.create_publisher(Twist, '/robot2/cmd_vel', 10)

        self.estop_pub_1 = self.create_publisher(Bool, '/robot1/emergency_stop', 10)
        self.estop_pub_2 = self.create_publisher(Bool, '/robot2/emergency_stop', 10)

        self.buzzer_pub_1 = self.create_publisher(Bool, '/robot1/security_buzzer', 10)
        self.buzzer_pub_2 = self.create_publisher(Bool, '/robot2/security_buzzer', 10)

        self.active_pub = self.create_publisher(Int32, '/active_robot', 10)

        # ───────── 카메라 구독 ─────────
        if CV_AVAILABLE:
            self.bridge = CvBridge()
        else:
            self.bridge = None

        self.cam_sub_1 = self.create_subscription(
            Image,
            '/robot1/camera/image_raw',
            self.camera_callback_robot1,
            10
        )
        self.cam_sub_2 = self.create_subscription(
            Image,
            '/robot2/camera/image_raw',
            self.camera_callback_robot2,
            10
        )

        # ───────── QR 구독 ─────────
        self.qr_id_sub_1 = self.create_subscription(
            Int32,
            '/robot1/qr_id',
            self.qr_id_callback_robot1,
            10
        )
        self.qr_id_sub_2 = self.create_subscription(
            Int32,
            '/robot2/qr_id',
            self.qr_id_callback_robot2,
            10
        )

        self.qr_pose_sub_1 = self.create_subscription(
            PoseStamped,
            '/robot1/qr_pose',
            self.qr_pose_callback_robot1,
            10
        )
        self.qr_pose_sub_2 = self.create_subscription(
            PoseStamped,
            '/robot2/qr_pose',
            self.qr_pose_callback_robot2,
            10
        )

        # ───────── 로봇별 GUI 로그 구독 ─────────
        # /robot1/gui_log, /robot2/gui_log (std_msgs/String) 가정
        self.log_sub_1 = self.create_subscription(
            String,
            '/robot1/gui_log',
            self.log_callback_robot1,
            10
        )
        self.log_sub_2 = self.create_subscription(
            String,
            '/robot2/gui_log',
            self.log_callback_robot2,
            10
        )

        # 로봇별 마지막 QR id/pose
        self.last_qr_id = {1: None, 2: None}
        self.last_qr_pose = {1: None, 2: None}

        # 로봇별로 저장된 QR 위치들: qr_slots[robot_id][qr_id] = PoseStamped
        self.qr_slots = {1: {}, 2: {}}

        # Nav2 액션 클라이언트
        if NAV2_AVAILABLE:
            self.nav_client_1 = ActionClient(self, NavigateToPose, '/robot1/navigate_to_pose')
            self.nav_client_2 = ActionClient(self, NavigateToPose, '/robot2/navigate_to_pose')
        else:
            self.nav_client_1 = None
            self.nav_client_2 = None

        self.publish_active_robot()

    # =====================================================================
    #   active_robot
    # =====================================================================
    def set_active_robot(self, robot_id: int):
        self.active_robot = robot_id
        self.get_logger().info(f'Active robot changed to {robot_id}')
        self.publish_active_robot()

        # 교대 시 두 로봇 모두 정지
        self.stop_robot(1)
        self.stop_robot(2)

    def publish_active_robot(self):
        msg = Int32()
        msg.data = self.active_robot
        self.active_pub.publish(msg)

    # =====================================================================
    #   수동 조종 (방향키)
    # =====================================================================
    def send_cmd_vel(self, linear_x: float, angular_z: float):
        msg = Twist()
        msg.linear.x = linear_x
        msg.angular.z = angular_z

        if self.active_robot == 1:
            self.cmd_vel_pub_1.publish(msg)
        elif self.active_robot == 2:
            self.cmd_vel_pub_2.publish(msg)

    def stop_robot(self, robot_id: int):
        msg = Twist()
        if robot_id == 1:
            self.cmd_vel_pub_1.publish(msg)
        elif robot_id == 2:
            self.cmd_vel_pub_2.publish(msg)

    # =====================================================================
    #   비상정지 / 부저
    # =====================================================================
    def emergency_stop(self):
        self.get_logger().warn('Emergency stop pressed from GUI')
        self.stop_robot(1)
        self.stop_robot(2)

        msg = Bool()
        msg.data = True
        self.estop_pub_1.publish(msg)
        self.estop_pub_2.publish(msg)

    def trigger_buzzer(self):
        msg = Bool()
        msg.data = True

        if self.active_robot == 1:
            self.buzzer_pub_1.publish(msg)
        elif self.active_robot == 2:
            self.buzzer_pub_2.publish(msg)

    # =====================================================================
    #   자율주행/원점복귀 (껍데기)
    # =====================================================================
    def start_auto(self):
        self.get_logger().info(f'[AUTO] Start auto for robot{self.active_robot}')

    def stop_auto(self):
        self.get_logger().info(f'[AUTO] Stop auto for robot{self.active_robot}')

    def go_home(self):
        self.get_logger().info(f'[AUTO] Go home for robot{self.active_robot}')

    # =====================================================================
    #   카메라 콜백 (→ GUI로 numpy 이미지)
    # =====================================================================
    def camera_callback_robot1(self, msg: Image):
        if not CV_AVAILABLE:
            return
        try:
            cv_image = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        except Exception as e:
            self.get_logger().error(f'Robot1 cv_bridge error: {e}')
            return
        self.worker.image_robot1.emit(cv_image)

    def camera_callback_robot2(self, msg: Image):
        if not CV_AVAILABLE:
            return
        try:
            cv_image = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        except Exception as e:
            self.get_logger().error(f'Robot2 cv_bridge error: {e}')
            return
        self.worker.image_robot2.emit(cv_image)

    # =====================================================================
    #   QR 콜백 (번호 + 위치 저장)
    # =====================================================================
    def qr_id_callback_robot1(self, msg: Int32):
        self.last_qr_id[1] = msg.data

    def qr_id_callback_robot2(self, msg: Int32):
        self.last_qr_id[2] = msg.data

    def qr_pose_callback_robot1(self, msg: PoseStamped):
        self._update_qr_slot(1, msg)

    def qr_pose_callback_robot2(self, msg: PoseStamped):
        self._update_qr_slot(2, msg)

    def _update_qr_slot(self, robot_id: int, pose: PoseStamped):
        self.last_qr_pose[robot_id] = pose
        qr_id = self.last_qr_id[robot_id]
        if qr_id is None:
            return
        if qr_id < 1 or qr_id > 4:
            self.get_logger().warn(f'Robot{robot_id}: unsupported QR id {qr_id}')
            return

        self.qr_slots[robot_id][qr_id] = pose
        self.get_logger().info(
            f'Robot{robot_id}: QR{qr_id} 위치 저장 '
            f'(x={pose.pose.position.x:.2f}, y={pose.pose.position.y:.2f})'
        )

    # =====================================================================
    #   QR 버튼으로 이동 (QR1~4)
    # =====================================================================
    def go_to_qr(self, qr_id: int):
        robot_id = self.active_robot
        pose = self.qr_slots.get(robot_id, {}).get(qr_id)

        if pose is None:
            self.get_logger().warn(
                f'Robot{robot_id}: QR{qr_id} 위치가 아직 없음 (먼저 그 QR을 스캔해야 함)'
            )
            return

        self.get_logger().info(f'Robot{robot_id}: QR{qr_id} 위치로 이동 요청')

        if not NAV2_AVAILABLE:
            self.get_logger().warn('Nav2 없음 → 실제 이동은 안 하고 로그만 찍음')
            return

        client = self.nav_client_1 if robot_id == 1 else self.nav_client_2

        if not client.wait_for_server(timeout_sec=0.5):
            self.get_logger().warn(f'Robot{robot_id}: NavigateToPose 서버 없음')
            return

        goal = NavigateToPose.Goal()
        goal.pose = pose

        send_future = client.send_goal_async(goal)

        def _response_cb(fut):
            gh = fut.result()
            if not gh.accepted:
                self.get_logger().warn(f'Robot{robot_id}: QR{qr_id} 목표 거부됨')
            else:
                self.get_logger().info(f'Robot{robot_id}: QR{qr_id} 목표 수락됨')

        send_future.add_done_callback(_response_cb)

    # =====================================================================
    #   로봇별 GUI 로그 콜백
    # =====================================================================
    def log_callback_robot1(self, msg: String):
        # GUI(QThread) 쪽으로 신호
        self.worker.log_robot1.emit(msg.data)

    def log_callback_robot2(self, msg: String):
        self.worker.log_robot2.emit(msg.data)


class RosWorker(QThread):
    # 카메라용 시그널
    image_robot1 = Signal(object)   # numpy.ndarray
    image_robot2 = Signal(object)

    # 로그용 시그널
    log_robot1 = Signal(str)
    log_robot2 = Signal(str)

    def __init__(self):
        super().__init__()
        self.node: GuiRosNode | None = None

    def run(self):
        rclpy.init(args=None)
        self.node = GuiRosNode(self)
        try:
            rclpy.spin(self.node)
        except KeyboardInterrupt:
            pass
        if self.node is not None:
            self.node.destroy_node()
        rclpy.shutdown()

    # GUI에서 호출하는 래퍼들
    def set_active_robot(self, robot_id: int):
        if self.node is not None:
            self.node.set_active_robot(robot_id)

    def send_cmd_vel(self, linear_x: float, angular_z: float):
        if self.node is not None:
            self.node.send_cmd_vel(linear_x, angular_z)

    def emergency_stop(self):
        if self.node is not None:
            self.node.emergency_stop()

    def trigger_buzzer(self):
        if self.node is not None:
            self.node.trigger_buzzer()

    def start_auto(self):
        if self.node is not None:
            self.node.start_auto()

    def stop_auto(self):
        if self.node is not None:
            self.node.stop_auto()

    def go_home(self):
        if self.node is not None:
            self.node.go_home()

    def go_to_qr(self, qr_id: int):
        if self.node is not None:
            self.node.go_to_qr(qr_id)

