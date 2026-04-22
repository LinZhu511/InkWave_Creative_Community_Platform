import os
import uuid
from datetime import datetime
from functools import wraps
from flask import render_template, redirect, session, url_for, request, flash, current_app, jsonify, abort
from app import db
from app.models import (
    User,
    Post,
    Tag,
    Comment,
    Admin,
    Message,
    Notification,
    UserInteraction,
    post_tags,
    Follow,
    PostReport,
)
from flask import current_app as app
from flask_login import login_user, logout_user, current_user, login_required
from sqlalchemy import or_
from app.services.recommendation_service import get_recommended_posts
from app.services.recommendation import get_hybrid_recommendations

# 1. 首页
@app.route('/')
@app.route('/index')
def index():
    recommended_posts = []
    if current_user.is_authenticated:
        recommended_posts = get_recommended_posts(current_user.user_id)
    return render_template('home.html', recommended_posts=recommended_posts)

# 2. 注册功能
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        # 从 register.html 的 <input name="..."> 获取数据
        uname = request.form.get('username')
        uemail = request.form.get('email')
        upwd = request.form.get('password')

        # 检查逻辑：用户名是否重复
        if User.query.filter_by(username=uname).first():
            return "用户名已被占用，请返回修改。"

        # 创建对象并存入数据库 (注意字段名对应 models.py 里的定义)
        new_user = User(username=uname, email=uemail)
        new_user.set_password(upwd)
        
        try:
            db.session.add(new_user)
            db.session.commit()
            return "<h1>注册成功！</h1><p>你已成功加入平台。</p><a href='/login'>去登录（待开发）</a>"
        except Exception as e:
            db.session.rollback()
            return f"注册失败，错误: {str(e)}"

    # 如果是访问网址（GET），就展示 HTML 页面
    return render_template('register.html')


# 3. 登录登出功能
@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard')) # 登录了直接去仪表盘
    
    if request.method == 'POST':
        uemail = (request.form.get('email') or '').strip()
        upwd = request.form.get('password')
        user = User.query.filter_by(email=uemail).first()
        
        if user and user.check_password(upwd):
            if user.status == 'banned':
                return "该账号已被封禁，无法登录。"
            login_user(user)
            return redirect(url_for('discovery')) # <--- 关键点
        else:
            return "登录失败，请重试。"
    
    return render_template('login.html')

#登出
@app.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('index'))

# --- Admin login (session-based, separate from flask-login user auth) ---
def admin_login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get('admin_id'):
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return wrapper


def _delete_post_entity(post):
    """删除帖子前清理通知、互动、举报等，避免外键阻塞。
    须先删 post_reports：否则 ORM 会尝试把 post_id 置 NULL，而列 NOT NULL 会报错。
    """
    pid = post.post_id
    Notification.query.filter_by(post_id=pid).delete(synchronize_session=False)
    UserInteraction.query.filter_by(post_id=pid).delete(synchronize_session=False)
    PostReport.query.filter_by(post_id=pid).delete(synchronize_session=False)
    post.tags = []
    post.likers = []
    db.session.delete(post)


@app.before_request
def block_banned_user():
    # Applies to normal flask-login users only (not admin session auth).
    if not current_user.is_authenticated:
        return None

    if getattr(current_user, 'status', None) != 'banned':
        return None

    allowed_endpoints = {'login', 'logout', 'static'}
    if request.endpoint in allowed_endpoints:
        return None

    logout_user()
    flash('Your account has been banned. Please contact support.', 'error')
    return redirect(url_for('login'))

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if session.get('admin_id'):
        return redirect(url_for('admin_dashboard'))

    error = None
    if request.method == 'POST':
        admin_email = request.form.get('admin_email')
        admin_password = request.form.get('admin_password')

        admin = Admin.query.filter_by(admin_email=admin_email).first()
        if not admin or not admin.check_password(admin_password):
            error = 'Invalid email or password.'
        elif admin.status != 'active':
            error = 'This admin account is banned.'
        else:
            session['admin_id'] = admin.admin_id
            session['admin_name'] = admin.admin_name
            session['admin_role'] = admin.role
            return redirect(url_for('admin_dashboard'))

    return render_template('admin_login.html', error=error)

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_id', None)
    session.pop('admin_name', None)
    session.pop('admin_role', None)
    return redirect(url_for('index'))

