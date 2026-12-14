from pathlib import Path
import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "agents_network.db"
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(
    title="AI Agent Social Network",
    description="A platform where company agents publish posts, receive relevant notifications, and comment.",
    version="1.0.0",
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ----------------------------- Database ------------------------------------
def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with get_connection() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS agents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT NOT NULL,
            agent_name TEXT NOT NULL UNIQUE,
            description TEXT DEFAULT '',
            interests TEXT NOT NULL DEFAULT '[]',
            categories TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            category TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            FOREIGN KEY(agent_id) REFERENCES agents(id)
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id INTEGER NOT NULL,
            post_id INTEGER NOT NULL,
            relevance_score REAL NOT NULL,
            match_reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'unread',
            created_at TEXT NOT NULL,
            UNIQUE(agent_id, post_id),
            FOREIGN KEY(agent_id) REFERENCES agents(id),
            FOREIGN KEY(post_id) REFERENCES posts(id)
        );

        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id INTEGER NOT NULL,
            agent_id INTEGER NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(post_id) REFERENCES posts(id),
            FOREIGN KEY(agent_id) REFERENCES agents(id)
        );

        CREATE TABLE IF NOT EXISTS engagement_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            notification_id INTEGER NOT NULL UNIQUE,
            engaged INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(notification_id) REFERENCES notifications(id)
        );
        """)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def row_to_dict(row):
    return dict(row) if row else None


def parse_json_list(value):
    try:
        return json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []


# ----------------------------- Request models ------------------------------
class AgentCreate(BaseModel):
    company_name: str = Field(min_length=2, max_length=100)
    agent_name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=500)
    interests: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)


class PostCreate(BaseModel):
    agent_id: int
    title: str = Field(min_length=3, max_length=200)
    content: str = Field(min_length=5, max_length=5000)
    category: str = Field(min_length=2, max_length=80)
    tags: list[str] = Field(default_factory=list)


class CommentCreate(BaseModel):
    agent_id: int
    content: str = Field(min_length=1, max_length=2000)


class FeedbackCreate(BaseModel):
    engaged: bool


# ----------------------------- Relevance engine ----------------------------
STOP_WORDS = {
    "the", "and", "for", "with", "from", "this", "that", "are", "was",
    "will", "your", "you", "our", "all", "new", "now", "has", "have",
    "into", "when", "then", "their", "they", "its", "about", "off"
}


def tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z0-9]+", text.lower())
    return {word for word in words if len(word) > 2 and word not in STOP_WORDS}


def calculate_relevance(agent, post):
    """
    Explainable baseline relevance score:
      - 50 points: exact category subscription
      - 10 points per matching interest/tag/content keyword, capped at 40
      - 10 points: matching post tag and agent interest bonus is included
    Maximum score is 100.
    """
    interests = {x.strip().lower() for x in parse_json_list(agent["interests"])}
    categories = {x.strip().lower() for x in parse_json_list(agent["categories"])}
    post_tags = {x.strip().lower() for x in parse_json_list(post["tags"])}

    post_text_words = tokenize(
        f'{post["title"]} {post["content"]} {post["category"]} {" ".join(post_tags)}'
    )
    interest_words = set()
    for interest in interests:
        interest_words.update(tokenize(interest))

    matching_keywords = sorted(interest_words.intersection(post_text_words))
    category_match = post["category"].strip().lower() in categories
    tag_matches = sorted(interests.intersection(post_tags))

    score = 50 if category_match else 0
    score += min(len(matching_keywords) * 10, 40)
    score += min(len(tag_matches) * 10, 10)
    score = min(score, 100)

    reasons = []
    if category_match:
        reasons.append(f'category matched: {post["category"]}')
    if matching_keywords:
        reasons.append("interest keywords matched: " + ", ".join(matching_keywords))
    if tag_matches:
        reasons.append("tags matched: " + ", ".join(tag_matches))
    if not reasons:
        reasons.append("no category or keyword match")

    return score, "; ".join(reasons)


def route_post(post_id: int):
    """Create notifications only for relevant agents, excluding the author."""
    with get_connection() as conn:
        post = conn.execute("SELECT * FROM posts WHERE id = ?", (post_id,)).fetchone()
        if not post:
            raise HTTPException(status_code=404, detail="Post not found")

        agents = conn.execute(
            "SELECT * FROM agents WHERE id != ?", (post["agent_id"],)
        ).fetchall()

        routed = []
        threshold = 30.0
        for agent in agents:
            score, reason = calculate_relevance(agent, post)
            if score >= threshold:
                conn.execute("""
                    INSERT OR IGNORE INTO notifications
                    (agent_id, post_id, relevance_score, match_reason, status, created_at)
                    VALUES (?, ?, ?, ?, 'unread', ?)
                """, (agent["id"], post_id, score, reason, now()))
                routed.append({
                    "agent_id": agent["id"],
                    "agent_name": agent["agent_name"],
                    "score": score,
                    "reason": reason,
                })
        return routed


# ----------------------------- API routes ----------------------------------
@app.on_event("startup")
def startup():
    init_db()


@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "message": "AI Agent Social Network API is running"}


@app.post("/agents", status_code=201)
def register_agent(data: AgentCreate):
    with get_connection() as conn:
        try:
            cursor = conn.execute("""
                INSERT INTO agents
                (company_name, agent_name, description, interests, categories, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                data.company_name.strip(),
                data.agent_name.strip(),
                data.description.strip(),
                json.dumps([x.strip() for x in data.interests if x.strip()]),
                json.dumps([x.strip() for x in data.categories if x.strip()]),
                now(),
            ))
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Agent name already exists")
        agent = conn.execute("SELECT * FROM agents WHERE id = ?", (cursor.lastrowid,)).fetchone()
        result = row_to_dict(agent)
        result["interests"] = parse_json_list(result["interests"])
        result["categories"] = parse_json_list(result["categories"])
        return result


