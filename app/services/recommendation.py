from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Tuple

from sqlalchemy import func, select

from app import db
from app.models import Post, UserInteraction, post_likes, post_tags


@dataclass(frozen=True)
class ScoredPost:
    post: Post
    score: float


def _take_dedup(
    out: List[Post],
    seen_ids: set[int],
    candidates: List[Post],
    k: int,
) -> int:
    if k <= 0:
        return 0
    taken = 0
    for p in candidates:
        pid = int(getattr(p, "post_id", 0) or 0)
        if not pid or pid in seen_ids:
            continue
        seen_ids.add(pid)
        out.append(p)
        taken += 1
        if taken >= k:
            break
    return taken


def _quota_split(limit: int, weights: List[float]) -> List[int]:
    if limit <= 0:
        return [0 for _ in weights]
    raw = [w * limit for w in weights]
    base = [int(x) for x in raw]
    remainder = limit - sum(base)
    # Distribute remainder to largest fractional parts.
    fracs = sorted(
        [(i, raw[i] - base[i]) for i in range(len(weights))],
        key=lambda t: t[1],
        reverse=True,
    )
    for i in range(remainder):
        base[fracs[i % len(fracs)][0]] += 1
    return base


def _hours_since(dt: datetime | None) -> float:
    if not dt:
        return 1e9
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        # Treat naive DB timestamps as UTC.
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 3600.0)


def get_hot_posts(limit: int = 10, candidate_limit: int = 200) -> List[Post]:
    """
    Hot ranking.

    score = (likes * 0.6 + views * 0.3) * time_decay

    time_decay:
      Newer posts get higher weight. We use:
        time_decay = 1 / (1 + hours_since_post / 24)
      so a post 24h old has ~0.5 weight, 72h old ~0.25.
    """
    if limit <= 0:
        return []

    # likes_count subquery per post_id
    likes_count_sq = (
        select(func.count())
        .select_from(post_likes)
        .where(post_likes.c.post_id == Post.post_id)
        .correlate(Post)
        .scalar_subquery()
    )

    # Pull a bounded set of candidates to score in Python.
    rows: List[Tuple[Post, int]] = (
        db.session.query(Post, likes_count_sq.label("likes_count"))
        .filter(Post.visibility == "public")
        .order_by(Post.created_at.desc())
        .limit(candidate_limit)
        .all()
    )

    scored: List[ScoredPost] = []
    for post, likes_count in rows:
        likes = float(likes_count or 0)
        views = float(getattr(post, "views", 0) or 0)
        base = likes * 0.6 + views * 0.3
        hours = _hours_since(post.created_at)
        time_decay = 1.0 / (1.0 + hours / 24.0)
        score = base * time_decay
        scored.append(ScoredPost(post=post, score=score))

    scored.sort(key=lambda x: x.score, reverse=True)
    return [sp.post for sp in scored[:limit]]


def get_similar_posts(post_id: int, limit: int = 5) -> List[Post]:
    """
    Content-based (tag overlap) recommendation.

    Steps:
      1) Get current post's tag ids
      2) Find other posts sharing those tags
      3) Rank by overlap count (desc), then recency (desc)
    """
    if not post_id or limit <= 0:
        return []

    tag_rows = db.session.execute(
        select(post_tags.c.tag_id).where(post_tags.c.post_id == post_id)
    ).all()
    tag_ids = [row[0] for row in tag_rows]
    if not tag_ids:
        return []

    overlap_count = func.count(func.distinct(post_tags.c.tag_id)).label("overlap")

    rows = (
        db.session.query(Post, overlap_count)
        .join(post_tags, post_tags.c.post_id == Post.post_id)
        .filter(
            Post.post_id != post_id,
            Post.visibility == "public",
            post_tags.c.tag_id.in_(tag_ids),
        )
        .group_by(Post.post_id)
        .order_by(overlap_count.desc(), Post.created_at.desc())
        .limit(limit)
        .all()
    )

    return [post for post, _ in rows]


