import os
from datetime import timedelta


# 不用 .env，直接运行
# load_dotenv()


class Config:
    """应用配置类（已改为 SQLite 无需数据库）"""

    # Flask 配置
    DEBUG = True
    SECRET_KEY = 'security_system_secret_key'

    # ====================== 数据库：SQLite ======================
    SQLALCHEMY_DATABASE_URI = 'sqlite:///alarm.db'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_recycle': 300,
        'pool_pre_ping': True
    }

    # 路径配置
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    STATIC_DIR = os.path.join(BASE_DIR, 'static')
    ALARM_SAVE_DIR = STATIC_DIR                          # 报警截图保存目录

    # ====================== 视频上传配置 ======================
    UPLOAD_DIR = os.path.join(BASE_DIR, 'uploads')       # 原始上传视频目录
    PROCESSED_DIR = os.path.join(STATIC_DIR, 'processed')  # 处理后视频目录（Flask可直接静态服务）
    MAX_CONTENT_LENGTH = 500 * 1024 * 1024               # 上传大小上限 500MB
    ALLOWED_EXTENSIONS = {'mp4', 'avi', 'mov', 'mkv', 'flv', 'wmv'}

    # ====================== 摄像头实时监测配置 ======================
    CAMERA_SOURCE = 0          # 0=电脑自带摄像头，也可填 RTSP/HTTP 流地址
    CAMERA_WIDTH = 640
    CAMERA_HEIGHT = 480

    # 算法参数
    CONF_THRESH = 0.5

    # 入侵区域坐标 (左上, 右下)
    INTRUSION_AREA = [
        (200, 150),
        (500, 400)
    ]

    ALARM_COOLDOWN = 20

    # 报警统计时间范围
    ALARM_STATS_DAYS = 7

    # 定时任务配置
    CHART_UPDATE_INTERVAL = 3000


class DevelopmentConfig(Config):
    """开发环境配置"""
    DEBUG = True


class ProductionConfig(Config):
    """生产环境配置"""
    DEBUG = False


def get_config():
    """根据环境变量获取配置"""
    return DevelopmentConfig()
