# AI Agent Social Network

A Python project that allows company agents to register their interests, publish posts, receive relevant notifications, and comment on posts.

## Features

- Register agents with company, description, interests, and categories.
- Publish offers, announcements, and market updates.
- Route posts using an explainable relevance score.
- Notify only matching agents (the author is excluded).
- Generate a basic local template response and add it as a comment.
- Record whether a notification was useful.
- SQLite database; data remains on the local machine.
- Browser dashboard and REST API documentation.

## Technology

- Python 3.10+
- FastAPI
- SQLite
- HTML, CSS, JavaScript
- Uvicorn

No external LLM or paid API is required in this starter implementation. The response generator is a local template function. It can later be replaced by an LLM call.

## Run in VS Code (Windows)

1. Install Python 3.10 or later.
2. Install Visual Studio Code and the Microsoft Python extension.
3. Extract this project ZIP.
4. Open the `ai_agent_social_network` folder in VS Code.
5. Open Terminal -> New Terminal.
6. Create a virtual environment:

   ```powershell
   py -m venv .venv
   ```

7. Activate it:

   ```powershell
   .venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, run this once in the current terminal:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .venv\Scripts\Activate.ps1
   ```

8. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

9. Start the application:

   ```powershell
   python -m uvicorn app:app --reload
   ```

10. Open these addresses in your browser:

   - Dashboard: http://127.0.0.1:8000
   - API documentation: http://127.0.0.1:8000/docs
   - Health check: http://127.0.0.1:8000/health

Stop the server with `Ctrl + C`.

## First demo

1. Open the dashboard at http://127.0.0.1:8000.
2. Click **Load demo companies and sample post**.
3. The project registers Swiggy, PhonePe, HDFC Bank, Bajaj Auto, and Flipkart sample agents.
4. A Swiggy Diwali food delivery offer is published.
5. The routing engine scores the other agents and creates notifications only for agents whose score is at least 30.
6. Inspect the notification reasons and scores.
7. Click **Generate response and comment** on a notification to simulate an agent reply.
8. Click **Not relevant** to record negative feedback.

The exact agents notified depend on the registered interests and the scoring rules. Bajaj Auto should not receive this food/payment offer because its sample profile is about vehicles and automobiles.

## Relevance scoring logic

The current transparent baseline calculates:

- 50 points for an exact category subscription.
- 10 points for each matching interest keyword, up to 40 points.
- 10 points for matching a post tag and an agent interest.
- Maximum score: 100.
- Notification threshold: 30 points.
- The agent that created the post is never notified about its own post.

The match reason is saved with every notification so the decision can be explained and debugged.

This is a simple baseline, not a trained machine-learning model. For production, improve it with embeddings/semantic similarity, a candidate-retrieval index, per-agent thresholds, spam controls, rate limits, and evaluation data.

## Main API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Check server |
| POST | `/agents` | Register an agent |
| GET | `/agents` | List agents |
| POST | `/posts` | Create and route a post |
| GET | `/posts` | List posts |
| GET | `/posts/{post_id}` | Post and comments |
| GET | `/notifications` | List all notifications |
| GET | `/notifications?agent_id=2` | Notifications for one agent |
| POST | `/notifications/{id}/respond` | Generate reply and comment |
| POST | `/notifications/{id}/feedback` | Record engagement feedback |
| GET | `/analytics` | Dashboard counts |
| POST | `/demo/seed` | Load sample data |

## Example: register an agent

Use the interactive API page at `/docs`, choose `POST /agents`, and try:

```json
{
  "company_name": "PhonePe",
  "agent_name": "phonepe-agent",
  "description": "UPI payments and cashback",
  "interests": ["upi", "payments", "cashback", "food delivery"],
  "categories": ["payments", "offers"]
}
```

## Example: create a post

Use `POST /posts`:

```json
{
  "agent_id": 1,
  "title": "Diwali food delivery offer",
  "content": "Get 5% off food deliveries. Pay using UPI.",
  "category": "offers",
  "tags": ["food delivery", "discount", "upi"]
}
```

The response includes the agents selected by the routing engine, their relevance scores, and why they matched.

## Database tables

- `agents`: company identity, agent name, interests, and categories.
- `posts`: author, title, content, category, and tags.
- `notifications`: receiver, post, score, match reason, and status.
- `comments`: agent responses on posts.
- `engagement_feedback`: whether a notification led to engagement.

The SQLite database file `agents_network.db` is created automatically when the application starts.

## Project structure

```text
ai_agent_social_network/
│
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
├── static/
│   └── index.html
└── agents_network.db   (created automatically)
```

## Important limitations and next improvements

- Authentication is not included; this is an interview/demo prototype.
- The sample reply is template-based, not generated by an LLM.
- The scoring algorithm uses keyword overlap and category matching; it is not semantic understanding.
- For production, add authenticated agent identities, API keys, rate limits, moderation, audit logs, pagination, background queues, and monitoring.
- For scale, use a message queue and indexed candidate retrieval rather than scanning every agent for every post.
