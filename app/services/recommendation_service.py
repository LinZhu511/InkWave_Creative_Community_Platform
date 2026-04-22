from collections import Counter
from typing import List

from app import db
from app.models import Post, post_likes


def get_recommended_posts(user_id: int, limit: int = 8) -> List[Post]:
    """
    Simple collaborative filtering:
    - Find users who co-liked posts with current user.
    - Recommend posts liked by similar users but not liked by current user.
    """
    if not user_id:
        return []

    my_like_rows = db.session.execute(
        db.select(post_likes.c.post_id).where(post_likes.c.user_id == user_id)
    ).all()
    my_post_ids = {row[0] for row in my_like_rows}
    if not my_post_ids:
        return []

    similar_rows = db.session.execute(
        db.select(post_likes.c.user_id, post_likes.c.post_id).where(
            post_likes.c.post_id.in_(my_post_ids),
            post_likes.c.user_id != user_id,
        )
    ).all()
    similar_user_ids = {row[0] for row in similar_rows}
    if not similar_user_ids:
        return []

    candidate_rows = db.session.execute(
        db.select(post_likes.c.user_id, post_likes.c.post_id).where(
            post_likes.c.user_id.in_(similar_user_ids)
        )
    ).all()

    score_counter = Counter()
    for _, post_id in candidate_rows:
        if post_id not in my_post_ids:
            score_counter[post_id] += 1

    if not score_counter:
        return []

    ranked_post_ids = [post_id for post_id, _ in score_counter.most_common(limit)]
    posts = Post.query.filter(Post.post_id.in_(ranked_post_ids)).all()
    post_map = {post.post_id: post for post in posts}
    return [post_map[pid] for pid in ranked_post_ids if pid in post_map]
