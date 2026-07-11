"""
检测引擎模块
将 YOLO 目标检测、移动侦测、入侵区域判定抽离为独立引擎，
供「视频上传分析」和「摄像头实时监测」两个模块复用，避免代码重复。
"""

import cv2
import os
from datetime import datetime
from config import get_config

config = get_config()


class DetectionEngine:
    """检测引擎：封装单帧检测逻辑，每个使用者拥有独立状态"""

    def __init__(self, model):
        """
        Args:
            model: 已加载的 YOLO 模型实例（共享，避免重复加载）
        """
        self.model = model
        self.prev_frame = None
        self.cool_down_cnt = 0

    def reset(self):
        """重置帧间状态（每次开始新一轮检测前调用）"""
        self.prev_frame = None
        self.cool_down_cnt = 0

    # ====================== 检测算法 ======================
    def detect_motion(self, gray_prev, gray_curr):
        """移动侦测"""
        diff = cv2.absdiff(gray_prev, gray_curr)
        _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
        return cv2.countNonZero(thresh) > 300

    def check_intrusion(self, box, area):
        """判断目标是否进入入侵区域"""
        x1, y1, x2, y2 = box
        ax1, ay1 = area[0]
        ax2, ay2 = area[1]
        return not (x2 < ax1 or x1 > ax2 or y2 < ay1 or y1 > ay2)

    def process_frame(self, frame):
        """
        处理单帧图像：检测 + 绘制标注 + 报警判定
        Returns: (frame_show, alarm_info)
        """
        frame_show = frame.copy()
        h, w = frame.shape[:2]
        gray_curr = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # 1. 移动检测
        is_motion = False
        if self.prev_frame is not None:
            is_motion = self.detect_motion(self.prev_frame, gray_curr)
        self.prev_frame = gray_curr.copy()

        # 2. YOLO目标检测（仅检测人 class id=0）
        results = self.model(frame, conf=config.CONF_THRESH, classes=[0], verbose=False)
        person_list = []
        intrusion_alarm = False

        # 绘制入侵区域
        cv2.rectangle(frame_show, config.INTRUSION_AREA[0], config.INTRUSION_AREA[1], (0, 255, 255), 2)
        cv2.putText(frame_show, "Intrusion Area",
                    (config.INTRUSION_AREA[0][0], config.INTRUSION_AREA[0][1] - 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)

        # 解析检测框
        for res in results:
            for box in res.boxes:
                xyxy = box.xyxy[0].cpu().numpy().astype(int)
                x1, y1, x2, y2 = xyxy
                person_list.append(xyxy)

                # 绘制人员框
                cv2.rectangle(frame_show, (x1, y1), (x2, y2), (0, 0, 255), 2)
                cv2.putText(frame_show, "Person", (x1, y1 - 8),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)

                # 判断入侵
                if self.check_intrusion(xyxy, config.INTRUSION_AREA):
                    intrusion_alarm = True

        # 3. 报警逻辑
        trigger_alarm = is_motion or intrusion_alarm
        alarm_info = None

        if self.cool_down_cnt > 0:
            self.cool_down_cnt -= 1

        if trigger_alarm and self.cool_down_cnt == 0:
            self.cool_down_cnt = config.ALARM_COOLDOWN
            now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            img_name = f"alarm_{now_str}.jpg"
            img_full_path = os.path.join(config.ALARM_SAVE_DIR, img_name)

            # 保存报警截图
            cv2.imwrite(img_full_path, frame_show)

            alarm_type = "区域入侵" if intrusion_alarm else "异常移动"
            alarm_info = {
                'type': alarm_type,
                'image_path': f"static/{img_name}",
                'timestamp': now_str
            }

            print(f"[报警] {alarm_type} 已记录: {img_name}")

        # 界面文字提示
        cv2.putText(frame_show, f"Motion: {'ON' if is_motion else 'OFF'}", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)
        cv2.putText(frame_show, f"Person: {len(person_list)}", (10, 60),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

        if trigger_alarm:
            cv2.putText(frame_show, "!!! ALARM !!!", (w // 2 - 80, h - 20),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)

        return frame_show, alarm_info
