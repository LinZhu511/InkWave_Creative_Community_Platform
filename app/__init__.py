from flask import Flask
from config import Config
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager

# 初始化插件
db = SQLAlchemy()
login = LoginManager()

def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # 绑定插件
    db.init_app(app)
    login.init_app(app)

    # 注册路由
    with app.app_context():
        from app import routes, models
        # 这里不要写 db.create_all()，因为你已经有数据库表了

    return app