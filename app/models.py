from app import db, login
from flask_login import UserMixin
from datetime import datetime
from sqlalchemy import desc, func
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

    def follow(self, user):
        if user and not self.is_following(user):
            follow = Follow(follower_id=self.user_id, following_id=user.user_id)
            db.session.add(follow)

    def unfollow(self, user):
        if user and self.is_following(user):
            Follow.query.filter_by(
                follower_id=self.user_id,
                following_id=user.user_id,
            ).delete()

    def is_following(self, user):
        if not user:
            return False
        return Follow.query.filter_by(
            follower_id=self.user_id,
            following_id=user.user_id,
        ).count() > 0

    def followers_count(self):
        return Follow.query.filter_by(following_id=self.user_id).count()

    def following_count(self):
        return Follow.query.filter_by(follower_id=self.user_id).count()

    def total_likes_on_posts(self):
        """该用户所有帖子在 post_likes 表中的点赞总数（单条 SQL，避免 N+1）。"""
        n = (
            db.session.query(func.count())
            .select_from(post_likes)
            .join(Post, Post.post_id == post_likes.c.post_id)
            .filter(Post.user_id == self.user_id)
            .scalar()
        )
        return int(n or 0)


class Follow(db.Model):
    """
    关注关系表
    列结构对应你给出的数据库定义：
    - follow_id
    - follower_id
    - following_id
    - created_at
    """
    __tablename__ = 'follows'

    follow_id = db.Column(db.Integer, primary_key=True)
    follower_id = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=False, index=True)
    following_id = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class Admin(db.Model):
    """
    Admin authentication model.
    Note: This assumes your MySQL table is named `admin`.
    """
    __tablename__ = 'admin'

    admin_id = db.Column(db.Integer, primary_key=True)
    admin_name = db.Column(db.String(100), nullable=False)
    admin_email = db.Column(db.String(100), unique=True, nullable=False)
    admin_password = db.Column(db.String(255), nullable=False)

    role = db.Column(db.Enum('super', 'moderator'), nullable=False, default='moderator')
    status = db.Column(db.Enum('active', 'banned'), nullable=False, default='active')

    def check_password(self, password_text: str) -> bool:
        """
        Check password.
        Uses Werkzeug hash verification; if the stored value isn't a valid hash,
        falls back to plain-text equality for compatibility.
        """
        try:
            return check_password_hash(self.admin_password, password_text)
        except Exception:
            return self.admin_password == password_text

    def set_password(self, password_text: str) -> None:
        self.admin_password = generate_password_hash(password_text)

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
    # 与 MySQL ENUM('image','text','discuss','video') 一致
    area_type = db.Column(
        db.Enum('image', 'text', 'discuss', 'video', name='posts_area_type'),
        default='text',
    )
    views = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    # 与 MySQL ENUM('public','private','friends') 一致
    visibility = db.Column(
        db.Enum('public', 'private', 'friends', name='posts_visibility'),
        default='public',
    )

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


class UserInteraction(db.Model):
    __tablename__ = 'user_interactions'

    interaction_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=False, index=True)
    post_id = db.Column(db.Integer, db.ForeignKey('posts.post_id'), nullable=False, index=True)
    action = db.Column(db.Enum('like', 'view'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    user = db.relationship('User', backref=db.backref('interactions', lazy='dynamic'))
    post = db.relationship('Post', backref=db.backref('interactions', lazy='dynamic'))


class Message(db.Model):
    __tablename__ = 'messages'

    message_id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=False, index=True)
    # DB 里这列实际叫 receiver_id（旧表结构），代码层仍统一叫 recipient_id
    recipient_id = db.Column('receiver_id', db.Integer, db.ForeignKey('users.user_id'), nullable=False, index=True)
    # DB legacy column name is `message`; keep Python attribute as `content`
    content = db.Column('message', db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    sender = db.relationship('User', foreign_keys=[sender_id], backref=db.backref('sent_messages', lazy='dynamic'))
    recipient = db.relationship('User', foreign_keys=[recipient_id], backref=db.backref('received_messages', lazy='dynamic'))


class Notification(db.Model):
    __tablename__ = 'notifications'

    notification_id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=False, index=True)  # recipient
    actor_user_id = db.Column(db.Integer, db.ForeignKey('users.user_id'), nullable=True, index=True)
    type = db.Column(db.Enum('like', 'comment', 'message', 'follow'), nullable=False, index=True)

    post_id = db.Column(db.Integer, db.ForeignKey('posts.post_id'), nullable=True, index=True)
    comment_id = db.Column(db.Integer, db.ForeignKey('comments.comment_id'), nullable=True, index=True)
    message_id = db.Column(db.Integer, db.ForeignKey('messages.message_id'), nullable=True, index=True)

    content = db.Column(db.String(255))
    is_read = db.Column(db.Boolean, default=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    user = db.relationship('User', foreign_keys=[user_id], backref=db.backref('notifications', lazy='dynamic'))
    actor = db.relationship('User', foreign_keys=[actor_user_id])


class PostReport(db.Model):
    """用户举报帖子，管理员可驳回或确认后删帖。"""
    __tablename__ = 'post_reports'

    report_id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(
        db.Integer,
        db.ForeignKey('posts.post_id', ondelete='CASCADE'),
        nullable=False,
        index=True,
    )
    reporter_id = db.Column(
        db.Integer,
        db.ForeignKey('users.user_id', ondelete='CASCADE'),
        nullable=False,
        index=True,
    )
    reason = db.Column(db.String(500))
    status = db.Column(
        db.Enum('pending', 'dismissed', name='post_report_status'),
        nullable=False,
        default='pending',
        index=True,
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    reviewer_admin_id = db.Column(
        db.Integer,
        db.ForeignKey('admin.admin_id', ondelete='SET NULL'),
        nullable=True,
    )

    post = db.relationship(
        'Post',
        backref=db.backref('reports', lazy='dynamic', passive_deletes=True),
    )
    reporter = db.relationship('User', foreign_keys=[reporter_id])


@login.user_loader
def load_user(id):
    return User.query.get(int(id))