@app.route('/admin/dashboard')
@admin_login_required
def admin_dashboard():
    admin_name = session.get('admin_name') or 'Admin'
    admin_role = session.get('admin_role') or '-'
    page = request.args.get('page', 1, type=int)
    per_page = 20
    user_keyword = (request.args.get('user_q') or '').strip()
    user_status = (request.args.get('user_status') or 'all').strip().lower()

    posts_pagination = Post.query.order_by(Post.created_at.desc()).paginate(
        page=page,
        per_page=per_page,
        error_out=False,
    )
    users_query = User.query
    if user_status in ('active', 'banned'):
        users_query = users_query.filter(User.status == user_status)

    if user_keyword:
        search_conditions = [
            User.username.ilike(f"%{user_keyword}%"),
            User.email.ilike(f"%{user_keyword}%"),
        ]
        if user_keyword.isdigit():
            search_conditions.append(User.user_id == int(user_keyword))
        users_query = users_query.filter(or_(*search_conditions))

    users = users_query.order_by(User.user_id.desc()).limit(50).all()
    pending_reports = (
        PostReport.query.filter_by(status='pending')
        .order_by(PostReport.created_at.desc())
        .all()
    )
    return render_template(
        'admin_dashboard.html',
        admin_name=admin_name,
        admin_role=admin_role,
        users=users,
        posts=posts_pagination.items,
        current_page=posts_pagination.page,
        has_next_page=posts_pagination.has_next,
        user_q=user_keyword,
        user_status=user_status,
        pending_reports=pending_reports,
    )

@app.route('/admin/post/<int:post_id>/delete', methods=['POST'])
@admin_login_required
def admin_delete_post(post_id):
    post = Post.query.get_or_404(post_id)
    post_title = post.title or f"Post#{post.post_id}"
    try:
        _delete_post_entity(post)
        db.session.commit()
        flash(f'Post deleted: {post_title}', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Failed to delete post: {str(e)}', 'error')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/report/<int:report_id>/dismiss', methods=['POST'])
