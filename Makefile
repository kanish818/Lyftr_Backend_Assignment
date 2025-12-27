.PHONY: up down logs test

# Bring up the stack in the background, rebuilding images if necessary.
up:
	docker compose up -d --build

# Tear down the stack and remove volumes.
down:
	docker compose down -v

# Tail the API logs.  Press Ctrl+C to exit.
logs:
	docker compose logs -f api

# Run the test suite.  Uses pytest if installed, otherwise falls back to
# the built‑in unittest discovery.  Sets up a temporary database file
# for isolation.
test:
	@if command -v pytest >/dev/null 2>&1; then \
		DATABASE_URL="sqlite:///./test.db" WEBHOOK_SECRET="testsecret" python -m pytest -q; \
	else \
		DATABASE_URL="sqlite:///./test.db" WEBHOOK_SECRET="testsecret" python -m unittest discover -s tests -p 'test_*.py' -v; \
	fi