from pathlib import Path

from dotenv import load_dotenv
from flask import Flask
from config import Config
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager

# 初始化插件
db = SQLAlchemy()
login = LoginManager()


def create_app(config_class=Config):
    # Load `.env` from project root (parent of `app/`) so HF_API_TOKEN etc. work with `flask run`.
    env_path = Path(__file__).resolve().parent.parent / ".env"
    load_dotenv(dotenv_path=env_path)

    app = Flask(__name__)
    app.config.from_object(config_class)

    # 绑定插件
    db.init_app(app)
    login.init_app(app)
    # Ensure protected pages redirect to user login page instead of failing.
    login.login_view = 'login'

    # 注册路由
    with app.app_context():
        from app import routes, models
        # Lightweight schema check for new recommendation fields.
        # We only add missing pieces; existing schemas remain untouched.
        try:
            from sqlalchemy import text

            # 1) Ensure posts.views exists
            col = db.session.execute(text("SHOW COLUMNS FROM posts LIKE 'views'")).first()
            if not col:
                db.session.execute(text("ALTER TABLE posts ADD COLUMN views INT NOT NULL DEFAULT 0"))
                db.session.commit()

            # 1b) Extend posts.area_type ENUM with 'video' (MySQL)
            try:
                area_row = db.session.execute(
                    text("SHOW COLUMNS FROM posts WHERE Field = 'area_type'")
                ).fetchone()
                if area_row:
                    type_str = area_row[1] if area_row else ""
                    if type_str and "video" not in type_str.lower():
                        db.session.execute(
                            text(
                                "ALTER TABLE posts MODIFY COLUMN area_type "
                                "ENUM('image','text','discuss','video') NOT NULL DEFAULT 'text'"
                            )
                        )
                        db.session.commit()
            except Exception as area_e:
                db.session.rollback()
                print(f"[schema-check] posts.area_type video enum: {area_e}")

            # 2) Ensure user_interactions table exists
            tbl = db.session.execute(text("SHOW TABLES LIKE 'user_interactions'")).first()
            if not tbl:
                db.session.execute(
                    text(
                        """
                        CREATE TABLE user_interactions (
                            interaction_id INT AUTO_INCREMENT PRIMARY KEY,
                            user_id INT NOT NULL,
                            post_id INT NOT NULL,
                            action ENUM('like','view') NOT NULL,
                            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                            INDEX idx_ui_user (user_id),
                            INDEX idx_ui_post (post_id),
                            INDEX idx_ui_action (action),
                            INDEX idx_ui_created (created_at),
                            CONSTRAINT fk_ui_user FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
                            CONSTRAINT fk_ui_post FOREIGN KEY (post_id) REFERENCES posts(post_id) ON DELETE CASCADE
                        )
                        """
                    )
                )
                db.session.commit()

            # 3) Ensure messages table exists
            tbl = db.session.execute(text("SHOW TABLES LIKE 'messages'")).first()
            if not tbl:
                db.session.execute(
                    text(
                        """
                        CREATE TABLE messages (
                            message_id INT AUTO_INCREMENT PRIMARY KEY,
                            sender_id INT NOT NULL,
                            receiver_id INT NOT NULL,
                            message TEXT NOT NULL,
                            is_read BOOLEAN NOT NULL DEFAULT 0,
                            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                            INDEX idx_msg_sender (sender_id),
                            INDEX idx_msg_receiver (receiver_id),
                            INDEX idx_msg_read (is_read),
                            INDEX idx_msg_created (created_at),
                            CONSTRAINT fk_msg_sender FOREIGN KEY (sender_id) REFERENCES users(user_id) ON DELETE CASCADE,
                            CONSTRAINT fk_msg_receiver FOREIGN KEY (receiver_id) REFERENCES users(user_id) ON DELETE CASCADE
                        )
                        """
                    )
                )
                db.session.commit()
            else:
                # Table exists; ensure required columns exist (upgrade old schema).
                existing_cols = {
                    row[0]
                    for row in db.session.execute(text("SHOW COLUMNS FROM messages")).all()
                }
                if "sender_id" not in existing_cols:
                    db.session.execute(text("ALTER TABLE messages ADD COLUMN sender_id INT NOT NULL DEFAULT 0"))
                # Compatibility:
                # - current model maps recipient_id -> DB column receiver_id
                # - some old schemas may still use recipient_id
                if "receiver_id" not in existing_cols:
                    db.session.execute(text("ALTER TABLE messages ADD COLUMN receiver_id INT NOT NULL DEFAULT 0"))
                    # If legacy recipient_id exists, migrate data into receiver_id.
                    if "recipient_id" in existing_cols:
                        db.session.execute(text("UPDATE messages SET receiver_id = recipient_id WHERE receiver_id = 0"))
                if "message" not in existing_cols:
                    db.session.execute(text("ALTER TABLE messages ADD COLUMN message TEXT NULL"))
                    # If old content column exists, migrate data into message.
                    if "content" in existing_cols:
                        db.session.execute(text("UPDATE messages SET message = content WHERE message IS NULL"))
                if "is_read" not in existing_cols:
                    db.session.execute(text("ALTER TABLE messages ADD COLUMN is_read BOOLEAN NOT NULL DEFAULT 0"))
                if "created_at" not in existing_cols:
                    db.session.execute(text("ALTER TABLE messages ADD COLUMN created_at DATETIME DEFAULT CURRENT_TIMESTAMP"))
                db.session.commit()

            # 4) Ensure notifications table exists
            tbl = db.session.execute(text("SHOW TABLES LIKE 'notifications'")).first()
            if not tbl:
                db.session.execute(
                    text(
                        """
                        CREATE TABLE notifications (
                            notification_id INT AUTO_INCREMENT PRIMARY KEY,
                            user_id INT NOT NULL,
                            actor_user_id INT NULL,
                            type ENUM('like','comment','message','follow') NOT NULL,
                            post_id INT NULL,
                            comment_id INT NULL,
                            message_id INT NULL,
                            content VARCHAR(255) NULL,
                            is_read BOOLEAN NOT NULL DEFAULT 0,
                            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                            INDEX idx_notif_user (user_id),
                            INDEX idx_notif_actor (actor_user_id),
                            INDEX idx_notif_type (type),
                            INDEX idx_notif_read (is_read),
                            INDEX idx_notif_created (created_at),
                            CONSTRAINT fk_notif_user FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
                            CONSTRAINT fk_notif_actor FOREIGN KEY (actor_user_id) REFERENCES users(user_id) ON DELETE SET NULL,
                            CONSTRAINT fk_notif_post FOREIGN KEY (post_id) REFERENCES posts(post_id) ON DELETE CASCADE,
                            CONSTRAINT fk_notif_comment FOREIGN KEY (comment_id) REFERENCES comments(comment_id) ON DELETE CASCADE,
                            CONSTRAINT fk_notif_message FOREIGN KEY (message_id) REFERENCES messages(message_id) ON DELETE CASCADE
                        )
                        """
                    )
                )
                db.session.commit()
            else:
                existing_cols = {
                    row[0]
                    for row in db.session.execute(text("SHOW COLUMNS FROM notifications")).all()
                }
                for col_name, ddl in [
                    ("user_id", "ALTER TABLE notifications ADD COLUMN user_id INT NOT NULL"),
                    ("actor_user_id", "ALTER TABLE notifications ADD COLUMN actor_user_id INT NULL"),
                    ("type", "ALTER TABLE notifications ADD COLUMN type ENUM('like','comment','message','follow') NOT NULL"),
                    ("post_id", "ALTER TABLE notifications ADD COLUMN post_id INT NULL"),
                    ("comment_id", "ALTER TABLE notifications ADD COLUMN comment_id INT NULL"),
                    ("message_id", "ALTER TABLE notifications ADD COLUMN message_id INT NULL"),
                    ("content", "ALTER TABLE notifications ADD COLUMN content VARCHAR(255) NULL"),
                    ("is_read", "ALTER TABLE notifications ADD COLUMN is_read BOOLEAN NOT NULL DEFAULT 0"),
                    ("created_at", "ALTER TABLE notifications ADD COLUMN created_at DATETIME DEFAULT CURRENT_TIMESTAMP"),
                ]:
                    if col_name not in existing_cols:
                        db.session.execute(text(ddl))
                # Ensure enum allows follow on older schemas.
                db.session.execute(
                    text(
                        "ALTER TABLE notifications MODIFY COLUMN type "
                        "ENUM('like','comment','message','follow') NOT NULL"
                    )
                )
                db.session.commit()

            # 5) post_reports（用户举报，管理员审核）
            tbl = db.session.execute(text("SHOW TABLES LIKE 'post_reports'")).first()
            if not tbl:
                db.session.execute(
                    text(
                        """
                        CREATE TABLE post_reports (
                            report_id INT AUTO_INCREMENT PRIMARY KEY,
                            post_id INT NOT NULL,
                            reporter_id INT NOT NULL,
                            reason VARCHAR(500) NULL,
                            status ENUM('pending','dismissed') NOT NULL DEFAULT 'pending',
                            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                            reviewed_at DATETIME NULL,
                            reviewer_admin_id INT NULL,
                            INDEX idx_pr_post (post_id),
                            INDEX idx_pr_status (status),
                            INDEX idx_pr_reporter (reporter_id),
                            CONSTRAINT fk_pr_post FOREIGN KEY (post_id) REFERENCES posts(post_id) ON DELETE CASCADE,
                            CONSTRAINT fk_pr_reporter FOREIGN KEY (reporter_id) REFERENCES users(user_id) ON DELETE CASCADE,
                            CONSTRAINT fk_pr_admin FOREIGN KEY (reviewer_admin_id) REFERENCES admin(admin_id) ON DELETE SET NULL
                        )
                        """
                    )
                )
                db.session.commit()
        except Exception as e:
            # If DB permissions are limited, the app should still start.
            db.session.rollback()
            print(f"[schema-check] Warning: {e}")

    return app