"""Load test:  locust -f loadtest/locustfile.py --host http://localhost:8000

Start the stack with relaxed rate limits first, otherwise you are mostly measuring 429s:
    CREATE_RATE_LIMIT=100000 REDIRECT_RATE_LIMIT=1000000 docker compose up --build
"""
import random

from locust import HttpUser, between, task


class Visitor(HttpUser):
    wait_time = between(0.01, 0.1)
    codes: list[str] = []  # shared pool of links all simulated users click

    def on_start(self):
        if len(Visitor.codes) < 50:  # seed a small set of "hot" links once
            for _ in range(10):
                res = self.client.post("/api/shorten", json={"url": f"https://example.com/page/{random.random()}"})
                if res.status_code == 201:
                    Visitor.codes.append(res.json()["code"])

    @task(95)  # real traffic is ~95% reads
    def click(self):
        if Visitor.codes:
            self.client.get(
                f"/{random.choice(Visitor.codes)}",
                allow_redirects=False,  # measure OUR redirect, not the destination site
                headers={"Referer": "https://twitter.com/x", "User-Agent": "Mozilla/5.0 (iPhone) Mobile"},
                name="/[code]",
            )

    @task(5)
    def create(self):
        self.client.post("/api/shorten", json={"url": f"https://example.com/new/{random.random()}"}, name="POST /api/shorten")
