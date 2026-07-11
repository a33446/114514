import cv2
import torch
import os
import subprocess
import threading
from datetime import datetime
from ultralytics import YOLO
from config import get_config
from detection import DetectionEngine

config = get_config()


class VideoProcessor:
    """视频处理器类（支持上传视频文件分析）"""

    def __init__(self):
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = YOLO("./yolov8s.pt").to(self.device)
        self.engine = DetectionEngine(self.model)  # 共享检测引擎

        # ---------- 处理进度跟踪 ----------
        self.processing = False
        self.progress = 0            # 0~100
        self.status_text = "空闲"     # 当前状态描述
        self.result = None           # 处理完成后的结果
        self.error = None            # 错误信息
        self._alarms = []            # 处理过程中收集的报警信息
        self._lock = threading.Lock()

        # 确保目录存在
        os.makedirs(config.ALARM_SAVE_DIR, exist_ok=True)
        os.makedirs(config.UPLOAD_DIR, exist_ok=True)
        os.makedirs(config.PROCESSED_DIR, exist_ok=True)

        print(f"[系统] YOLO模型加载完成，运行设备: {self.device}")

    # ====================== 状态管理 ======================
    def reset_state(self):
        """重置处理状态"""
        self.engine.reset()
        self.progress = 0
        self.processing = False
        self.result = None
        self.error = None
        self._alarms = []
        self.status_text = "空闲"

    def get_status(self):
        """获取当前处理状态（供前端轮询）"""
        with self._lock:
            return {
                'processing': self.processing,
                'progress': self.progress,
                'status': self.status_text,
                'error': self.error,
                'result': self.result,
            }

    # ====================== 视频文件处理 ======================
    def process_video_file(self, app, input_path, output_path):
        """
        异步处理上传的视频文件：
        - 逐帧检测并绘制标注
        - 输出处理后的视频
        - 记录报警信息到数据库
        在后台线程中执行，通过 get_status() 轮询进度。
        """
        self.reset_state()
        self.processing = True
        self.status_text = "正在处理视频..."

        thread = threading.Thread(
            target=self._process_video_thread,
            args=(app, input_path, output_path),
            daemon=True
        )
        thread.start()

    def _process_video_thread(self, app, input_path, output_path):
        """后台线程：逐帧处理视频"""
        cap = None
        out = None
        try:
            cap = cv2.VideoCapture(input_path)
            if not cap.isOpened():
                raise RuntimeError("无法打开视频文件，请检查格式是否受支持")

            fps = cap.get(cv2.CAP_PROP_FPS) or 25
            frame_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            frame_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

            print(f"[系统] 开始处理视频: {input_path}")
            print(f"       分辨率={frame_w}x{frame_h}, FPS={fps:.1f}, 总帧数={total_frames}")

            # 使用 mp4v 编码写入（OpenCV通用支持）
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            out = cv2.VideoWriter(output_path, fourcc, fps, (frame_w, frame_h))

            frame_idx = 0
            while True:
                ret, frame = cap.read()
                if not ret:
                    break

                frame_show, alarm_info = self.engine.process_frame(frame)
                out.write(frame_show)

                if alarm_info:
                    self._alarms.append(alarm_info)

                frame_idx += 1
                if total_frames > 0:
                    with self._lock:
                        self.progress = int(frame_idx / total_frames * 100)

            # 释放资源
            if cap:
                cap.release()
            if out:
                out.release()

            # 尝试转码为 H.264 以确保浏览器可直接播放
            self.status_text = "正在优化视频编码..."
            h264_ok = self._convert_to_h264(output_path)
            if h264_ok:
                print("[系统] 视频已转码为 H.264（浏览器可直接播放）")
            else:
                print("[系统] 未检测到 ffmpeg，视频保持 mp4v 编码（可能无法在浏览器内播放，但仍可下载）")

            # 将报警记录写入数据库
            self.status_text = "正在保存报警记录..."
            with app.app_context():
                from database import add_alarm_record
                for alarm in self._alarms:
                    add_alarm_record(alarm['type'], alarm['image_path'])

            # 组装结果
            result = {
                'output_video': f"static/processed/{os.path.basename(output_path)}",
                'total_frames': frame_idx,
                'alarm_count': len(self._alarms),
                'alarms': self._alarms,
                'h264': h264_ok,
            }

            with self._lock:
                self.progress = 100
                self.result = result
                self.status_text = "处理完成"

            print(f"[系统] 视频处理完成: 共 {frame_idx} 帧, 触发报警 {len(self._alarms)} 次")

        except Exception as e:
            if cap:
                cap.release()
            if out:
                out.release()
            with self._lock:
                self.error = str(e)
                self.status_text = "处理失败"
            print(f"[错误] 视频处理失败: {e}")

        finally:
            with self._lock:
                self.processing = False

    def _convert_to_h264(self, video_path):
        """
        尝试用 ffmpeg 将 mp4v 编码转为 H.264 编码，
        使视频能在浏览器 <video> 标签中直接播放。
        转换成功后原文件被替换；ffmpeg 不存在则返回 False。
        """
        temp_path = video_path.replace('.mp4', '_h264_tmp.mp4')
        try:
            result = subprocess.run(
                [
                    'ffmpeg', '-y',
                    '-i', video_path,
                    '-c:v', 'libx264',
                    '-preset', 'fast',
                    '-crf', '23',
                    '-c:a', 'aac',
                    '-movflags', '+faststart',
                    temp_path
                ],
                capture_output=True,
                timeout=600
            )
            if result.returncode == 0 and os.path.exists(temp_path):
                os.replace(temp_path, video_path)
                return True
            if os.path.exists(temp_path):
                os.remove(temp_path)
            return False
        except (FileNotFoundError, subprocess.TimeoutExpired):
            if os.path.exists(temp_path):
                os.remove(temp_path)
            return False


# 全局实例
video_processor = VideoProcessor()
