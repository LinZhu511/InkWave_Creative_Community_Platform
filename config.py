import os

class Config:
    # 秘钥，用于保护表单数据，防止CSRF攻击
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-key-for-my-grad-project-2025'
    
    # 数据库连接配置
    # 用户名: root, 密码: 225685, 地址: localhost, 端口: 3306
    # 请确保 grad_project 是你在 MySQL 中创建的数据库名
    SQLALCHEMY_DATABASE_URI = 'mysql+pymysql://root:225685@localhost:3306/creative_platform'
    
    # 关闭对模型修改的监控，提高性能
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # 进阶配置：允许上传的最大文件大小 (例如 16MB)
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024

    # OpenAI (used for suggested tags)
    OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY')
    OPENAI_TAG_MODEL = os.environ.get('OPENAI_TAG_MODEL') or 'gpt-4o-mini'