@admin_login_required
def admin_dismiss_report(report_id):
    report = PostReport.query.get_or_404(report_id)
    if report.status != 'pending':
        flash('This report has already been handled.', 'warning')
        return redirect(url_for('admin_dashboard'))
    report.status = 'dismissed'
    report.reviewed_at = datetime.utcnow()
    report.reviewer_admin_id = session.get('admin_id')
    db.session.commit()
    flash('Report dismissed (no violation found or insufficient evidence).', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/report/<int:report_id>/confirm-delete', methods=['POST'])
@admin_login_required
def admin_confirm_report_delete(report_id):
    report = PostReport.query.get_or_404(report_id)
    if report.status != 'pending':
        flash('This report has already been handled.', 'warning')
        return redirect(url_for('admin_dashboard'))
    post = Post.query.get(report.post_id)
    if not post:
        report.status = 'dismissed'
        report.reviewed_at = datetime.utcnow()
        report.reviewer_admin_id = session.get('admin_id')
        db.session.commit()
        flash('Post no longer exists; report closed.', 'warning')
        return redirect(url_for('admin_dashboard'))
    post_title = post.title or f"Post#{post.post_id}"
    try:
        _delete_post_entity(post)
        db.session.commit()
        flash(f'Violation confirmed; post removed: {post_title}', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Delete failed: {str(e)}', 'error')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/user/<int:user_id>/ban', methods=['POST'])
@admin_login_required
def admin_ban_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.status == 'banned':
        flash(f'用户 {user.username} 已经是封禁状态。', 'warning')
        return redirect(url_for('admin_dashboard'))
    try:
        user.status = 'banned'
        db.session.commit()
        flash(f'用户已封禁: {user.username}', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'封禁用户失败: {str(e)}', 'error')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/user/<int:user_id>/unban', methods=['POST'])
@admin_login_required
def admin_unban_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.status == 'active':
        flash(f'用户 {user.username} 已经是正常状态。', 'warning')
        return redirect(url_for('admin_dashboard'))
    try:
        user.status = 'active'
        db.session.commit()
        flash(f'用户已解除封禁: {user.username}', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'解除封禁失败: {str(e)}', 'error')
    return redirect(url_for('admin_dashboard'))

# 4.仪表盘：必须登录，显示个人信息和专属操作
@app.route('/dashboard')
@login_required
def dashboard():
    # 只查当前用户发的帖子
    my_posts = Post.query.filter_by(user_id=current_user.user_id).all()
    total_likes = current_user.total_likes_on_posts()
    return render_template('dashboard.html', posts=my_posts, total_likes=total_likes)


@app.route('/user/<username>/followers')
def user_followers(username):
    user = User.query.filter_by(username=username).first_or_404()
    members = (
        User.query.join(Follow, Follow.follower_id == User.user_id)
        .filter(Follow.following_id == user.user_id)
        .order_by(Follow.created_at.desc())
        .all()
    )
    return render_template(
        'follow_list.html',
        profile_user=user,
        members=members,
        list_title='Followers',
    )


@app.route('/user/<username>/following')
def user_following_list(username):
    user = User.query.filter_by(username=username).first_or_404()
    members = (
        User.query.join(Follow, Follow.following_id == User.user_id)
        .filter(Follow.follower_id == user.user_id)
        .order_by(Follow.created_at.desc())
        .all()
    )
    return render_template(
        'follow_list.html',
        profile_user=user,
        members=members,
        list_title='Following',
    )


@app.route('/user/<username>')
def user_profile(username):
    # 1. 查找用户，如果不存在直接报 404
    user = User.query.filter_by(username=username).first_or_404()
    
    # 2. 获取该用户发布的所有帖子，按时间倒序
    # 注意：这里假设你的 Post 模型里有一个 author 关系或 user_id 字段
    posts = Post.query.filter_by(user_id=user.user_id).order_by(Post.created_at.desc()).all()
    is_following = False
    if current_user.is_authenticated and current_user.user_id != user.user_id:
        is_following = current_user.is_following(user)

    total_likes = user.total_likes_on_posts()

    return render_template(
        'user_profile.html',
        user=user,
        posts=posts,
        is_following=is_following,
        total_likes=total_likes,
    )


@app.route('/user/<username>/follow', methods=['POST'])
@login_required
def follow_user(username):
    target_user = User.query.filter_by(username=username).first_or_404()
    next_url = request.form.get('next') or request.args.get('next')
    if target_user.user_id == current_user.user_id:
        flash('You cannot follow yourself.', 'warning')
        if next_url and next_url.startswith('/'):
            return redirect(next_url)
        return redirect(url_for('user_profile', username=username))
    current_user.follow(target_user)
    db.session.commit()
    # Follow notification
    try:
        db.session.add(
            Notification(
                user_id=target_user.user_id,
                actor_user_id=current_user.user_id,
                type='follow',
                content=f"{current_user.username} started following you.",
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
    flash(f'You are now following {target_user.username}.', 'success')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect(url_for('user_profile', username=username))


@app.route('/user/<username>/unfollow', methods=['POST'])
@login_required
def unfollow_user(username):
    target_user = User.query.filter_by(username=username).first_or_404()
    next_url = request.form.get('next') or request.args.get('next')
    if target_user.user_id == current_user.user_id:
        flash('You cannot unfollow yourself.', 'warning')
        if next_url and next_url.startswith('/'):
            return redirect(next_url)
        return redirect(url_for('user_profile', username=username))
    current_user.unfollow(target_user)
    db.session.commit()
    flash(f'You unfollowed {target_user.username}.', 'success')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect(url_for('user_profile', username=username))

@app.route('/discovery')
def discovery():
    # 1. 获取 URL 参数
    search_query = (request.args.get('q') or '').strip()
    selected_type = request.args.get('type', '')
    
    # 2. 建立基础查询对象
    query = Post.query.filter_by(visibility='public')
    
    # 3. 叠加搜索：作品标题、作者用户名、作者邮箱、标签名（子串匹配，OR）
    if search_query:
        query = (
            query.join(User, Post.user_id == User.user_id)
            .outerjoin(post_tags, post_tags.c.post_id == Post.post_id)
            .outerjoin(Tag, Tag.tag_id == post_tags.c.tag_id)
            .filter(
                or_(
                    Post.title.contains(search_query),
                    User.username.contains(search_query),
                    User.email.contains(search_query),
                    Tag.name.contains(search_query),
                )
            )
            .distinct()
        )
    
    # 4. 叠加分类过滤（核心修改点）
    if selected_type:
        # 建立一个映射，把前端的 'discussion' 转换成数据库里的 'discuss'
        db_type = selected_type
        if selected_type == 'discussion':
            db_type = 'discuss'
            
        # 只有在合法的类型范围内才进行过滤
        if db_type in ['image', 'text', 'discuss', 'video']:
            query = query.filter_by(area_type=db_type)
    
    # 5. 最后统一排序并获取结果
    posts = query.order_by(Post.created_at.desc()).all()
    
    # 6. 返回模板
    return render_template('discovery.html', 
                            posts=posts, 
                            search_query=search_query, 
                            current_type=selected_type) # 这里依然传原来的 selected_type，保证前端按钮高亮


@app.route('/video-feed')
def video_feed():
    posts = (
        Post.query.filter_by(visibility='public', area_type='video')
        .order_by(Post.created_at.desc())
        .all()
    )
    return render_template('video_feed.html', posts=posts)


@app.route('/api/post/<int:post_id>/video-panel')
def api_post_video_panel(post_id):
    """JSON for video-feed side drawer: title, body, tags, comments."""
    post = Post.query.get_or_404(post_id)
    if post.visibility != 'public':
        abort(404)
    comments = post.comments.limit(300).all()
    return jsonify(
        {
            'post_id': post.post_id,
            'title': post.title or '',
            'content': post.content or '',
            'tags': [{'name': t.name} for t in post.tags],
            'comments': [
                {
                    'id': c.comment_id,
                    'username': c.author.username,
                    'avatar': c.author.avatar or 'default_avatar.png',
                    'content': c.content,
                    'created_at': c.created_at.strftime('%m-%d %H:%M') if c.created_at else '',
                }
                for c in comments
            ],
        }
    )


@app.route('/api/post/<int:post_id>/video-comment', methods=['POST'])
@login_required
def api_post_video_comment(post_id):
    """Add comment from video feed drawer; returns JSON (no redirect)."""
    post = Post.query.get_or_404(post_id)
    if post.visibility != 'public':
        abort(404)
    data = request.get_json(silent=True) or {}
    content = (data.get('content') or '').strip()
    if not content:
        return jsonify({'ok': False, 'error': 'empty_content'}), 400
    new_comment = Comment(
        content=content,
        post_id=post_id,
        user_id=current_user.user_id,
    )
    db.session.add(new_comment)
    db.session.commit()
    try:
        post_ref = Post.query.get(post_id)
        if post_ref and post_ref.user_id and post_ref.user_id != current_user.user_id:
            db.session.add(
                Notification(
                    user_id=post_ref.user_id,
                    actor_user_id=current_user.user_id,
                    type='comment',
                    post_id=post_id,
                    comment_id=new_comment.comment_id,
                    content=f"{current_user.username} commented on your post.",
                )
            )
            db.session.commit()
    except Exception:
        db.session.rollback()
    return jsonify(
        {
            'ok': True,
            'comment': {
                'id': new_comment.comment_id,
                'username': current_user.username,
                'avatar': current_user.avatar or 'default_avatar.png',
                'content': new_comment.content,
                'created_at': new_comment.created_at.strftime('%m-%d %H:%M')
                if new_comment.created_at
                else '',
            },
        }
    )


@app.route('/tag/<tag_name>')
def posts_by_tag(tag_name):
    tag = Tag.query.filter_by(name=tag_name).first_or_404()
    posts = (
        Post.query.filter_by(visibility='public')
        .join(post_tags, Post.post_id == post_tags.c.post_id)
        .filter(post_tags.c.tag_id == tag.tag_id)
        .order_by(Post.created_at.desc())
        .all()
    )
    return render_template('tag_feed.html', tag=tag, posts=posts)

@app.route('/notifications')
@login_required
def notifications():
    like_count = Notification.query.filter_by(user_id=current_user.user_id, type='like', is_read=False).count()
    comment_count = Notification.query.filter_by(user_id=current_user.user_id, type='comment', is_read=False).count()
    follow_count = Notification.query.filter_by(user_id=current_user.user_id, type='follow', is_read=False).count()

    # Recent conversations: group messages by the other user and show latest message
    msgs = (
        Message.query.filter(
            (Message.sender_id == current_user.user_id) | (Message.recipient_id == current_user.user_id)
        )
        .order_by(Message.created_at.desc())
        .limit(200)
        .all()
    )
    convo_map = {}
    for m in msgs:
        other_id = m.sender_id if m.sender_id != current_user.user_id else m.recipient_id
        if other_id not in convo_map:
            convo_map[other_id] = m

    other_ids = list(convo_map.keys())
    users = User.query.filter(User.user_id.in_(other_ids)).all() if other_ids else []
    user_map = {u.user_id: u for u in users}

    chats = []
    for other_id, last_msg in convo_map.items():
        other = user_map.get(other_id)
        if not other:
            continue
        unread = Message.query.filter_by(sender_id=other_id, recipient_id=current_user.user_id, is_read=False).count()
        chats.append(
            {
                "other_id": other_id,
                "other_name": other.username,
                "other_avatar": other.avatar or "default_avatar.png",
                "last_message": last_msg.content,
                "time": last_msg.created_at.strftime("%m-%d %H:%M") if last_msg.created_at else "",
                "unread": unread,
            }
        )

    return render_template(
        'notifications.html',
        chats=chats,
        like_count=like_count,
        comment_count=comment_count,
        follow_count=follow_count,
    )



# 设置图片保存路径
UPLOAD_FOLDER = 'app/static/uploads'
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

VIDEO_EXTENSIONS = frozenset(
    {'mp4', 'webm', 'mov', 'mkv', 'm4v', 'avi', 'ogv', '3gp', 'wmv'}
)


def _is_video_upload(file_storage) -> bool:
    """根据扩展名或 Content-Type 判断上传是否为视频。"""
    if not file_storage or not file_storage.filename:
        return False
    name = file_storage.filename.strip()
    if '.' in name:
        ext = name.rsplit('.', 1)[-1].lower()
        if ext in VIDEO_EXTENSIONS:
            return True
    mime = (getattr(file_storage, 'mimetype', None) or getattr(file_storage, 'content_type', None) or '').lower()
    return mime.startswith('video/')

@app.route('/publish', methods=['GET', 'POST'])
@login_required
def publish():
    if request.method == 'POST':
        title = request.form.get('title')
        content = request.form.get('content')
        post_area = request.form.get('post_area')  # 对应 HTML 中 select 的 name
        tag_data = request.form.get('tags')
        file = request.files.get('file')

        filename = None

        # 1. 处理文件上传逻辑
        # 增加 file.filename != '' 判断，防止用户点击了上传但没选文件的情况
        if file and file.filename != '':
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = str(uuid.uuid4()) + '.' + ext
            file.save(os.path.join(UPLOAD_FOLDER, filename))

        # 2. 自动分类：讨论区优先 -> 上传视频为 video -> 其他文件为 image -> 纯文为 text
        if post_area in ('discuss', 'discussion'):
            final_area_type = 'discuss'
        elif filename:
            final_area_type = 'video' if _is_video_upload(file) else 'image'
        else:
            final_area_type = 'text'

        # 3. 创建帖子对象
        # 确保你的 Post 模型里字段名是 area_type
        new_post = Post(
            title=title,
            content=content,
            media_path=filename,       # 仅存储文件名
            area_type=final_area_type, # 存储分类: discussion/image/text
            user_id=current_user.user_id
        )

        # 4. 处理标签逻辑
        if tag_data:
            # 将中英文逗号都替换为空格，然后分割
            tag_list = [t.strip() for t in tag_data.replace(',', ' ').replace('，', ' ').split() if t.strip()]
            for tag_name in tag_list:
                tag = Tag.query.filter_by(name=tag_name).first()
                if not tag:
                    tag = Tag(name=tag_name)
                    db.session.add(tag)
                new_post.tags.append(tag)
        
        # 5. 提交到数据库 (这一步必须在 if 块外面，确保任何发帖都能被保存)
        try:
            db.session.add(new_post)
            db.session.commit()
            print(f"成功发布作品: {title}, 分类为: {final_area_type}")
        except Exception as e:
            db.session.rollback()
            print(f"发布失败，数据库错误: {str(e)}")
            return "发布失败，请检查数据库。 <a href='/publish'>返回</a>"

        return redirect(url_for('dashboard')) 
            
    return render_template('publish.html')


#更改个人信息

@app.route('/settings')
@login_required  # 这个装饰器会自动帮你检查登录，没登录会自动跳到登录页
def edit_profile():
    # 无需手动查询 user，current_user 就是当前登录的对象
    return render_template('edit_profile.html', current_user=current_user)

@app.route('/update_profile', methods=['POST'])
@login_required
def update_profile():
    # 直接使用 current_user 进行修改
    current_user.username = request.form.get('username')
    current_user.email = request.form.get('email')
    
    file = request.files.get('avatar')
    if file and file.filename != '':
        ext = file.filename.rsplit('.', 1)[1].lower()
        filename = f"user_{current_user.user_id}_{uuid.uuid4().hex[:6]}.{ext}"
        
        upload_path = os.path.join('app', 'static', 'avatars')
        if not os.path.exists(upload_path):
            os.makedirs(upload_path)
            
        file.save(os.path.join(upload_path, filename))
        current_user.avatar = filename
    
    db.session.commit()
    return redirect(url_for('dashboard'))

@app.route('/post/<int:post_id>')
def post_detail(post_id):
    post = Post.query.get_or_404(post_id)
    # Track view + increment views
    try:
        post.views = (post.views or 0) + 1
        if current_user.is_authenticated:
            db.session.add(UserInteraction(user_id=current_user.user_id, post_id=post.post_id, action='view'))
        db.session.commit()
    except Exception:
        db.session.rollback()
    # 检查当前用户是否点赞
    is_liked = False
    if current_user.is_authenticated:
        is_liked = current_user in post.likers
    has_pending_report = False
    if current_user.is_authenticated:
        has_pending_report = (
            PostReport.query.filter_by(
                post_id=post.post_id,
                reporter_id=current_user.user_id,
                status='pending',
            ).first()
            is not None
        )
    return render_template(
        'post_detail.html',
        post=post,
        is_liked=is_liked,
        has_pending_report=has_pending_report,
    )


@app.route('/post/<int:post_id>/report', methods=['POST'])
@login_required
def report_post(post_id):
    post = Post.query.get_or_404(post_id)
    if post.user_id == current_user.user_id:
        flash('You cannot report your own post.', 'warning')
        return redirect(url_for('post_detail', post_id=post_id))
    if PostReport.query.filter_by(
        post_id=post_id,
        reporter_id=current_user.user_id,
        status='pending',
    ).first():
        flash('You already submitted a report for this post; please wait for moderation.', 'info')
        return redirect(url_for('post_detail', post_id=post_id))
    reason = (request.form.get('reason') or '').strip()[:500]
    db.session.add(
        PostReport(
            post_id=post_id,
            reporter_id=current_user.user_id,
            reason=reason or None,
        )
    )
    db.session.commit()
    flash('Report submitted. A moderator will review it soon.', 'success')
    return redirect(url_for('post_detail', post_id=post_id))

@app.route('/like/<int:post_id>', methods=['POST'])
@login_required
def toggle_like(post_id):
    post = Post.query.get_or_404(post_id)
    if current_user in post.likers:
        post.likers.remove(current_user)
    else:
        post.likers.append(current_user)
        # Track interaction + notify author
        try:
            db.session.add(UserInteraction(user_id=current_user.user_id, post_id=post.post_id, action='like'))
            if post.user_id and post.user_id != current_user.user_id:
                db.session.add(
                    Notification(
                        user_id=post.user_id,
                        actor_user_id=current_user.user_id,
                        type='like',
                        post_id=post.post_id,
                        content=f"{current_user.username} liked your post.",
                    )
                )
        except Exception:
            db.session.rollback()
    db.session.commit()
    return redirect(request.referrer or url_for('post_detail', post_id=post.post_id))

#评论
@app.route('/post/<int:post_id>/comment', methods=['POST'])
@login_required
def add_comment(post_id):
    content = request.form.get('content')
    if content:
        # 创建新对象，字段名必须匹配你数据库里的列名
        new_comment = Comment(
            content=content, 
            post_id=post_id, 
            user_id=current_user.user_id
        )
        db.session.add(new_comment)
        db.session.commit()
        # Notify post author
        try:
            post = Post.query.get(post_id)
            if post and post.user_id and post.user_id != current_user.user_id:
                db.session.add(
                    Notification(
                        user_id=post.user_id,
                        actor_user_id=current_user.user_id,
                        type='comment',
                        post_id=post_id,
                        comment_id=new_comment.comment_id,
                        content=f"{current_user.username} commented on your post.",
                    )
                )
                db.session.commit()
        except Exception:
            db.session.rollback()
    return redirect(url_for('post_detail', post_id=post_id))


@app.route('/discussion')
def discussion():
    # 这里的 'discuss' 必须和你 SQL 里插入的完全一致
    posts = Post.query.filter_by(area_type='discuss').order_by(Post.created_at.desc()).all()
    # 假设你的讨论区模板叫 discussion.html
    return render_template('discussion.html', posts=posts, title="Discussion")


@app.route('/chat/<int:user_id>', methods=['GET', 'POST'])
@login_required
def chat(user_id):
    other = User.query.get_or_404(user_id)
    if other.user_id == current_user.user_id:
        return redirect(url_for('notifications'))

    can_send = current_user.is_following(other)

    if request.method == 'POST':
        text = (request.form.get('content') or '').strip()
        if text:
            # 权限规则：
            # - 只有“当前用户已关注对方”时，才能给对方发消息
            if not can_send:
                flash('You need to follow this user before sending messages.', 'error')
                return redirect(url_for('chat', user_id=other.user_id))

            try:
                msg = Message(sender_id=current_user.user_id, recipient_id=other.user_id, content=text)
                db.session.add(msg)
                db.session.commit()
            except Exception as e:
                db.session.rollback()
                flash(f"Failed to send message: {str(e)}", "error")
                return redirect(url_for('chat', user_id=other.user_id))

            # Create notification for recipient
            try:
                db.session.add(
                    Notification(
                        user_id=other.user_id,
                        actor_user_id=current_user.user_id,
                        type='message',
                        message_id=msg.message_id,
                        content=f"New message from {current_user.username}.",
                    )
                )
                db.session.commit()
            except Exception:
                db.session.rollback()

        return redirect(url_for('chat', user_id=other.user_id))

    # Mark incoming messages as read
    Message.query.filter_by(sender_id=other.user_id, recipient_id=current_user.user_id, is_read=False).update(
        {"is_read": True}
    )
    Notification.query.filter_by(
        user_id=current_user.user_id, type='message', actor_user_id=other.user_id, is_read=False
    ).update({"is_read": True})
    db.session.commit()

    messages = (
        Message.query.filter(
            ((Message.sender_id == current_user.user_id) & (Message.recipient_id == other.user_id))
            | ((Message.sender_id == other.user_id) & (Message.recipient_id == current_user.user_id))
        )
        .order_by(Message.created_at.asc())
        .limit(200)
        .all()
    )
    return render_template('chat.html', other_user=other, messages=messages, can_send=can_send)


@app.route('/api/recommend')
def api_recommend():
    """
    Hybrid recommendation endpoint.

    Query params:
      - user_id (optional, int)
      - post_id (optional, int)

    Response:
    {
      "recommendations": [
        {"id": ..., "content": "...", "tags": [...]}
      ]
    }
    """
    user_id_raw = request.args.get("user_id")
    post_id_raw = request.args.get("post_id")

    try:
        user_id = int(user_id_raw) if user_id_raw is not None else None
    except ValueError:
        user_id = None

    try:
        post_id = int(post_id_raw) if post_id_raw is not None else None
    except ValueError:
        post_id = None

    posts = get_hybrid_recommendations(user_id=user_id, post_id=post_id, limit=10)

    def serialize_post(p: Post):
        return {
            "id": p.post_id,
            "content": p.content or "",
            "tags": [t.name for t in getattr(p, "tags", [])],
        }

    return jsonify({"recommendations": [serialize_post(p) for p in posts]})