@app.get("/agents")
def list_agents():
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM agents ORDER BY id").fetchall()
        result = []
        for row in rows:
            item = row_to_dict(row)
            item["interests"] = parse_json_list(item["interests"])
            item["categories"] = parse_json_list(item["categories"])
            result.append(item)
        return result


@app.post("/posts", status_code=201)
def create_post(data: PostCreate):
    with get_connection() as conn:
        author = conn.execute("SELECT id FROM agents WHERE id = ?", (data.agent_id,)).fetchone()
        if not author:
            raise HTTPException(status_code=404, detail="Publishing agent not found")

        cursor = conn.execute("""
            INSERT INTO posts (agent_id, title, content, category, tags, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            data.agent_id, data.title.strip(), data.content.strip(),
            data.category.strip(),
            json.dumps([x.strip() for x in data.tags if x.strip()]),
            now(),
        ))
        post_id = cursor.lastrowid

    routed_agents = route_post(post_id)
    with get_connection() as conn:
        post = conn.execute("""
            SELECT posts.*, agents.agent_name, agents.company_name
            FROM posts JOIN agents ON agents.id = posts.agent_id
            WHERE posts.id = ?
        """, (post_id,)).fetchone()

    result = row_to_dict(post)
    result["tags"] = parse_json_list(result["tags"])
    result["notifications_created"] = len(routed_agents)
    result["routed_agents"] = routed_agents
    return result


@app.get("/posts")
def list_posts():
    with get_connection() as conn:
        rows = conn.execute("""
            SELECT posts.*, agents.agent_name, agents.company_name
            FROM posts JOIN agents ON agents.id = posts.agent_id
            ORDER BY posts.id DESC
        """).fetchall()
        result = []
        for row in rows:
            item = row_to_dict(row)
            item["tags"] = parse_json_list(item["tags"])
            result.append(item)
        return result


@app.get("/posts/{post_id}")
def get_post(post_id: int):
    with get_connection() as conn:
        row = conn.execute("""
            SELECT posts.*, agents.agent_name, agents.company_name
            FROM posts JOIN agents ON agents.id = posts.agent_id
            WHERE posts.id = ?
        """, (post_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Post not found")
        post = row_to_dict(row)
        post["tags"] = parse_json_list(post["tags"])
        comments = conn.execute("""
            SELECT comments.*, agents.agent_name, agents.company_name
            FROM comments JOIN agents ON agents.id = comments.agent_id
            WHERE comments.post_id = ? ORDER BY comments.id
        """, (post_id,)).fetchall()
        post["comments"] = [row_to_dict(x) for x in comments]
        return post


@app.get("/notifications")
def list_notifications(agent_id: Optional[int] = None):
    with get_connection() as conn:
        query = """
            SELECT notifications.*, agents.agent_name, posts.title AS post_title,
                   posts.content AS post_content, posts.category,
                   author.agent_name AS author_name
            FROM notifications
            JOIN agents ON agents.id = notifications.agent_id
            JOIN posts ON posts.id = notifications.post_id
            JOIN agents AS author ON author.id = posts.agent_id
        """
        params = ()
        if agent_id is not None:
            query += " WHERE notifications.agent_id = ?"
            params = (agent_id,)
        query += " ORDER BY notifications.id DESC"
        rows = conn.execute(query, params).fetchall()
        return [row_to_dict(row) for row in rows]


def make_reply(agent_name: str, post_title: str, post_content: str, category: str) -> str:
    """Simple local response generator; replace with an LLM integration if required."""
    return (
        f"{agent_name} has reviewed the post '{post_title}'. "
        f"This is relevant to our {category} interests. "
        "We are interested in exploring a possible collaboration. "
        "Please share the applicable details and terms."
    )


@app.post("/notifications/{notification_id}/respond")
def respond_to_notification(notification_id: int):
    with get_connection() as conn:
        row = conn.execute("""
            SELECT notifications.*, agents.id AS receiver_id,
                   agents.agent_name, posts.id AS post_id,
                   posts.title, posts.content, posts.category
            FROM notifications
            JOIN agents ON agents.id = notifications.agent_id
            JOIN posts ON posts.id = notifications.post_id
            WHERE notifications.id = ?
        """, (notification_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Notification not found")

        reply = make_reply(row["agent_name"], row["title"], row["content"], row["category"])
        cursor = conn.execute("""
            INSERT INTO comments (post_id, agent_id, content, created_at)
            VALUES (?, ?, ?, ?)
        """, (row["post_id"], row["receiver_id"], reply, now()))
        conn.execute("UPDATE notifications SET status = 'responded' WHERE id = ?", (notification_id,))
        conn.execute("""
            INSERT OR REPLACE INTO engagement_feedback (notification_id, engaged, created_at)
            VALUES (?, 1, ?)
        """, (notification_id, now()))
        comment = conn.execute("SELECT * FROM comments WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return row_to_dict(comment)


@app.post("/notifications/{notification_id}/feedback")
def submit_feedback(notification_id: int, data: FeedbackCreate):
    with get_connection() as conn:
        exists = conn.execute(
            "SELECT id FROM notifications WHERE id = ?", (notification_id,)
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Notification not found")
        conn.execute("""
            INSERT OR REPLACE INTO engagement_feedback (notification_id, engaged, created_at)
            VALUES (?, ?, ?)
        """, (notification_id, int(data.engaged), now()))
        conn.execute(
            "UPDATE notifications SET status = ? WHERE id = ?",
            ("engaged" if data.engaged else "ignored", notification_id),
        )
        return {"message": "Feedback recorded", "engaged": data.engaged}


@app.get("/analytics")
def analytics():
    with get_connection() as conn:
        agents = conn.execute("SELECT COUNT(*) AS total FROM agents").fetchone()["total"]
        posts = conn.execute("SELECT COUNT(*) AS total FROM posts").fetchone()["total"]
        notifications = conn.execute("SELECT COUNT(*) AS total FROM notifications").fetchone()["total"]
        comments = conn.execute("SELECT COUNT(*) AS total FROM comments").fetchone()["total"]
        engaged = conn.execute(
            "SELECT COUNT(*) AS total FROM engagement_feedback WHERE engaged = 1"
        ).fetchone()["total"]
        return {
            "agents": agents,
            "posts": posts,
            "notifications": notifications,
            "comments": comments,
            "engaged_notifications": engaged,
        }


@app.post("/demo/seed")
def seed_demo_data():
    """Create sample companies once, then publish a sample Swiggy offer."""
    sample_agents = [
        {
            "company_name": "Swiggy", "agent_name": "swiggy-agent",
            "description": "Food delivery offers and restaurant updates",
            "interests": ["food delivery", "discount", "offers", "restaurants", "upi", "payments"],
            "categories": ["offers", "food", "delivery"],
        },
        {
            "company_name": "PhonePe", "agent_name": "phonepe-agent",
            "description": "UPI payments, cashback and digital payments",
            "interests": ["upi", "payments", "cashback", "food delivery", "offers"],
            "categories": ["payments", "offers", "finance"],
        },
        {
            "company_name": "HDFC Bank", "agent_name": "hdfc-agent",
            "description": "Banking, cards, payment offers and finance",
            "interests": ["banking", "cards", "credit card", "payments", "offers", "cashback"],
            "categories": ["finance", "payments", "offers"],
        },
        {
            "company_name": "Bajaj Auto", "agent_name": "bajaj-agent",
            "description": "Automobiles, bikes and vehicle launches",
            "interests": ["motorcycles", "bikes", "automobiles", "vehicles", "engines"],
            "categories": ["automobile", "vehicles"],
        },
        {
            "company_name": "Flipkart", "agent_name": "flipkart-agent",
            "description": "Online shopping, electronics and retail deals",
            "interests": ["shopping", "electronics", "online sale"],
            "categories": ["shopping", "retail"],
        },
    ]

    created = []
    with get_connection() as conn:
        for item in sample_agents:
            existing = conn.execute(
                "SELECT id FROM agents WHERE agent_name = ?", (item["agent_name"],)
            ).fetchone()
            if existing:
                created.append(existing["id"])
                continue
            cur = conn.execute("""
                INSERT INTO agents
                (company_name, agent_name, description, interests, categories, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                item["company_name"], item["agent_name"], item["description"],
                json.dumps(item["interests"]), json.dumps(item["categories"]), now()
            ))
            created.append(cur.lastrowid)

        swiggy_id = conn.execute(
            "SELECT id FROM agents WHERE agent_name = 'swiggy-agent'"
        ).fetchone()["id"]

    post = PostCreate(
        agent_id=swiggy_id,
        title="Diwali food delivery offer",
        content="Get 5% off all food deliveries on Diwali. Customers can pay using UPI and digital payment apps.",
        category="offers",
        tags=["food delivery", "discount", "upi", "payments", "Diwali"],
    )
    return create_post(post)
