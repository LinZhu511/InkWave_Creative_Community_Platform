import os
import uuid
from flask import render_template, redirect, session, url_for, request, flash, current_app
from app import db
from app.models import User, Post, Tag, Comment
from flask import current_app as app
from flask_login import login_user, logout_user, current_user, login_required

# 1. 首页
@app.route('/')
@app.route('/index')
def index():
    return "<h1>创作者平台首页</h1><p>环境已就绪，数据库已连接。</p><a href='/register'>去注册新账号</a><a href='/login'>登录</a>"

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
        uname = request.form.get('username')
        upwd = request.form.get('password')
        user = User.query.filter_by(username=uname).first()
        
        if user and user.check_password(upwd):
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

# 4.仪表盘：必须登录，显示个人信息和专属操作
@app.route('/dashboard')
@login_required
def dashboard():
    # 只查当前用户发的帖子
    my_posts = Post.query.filter_by(user_id=current_user.user_id).all()
    return render_template('dashboard.html', posts=my_posts)


    return redirect(url_for('dashboard'))

@app.route('/user/<username>')
def user_profile(username):
    # 1. 查找用户，如果不存在直接报 404
    user = User.query.filter_by(username=username).first_or_404()
    
    # 2. 获取该用户发布的所有帖子，按时间倒序
    # 注意：这里假设你的 Post 模型里有一个 author 关系或 user_id 字段
    posts = Post.query.filter_by(user_id=user.user_id).order_by(Post.created_at.desc()).all()
    
    return render_template('user_profile.html', user=user, posts=posts)

@app.route('/discovery')
def discovery():
    # 1. 获取 URL 参数
    search_query = request.args.get('q', '')
    selected_type = request.args.get('type', '')
    
    # 2. 建立基础查询对象
    query = Post.query.filter_by(visibility='public')
    
    # 3. 叠加搜索过滤
    if search_query:
        query = query.filter(Post.title.contains(search_query))
    
    # 4. 叠加分类过滤（核心修改点）
    if selected_type:
        # 建立一个映射，把前端的 'discussion' 转换成数据库里的 'discuss'
        db_type = selected_type
        if selected_type == 'discussion':
            db_type = 'discuss'
            
        # 只有在合法的类型范围内才进行过滤
        if db_type in ['image', 'text', 'discuss']:
            query = query.filter_by(area_type=db_type)
    
    # 5. 最后统一排序并获取结果
    posts = query.order_by(Post.created_at.desc()).all()
    
    # 6. 返回模板
    return render_template('discovery.html', 
                            posts=posts, 
                            search_query=search_query, 
                            current_type=selected_type) # 这里依然传原来的 selected_type，保证前端按钮高亮

@app.route('/notifications')
@login_required
def notifications():
    # 模拟一些聊天数据
    mock_chats = [
        {'sender': '小明', 'last_message': '你的那张西藏照片拍得太棒了！', 'time': '10:30'},
        {'sender': '摄影师阿强', 'last_message': '下周有空一起去扫街吗？', 'time': '昨天'}
    ]
    
    return render_template('notifications.html', 
                           chats=mock_chats, 
                           like_count=5) # 假设有5个新点赞



# 设置图片保存路径
UPLOAD_FOLDER = 'app/static/uploads'
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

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

        # 2. 自动分类逻辑 (确定 area_type)
        # 逻辑：讨论区优先 -> 有图为 image -> 否则为 text
        if post_area == 'discuss':
            final_area_type = 'discuss'
        elif filename:
            final_area_type = 'image'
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
    # 检查当前用户是否点赞
    is_liked = False
    if current_user.is_authenticated:
        is_liked = current_user in post.likers
    return render_template('post_detail.html', post=post, is_liked=is_liked)

@app.route('/like/<int:post_id>', methods=['POST'])
@login_required
def toggle_like(post_id):
    post = Post.query.get_or_404(post_id)
    if current_user in post.likers:
        post.likers.remove(current_user)
    else:
        post.likers.append(current_user)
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
    # 评论完刷新页面，回到当前帖子
    return redirect(url_for('post_detail', post_id=post_id))
    
    return redirect(url_for('post_detail', post_id=post_id))
@app.route('/discussion')
def discussion():
    # 这里的 'discuss' 必须和你 SQL 里插入的完全一致
    posts = Post.query.filter_by(area_type='discuss').order_by(Post.created_at.desc()).all()
    # 假设你的讨论区模板叫 discussion.html
    return render_template('discussion.html', posts=posts, title="Discussion")
