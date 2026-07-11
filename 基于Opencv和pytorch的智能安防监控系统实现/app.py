import os
from flask import Flask, render_template, Response, jsonify, request
from werkzeug.utils import secure_filename
from config import get_config
from database import init_db, add_alarm_record, get_alarm_stats
from video_processor import video_processor
from camera_monitor import init_camera_monitor
from datetime import datetime

# 初始化应用
config = get_config()
app = Flask(__name__)
app.config.from_object(config)

# 初始化数据库
init_db(app)

# 初始化摄像头监测器（共享 video_processor 已加载的 YOLO 模型）
camera_monitor = init_camera_monitor(video_processor.model)


# ===================== 工具函数 =====================
def allowed_file(filename):
    """检查上传文件扩展名是否合法"""
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in config.ALLOWED_EXTENSIONS


# ===================== 页面路由 =====================
@app.route('/')
def index():
    """首页"""
    return render_template('index.html')


# ===================== 视频上传分析路由 =====================
@app.route('/upload', methods=['POST'])
def upload_video():
    """上传视频文件并启动分析处理"""
    # 如果正在处理中，拒绝新请求
    if video_processor.processing:
        return jsonify({'error': '当前正在处理视频，请等待完成后再上传'}), 409

    if 'video' not in request.files:
        return jsonify({'error': '未检测到上传文件'}), 400

    file = request.files['video']
    if file.filename == '':
        return jsonify({'error': '未选择文件'}), 400

    if not allowed_file(file.filename):
        return jsonify({'error': f'不支持的文件格式，允许: {", ".join(config.ALLOWED_EXTENSIONS)}'}), 400

    try:
        # 安全保存上传文件
        filename = secure_filename(file.filename)
        if not filename:
            filename = 'video.mp4'
        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        # 保留原始扩展名
        ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else 'mp4'
        saved_name = f"upload_{now_str}.{ext}"
        saved_path = os.path.join(config.UPLOAD_DIR, saved_name)
        file.save(saved_path)

        # 输出处理后的视频路径
        output_name = f"processed_{now_str}.mp4"
        output_path = os.path.join(config.PROCESSED_DIR, output_name)

        # 启动后台处理线程
        video_processor.process_video_file(app, saved_path, output_path)

        return jsonify({
            'success': True,
            'message': '视频已上传，正在分析...',
            'filename': saved_name
        }), 200

    except Exception as e:
        app.logger.error(f"视频上传失败: {e}")
        return jsonify({'error': f'视频上传失败: {e}'}), 500


@app.route('/progress')
def get_progress():
    """查询视频处理进度（前端轮询）"""
    try:
        status = video_processor.get_status()
        return jsonify(status)
    except Exception as e:
        app.logger.error(f"获取进度失败: {e}")
        return jsonify({'error': '获取进度失败'}), 500


# ===================== 摄像头实时监测路由 =====================
@app.route('/camera/start', methods=['POST'])
def camera_start():
    """启动摄像头监测"""
    try:
        source = request.json.get('source') if request.is_json else None
        result = camera_monitor.start(app, source)
        if 'error' in result:
            return jsonify(result), 400
        return jsonify(result), 200
    except Exception as e:
        app.logger.error(f"摄像头启动失败: {e}")
        return jsonify({'error': f'摄像头启动失败: {e}'}), 500


@app.route('/camera/stop', methods=['POST'])
def camera_stop():
    """停止摄像头监测"""
    try:
        result = camera_monitor.stop()
        return jsonify(result), 200
    except Exception as e:
        app.logger.error(f"摄像头停止失败: {e}")
        return jsonify({'error': f'摄像头停止失败: {e}'}), 500


@app.route('/camera/feed')
def camera_feed():
    """MJPEG 视频流接口"""
    if not camera_monitor.running:
        return jsonify({'error': '摄像头未启动，请先点击开始监测'}), 400
    try:
        return Response(camera_monitor.gen_stream(),
                        mimetype='multipart/x-mixed-replace; boundary=frame')
    except Exception as e:
        app.logger.error(f"视频流获取失败: {e}")
        return jsonify({'error': '视频流获取失败'}), 500


@app.route('/camera/status')
def camera_status():
    """查询摄像头监测状态与报警列表（前端轮询）"""
    try:
        return jsonify(camera_monitor.get_status())
    except Exception as e:
        app.logger.error(f"获取摄像头状态失败: {e}")
        return jsonify({'error': '获取摄像头状态失败'}), 500


# ===================== 报警数据路由 =====================
@app.route('/alarm_data')
def get_alarm_data():
    """获取报警统计数据（给ECharts）"""
    try:
        stats = get_alarm_stats(days=config.ALARM_STATS_DAYS)
        return jsonify(stats)
    except Exception as e:
        app.logger.error(f"获取报警数据失败: {e}")
        return jsonify({'error': '获取报警数据失败'}), 500


@app.route('/api/alarm', methods=['POST'])
def api_alarm():
    """API接口：手动触发报警测试"""
    try:
        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        alarm_record = add_alarm_record('手动测试', f'static/test_{now_str}.jpg')
        return jsonify({
            'success': True,
            'message': '报警记录已添加',
            'data': alarm_record.to_dict()
        }), 201
    except Exception as e:
        app.logger.error(f"添加报警记录失败: {e}")
        return jsonify({'error': '添加报警记录失败'}), 500


# ===================== 错误处理 =====================
@app.errorhandler(404)
def not_found(error):
    """404错误处理"""
    return jsonify({'error': '页面未找到'}), 404


@app.errorhandler(413)
def too_large(error):
    """上传文件过大"""
    return jsonify({'error': f'文件过大，最大支持 {config.MAX_CONTENT_LENGTH // (1024*1024)}MB'}), 413


@app.errorhandler(500)
def internal_error(error):
    """500错误处理"""
    app.logger.error(f"服务器内部错误: {error}")
    return jsonify({'error': '服务器内部错误'}), 500


@app.errorhandler(Exception)
def handle_exception(error):
    """全局异常处理"""
    app.logger.error(f"未处理的异常: {error}", exc_info=True)
    return jsonify({'error': '服务器异常'}), 500


# ===================== 程序入口 =====================
def main():
    """主函数"""
    print("[系统] 智能安防监控系统启动中...")
    print("[系统] 功能: 视频上传分析 + 摄像头实时监测")

    try:
        # 开启服务，局域网可访问
        app.run(host="0.0.0.0", port=5000, debug=config.DEBUG)
    except Exception as e:
        print(f"[错误] 服务启动失败: {e}")
    finally:
        # 退出时释放摄像头资源
        if camera_monitor.running:
            camera_monitor.stop()
        print("[系统] 智能安防监控系统已关闭")


if __name__ == '__main__':
    main()
