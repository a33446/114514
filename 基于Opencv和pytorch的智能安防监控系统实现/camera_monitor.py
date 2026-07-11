"""
摄像头实时监测模块
- 后台线程持续读取摄像头帧并执行检测
- 通过 MJPEG 将处理后的画面推送到前端
- 实时记录报警信息到数据库
- 支持 start / stop 控制
"""

import cv2
import time
import threading
from config import get_config
from detection import DetectionEngine

config = get_config()


class CameraMonitor:
    """摄像头实时监测器"""

    def __init__(self, model):
        """
        Args:
            model: 已加载的 YOLO 模型实例（与 VideoProcessor 共享，避免重复加载）
        """
        self.engine = DetectionEngine(model)
        self.cap = None
        self.app = None

        # 运行状态
        self.running = False
        self._thread = None
        self._stop_event = threading.Event()

        # 帧缓冲（最新一帧的 JPEG 字节）
        self._latest_frame = None
        self._frame_lock = threading.Lock()

        # 报警统计
        self.alarm_count = 0
        self.recent_alarms = []       # 最近的报警列表（供前端展示）
        self._max_recent = 20         # 最多保留 20 条
        self._stats_lock = threading.Lock()

        print("[系统] 摄像头监测器已初始化")

    # ====================== 控制 ======================
    def start(self, app, source=None):
        """
        启动摄像头监测
        Args:
            app: Flask 应用实例（用于数据库写操作的 app context）
            source: 视频源（None 则使用 config.CAMERA_SOURCE）
        """
        if self.running:
            return {'error': '摄像头监测已在运行中'}

        src = source if source is not None else config.CAMERA_SOURCE
        self.app = app

        try:
            self.cap = cv2.VideoCapture(src)
            if not self.cap.isOpened():
                self.cap = None
                return {'error': f'无法打开摄像头（源={src}），请检查设备连接'}

            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_WIDTH)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_HEIGHT)

            # 重置状态
            self.engine.reset()
            self.alarm_count = 0
            with self._stats_lock:
                self.recent_alarms = []
            self._latest_frame = None
            self._stop_event.clear()
            self.running = True

            # 启动后台监测线程
            self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
            self._thread.start()

            print(f"[系统] 摄像头监测已启动（源={src}）")
            return {'success': True, 'message': '摄像头监测已启动'}

        except Exception as e:
            if self.cap:
                self.cap.release()
                self.cap = None
            self.running = False
            print(f"[错误] 摄像头启动失败: {e}")
            return {'error': f'摄像头启动失败: {e}'}

    def stop(self):
        """停止摄像头监测"""
        if not self.running:
            return {'success': True, 'message': '摄像头监测未在运行'}

        self._stop_event.set()
        self.running = False

        # 等待线程结束
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

        if self.cap:
            self.cap.release()
            self.cap = None

        print("[系统] 摄像头监测已停止")
        return {'success': True, 'message': '摄像头监测已停止'}

    # ====================== 后台监测循环 ======================
    def _monitor_loop(self):
        """后台线程：持续读取帧 → 检测 → 存储最新帧 → 记录报警"""
        consecutive_fail = 0

        while not self._stop_event.is_set():
            ret, frame = self.cap.read()
            if not ret:
                consecutive_fail += 1
                if consecutive_fail > 10:
                    print("[错误] 摄像头连续读取失败，自动停止")
                    self.running = False
                    break
                time.sleep(0.1)
                continue
            consecutive_fail = 0

            # 检测 + 绘制标注
            frame_show, alarm_info = self.engine.process_frame(frame)

            # 编码为 JPEG 并存入帧缓冲
            _, buffer = cv2.imencode('.jpg', frame_show,
                                     [cv2.IMWRITE_JPEG_QUALITY, 80])
            with self._frame_lock:
                self._latest_frame = buffer.tobytes()

            # 处理报警
            if alarm_info:
                self._handle_alarm(alarm_info)

            # 控制帧率，避免 CPU 占满
            self._stop_event.wait(timeout=0.03)  # ~30fps

        # 循环结束，清理
        if self.cap:
            self.cap.release()
            self.cap = None

    def _handle_alarm(self, alarm_info):
        """处理报警：更新统计 + 写入数据库"""
        self.alarm_count += 1
        with self._stats_lock:
            self.recent_alarms.insert(0, alarm_info)
            if len(self.recent_alarms) > self._max_recent:
                self.recent_alarms = self.recent_alarms[:self._max_recent]

        # 写入数据库（需要 app context）
        try:
            with self.app.app_context():
                from database import add_alarm_record
                add_alarm_record(alarm_info['type'], alarm_info['image_path'])
        except Exception as e:
            print(f"[错误] 报警记录写入数据库失败: {e}")

    # ====================== MJPEG 流生成 ======================
    def gen_stream(self):
        """生成 MJPEG 流（供 /camera/feed 路由使用）"""
        while self.running:
            with self._frame_lock:
                frame = self._latest_frame

            if frame is None:
                # 等待第一帧
                time.sleep(0.1)
                continue

            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame + b'\r\n')

            # 控制推送帧率
            time.sleep(0.033)  # ~30fps

    # ====================== 状态查询 ======================
    def get_status(self):
        """获取摄像头监测状态（供前端轮询）"""
        with self._stats_lock:
            alarms = list(self.recent_alarms)
        return {
            'running': self.running,
            'alarm_count': self.alarm_count,
            'recent_alarms': alarms,
        }


# 全局实例（共享 video_processor 的 YOLO 模型，在 app.py 中初始化）
camera_monitor = None


def init_camera_monitor(model):
    """初始化摄像头监测器（共享已有 YOLO 模型）"""
    global camera_monitor
    camera_monitor = CameraMonitor(model)
    return camera_monitor
