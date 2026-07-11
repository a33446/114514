from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta
from config import get_config

db = SQLAlchemy()


class AlarmRecord(db.Model):
    """报警记录模型"""
    __tablename__ = "alarm_record"
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    alarm_time = db.Column(db.DateTime, default=datetime.now, nullable=False)
    alarm_type = db.Column(db.String(30), nullable=False)
    image_path = db.Column(db.String(100))
    
    def __repr__(self):
        return f"<AlarmRecord {self.id}: {self.alarm_type} at {self.alarm_time}>"
    
    def to_dict(self):
        """转换为字典格式"""
        return {
            'id': self.id,
            'alarm_time': self.alarm_time.strftime('%Y-%m-%d %H:%M:%S'),
            'alarm_type': self.alarm_type,
            'image_path': self.image_path
        }


def init_db(app):
    """初始化数据库"""
    db.init_app(app)
    with app.app_context():
        db.create_all()


def add_alarm_record(alarm_type, image_path):
    """添加报警记录"""
    try:
        new_record = AlarmRecord(alarm_type=alarm_type, image_path=image_path)
        db.session.add(new_record)
        db.session.commit()
        return new_record
    except Exception as e:
        db.session.rollback()
        raise e


def get_alarm_stats(days=7):
    """获取指定天数内的报警统计数据"""
    end = datetime.now()
    start = end - timedelta(days=days)
    
    records = db.session.query(
        db.func.date(AlarmRecord.alarm_time).label('date'),
        db.func.count(AlarmRecord.id).label('count')
    ).filter(AlarmRecord.alarm_time >= start).group_by(db.func.date(AlarmRecord.alarm_time)).all()
    
    return {
        'dates': [str(record.date) for record in records],
        'counts': [record.count for record in records]
    }


def get_all_alarm_records():
    """获取所有报警记录"""
    return AlarmRecord.query.order_by(AlarmRecord.alarm_time.desc()).all()


def get_alarm_record_by_id(record_id):
    """根据ID获取报警记录"""
    return AlarmRecord.query.get(record_id)


def delete_alarm_record(record_id):
    """删除报警记录"""
    record = get_alarm_record_by_id(record_id)
    if record:
        db.session.delete(record)
        db.session.commit()
        return True
    return False