def get_cf_recommendations(user_id: int, limit: int = 10) -> List[Post]:
    """
    Collaborative filtering (simplified, like-based), with interaction filtering.

    Steps:
      1) Find posts the user liked
      2) Find other users who also liked those posts
      3) Collect posts liked by those users
      4) Exclude posts the current user already viewed/liked
    """
    if not user_id or limit <= 0:
        return []

    # Posts the user liked
    my_like_rows = db.session.execute(
        select(post_likes.c.post_id).where(post_likes.c.user_id == user_id)
    ).all()
    my_liked_post_ids = {row[0] for row in my_like_rows}
    if not my_liked_post_ids:
        return []

    # Users who also liked those posts (excluding current user)
    similar_user_rows = db.session.execute(
        select(func.distinct(post_likes.c.user_id)).where(
            post_likes.c.post_id.in_(my_liked_post_ids),
            post_likes.c.user_id != user_id,
        )
    ).all()
    similar_user_ids = {row[0] for row in similar_user_rows}
    if not similar_user_ids:
        return []

    # Posts liked by similar users
    candidate_rows = db.session.execute(
        select(post_likes.c.post_id, func.count().label("cnt"))
        .where(post_likes.c.user_id.in_(similar_user_ids))
        .group_by(post_likes.c.post_id)
        .order_by(func.count().desc())
        .limit(limit * 5)
    ).all()

    if not candidate_rows:
        return []

    # Exclude posts user already interacted with (view or like)
    interacted_rows = db.session.execute(
        select(UserInteraction.post_id).where(UserInteraction.user_id == user_id)
    ).all()
    interacted_post_ids = {row[0] for row in interacted_rows} | my_liked_post_ids

    ranked_post_ids: List[int] = [
        int(post_id) for post_id, _ in candidate_rows if post_id not in interacted_post_ids
    ][:limit]
    if not ranked_post_ids:
        return []

    posts = Post.query.filter(Post.post_id.in_(ranked_post_ids), Post.visibility == "public").all()
    post_map = {p.post_id: p for p in posts}
    return [post_map[pid] for pid in ranked_post_ids if pid in post_map]


def get_hybrid_recommendations(
    user_id: int | None = None,
    post_id: int | None = None,
    limit: int = 10,
) -> List[Post]:
    """
    Hybrid recommendation:
      - If user_id exists:
          CF 50%, content 30%, hot 20%
      - If new user (no user_id):
          hot 70%, content 30%

    Merge rules:
      - De-duplicate by post_id
      - Keep priority by strategy order (CF -> content -> hot), then backfill
    """
    if limit <= 0:
        return []

    out: List[Post] = []
    seen: set[int] = set()

    if user_id:
        cf_list = get_cf_recommendations(user_id, limit=limit)
        content_list = get_similar_posts(int(post_id or 0), limit=max(5, int(limit * 0.5))) if post_id else []
        hot_list = get_hot_posts(limit=limit)

        cf_k, content_k, hot_k = _quota_split(limit, [0.5, 0.3, 0.2])
        _take_dedup(out, seen, cf_list, cf_k)
        _take_dedup(out, seen, content_list, content_k)
        _take_dedup(out, seen, hot_list, hot_k)

        # Backfill if any list was short due to dedup/empty.
        if len(out) < limit:
            _take_dedup(out, seen, cf_list, limit - len(out))
        if len(out) < limit:
            _take_dedup(out, seen, content_list, limit - len(out))
        if len(out) < limit:
            _take_dedup(out, seen, hot_list, limit - len(out))
        return out[:limit]

    # New user flow (no user_id)
    content_list = get_similar_posts(int(post_id or 0), limit=max(5, int(limit * 0.5))) if post_id else []
    hot_list = get_hot_posts(limit=limit)

    hot_k, content_k = _quota_split(limit, [0.7, 0.3])
    _take_dedup(out, seen, hot_list, hot_k)
    _take_dedup(out, seen, content_list, content_k)

    if len(out) < limit:
        _take_dedup(out, seen, hot_list, limit - len(out))
    if len(out) < limit:
        _take_dedup(out, seen, content_list, limit - len(out))
    return out[:limit]

