from app import db, login
from flask_login import UserMixin
from datetime import datetime
from sqlalchemy import desc
from werkzeug.security import generate_password_hash, check_password_hash

# --- 1. 定义中间关联表 (必须在类定义之前) ---

# 点赞中间表
# 注意：外键指向的是 __tablename__，即 'users' 和 'posts'
post_likes = db.Table('post_likes',
    db.Column('user_id', db.Integer, db.ForeignKey('users.user_id'), primary_key=True),
    db.Column('post_id', db.Integer, db.ForeignKey('posts.post_id'), primary_key=True)
)

# 标签中间表
post_tags = db.Table('post_tags',
    db.Column('post_id', db.Integer, db.ForeignKey('posts.post_id'), primary_key=True),
    db.Column('tag_id', db.Integer, db.ForeignKey('tags.tag_id'), primary_key=True)
)

# --- 2. 实体模型 ---

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    user_id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(255), unique=True, nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password_user = db.Column(db.String(255), nullable=False)
    avatar = db.Column(db.String(200), default='default_avatar.png')
    bio = db.Column(db.Text)
    status = db.Column(db.Enum('active', 'banned'), default='active')

    # 关系绑定
    posts = db.relationship('Post', backref='author', lazy='dynamic')
    # 修正：删掉对不存在的 'Like' 类的引用，使用 secondary 绑定点赞
    liked_posts = db.relationship('Post', secondary=post_likes, backref=db.backref('likers', lazy='dynamic'), lazy='dynamic')

    def get_id(self):
        return str(self.user_id)

    def set_password(self, password_text):
        self.password_user = generate_password_hash(password_text)

    def check_password(self, password_text):
        return check_password_hash(self.password_user, password_text)

class Tag(db.Model):
    __tablename__ = 'tags'
    tag_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)

class Post(db.Model):
    __tablename__ = 'posts'
    post_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.user_id'))
    title = db.Column(db.String(255))
    content = db.Column(db.Text)
    media_path = db.Column(db.String(255))
    area_type = db.Column(db.String(20), default='text') 
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    visibility = db.Column(db.Enum('public', 'private'), default='public')

    # 关系
    tags = db.relationship('Tag', secondary=post_tags, backref=db.backref('posts', lazy='dynamic'))
    comments = db.relationship(
        'Comment', 
        backref='post', 
        lazy='dynamic', 
        cascade="all, delete-orphan",
        order_by='desc(Comment.created_at)'  # 使用 lambda 延迟加载，防止类未定义的错误
    )
    # 注意：这里的 likers 关系通过 User 类里的 backref 已经自动创建了，不需要重复定义

class Comment(db.Model):
    __tablename__ = 'comments'
    comment_id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey('posts.post_id'))
    user_id = db.Column(db.Integer, db.ForeignKey('users.user_id'))
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # 建立与 User 的关联，方便在详情页显示评论者的名字和头像
    author = db.relationship('User', backref=db.backref('my_comments', lazy='dynamic'))

@login.user_loader
def load_user(id):
    return User.query.get(int(id))