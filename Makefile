# Use the project venv when present, otherwise whatever `python` is on PATH (CI).
PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python)
COMPOSE ?= docker compose
TEST_DATABASE_URL ?= postgresql+asyncpg://agent:agent@localhost:5433/agent_test

.PHONY: help install up whatsapp down logs ps test test-db lint fmt migrate setup-business \
        ingest create-admin check-config loadtest wheelhouse

help: ## Show targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

install: ## Install the package + dev tools into the current Python
	$(PY) -m pip install -e ".[dev]"

up: ## Start api, worker, postgres, redis
	$(COMPOSE) up -d --build --wait
	@echo "API: http://localhost:8000  (health: /health, admin: /admin)"

down: ## Stop the stack
	$(COMPOSE) --profile whatsapp down

logs: ## Tail api, worker and WhatsApp logs
	$(COMPOSE) --profile whatsapp logs -f api worker waha

ps:
	$(COMPOSE) --profile whatsapp ps

test-db: ## Start only postgres for the test suite (skipped in CI)
ifndef CI
	$(COMPOSE) up -d --wait postgres
endif

test: test-db ## Run the test suite (needs postgres; fakes for LLM/WhatsApp/Redis)
	APP_ENV=test TEST_DATABASE_URL=$(TEST_DATABASE_URL) $(PY) -m pytest --cov --cov-report=term-missing:skip-covered

lint: ## ruff (lint + format check) and mypy
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .
	$(PY) -m mypy app scripts

fmt: ## Auto-format
	$(PY) -m ruff format .
	$(PY) -m ruff check --fix .

migrate: ## Apply Alembic migrations (inside the api container)
	$(COMPOSE) exec api alembic upgrade head

whatsapp: ## Link a WhatsApp number: start everything and show the QR code to scan
	@test -f .env || cp .env.example .env
	@for v in WAHA_API_KEY WAHA_HMAC_KEY; do \
	  grep -qE "^$$v=[^[:space:]#]" .env && continue; \
	  sed -i "/^$$v=/d" .env; printf '\n%s=%s\n' "$$v" "$$(openssl rand -hex 32)" >> .env; \
	  echo "created $$v in .env"; \
	done
	$(COMPOSE) --profile whatsapp up -d --build --wait
	$(COMPOSE) exec api python -m scripts.whatsapp_login

check-config: ## Check the WhatsApp connection and the Gemini key (never prints secrets)
	$(COMPOSE) exec api python -m scripts.check_config

setup-business: ## Load data/business.json + data/knowledge.md (run again after editing them)
	$(COMPOSE) exec api python -m scripts.setup_business

ingest: ## Ingest KB docs: make ingest SRC="data/my.pdf https://site/faq" [BUSINESS=1]
	$(COMPOSE) exec api python -m scripts.ingest $(if $(BUSINESS),--business-id $(BUSINESS),) $(SRC)

create-admin: ## Dashboard login: make create-admin EMAIL=you@x.com PASSWORD='long pass' [BUSINESS=1]
	$(COMPOSE) exec api python -m scripts.create_admin --email "$(EMAIL)" --password '$(PASSWORD)' $(if $(BUSINESS),--business-id $(BUSINESS),)

N ?= 500
C ?= 50
loadtest: ## Load test webhook + worker with the offline LLM: make loadtest N=1000 C=50
	$(COMPOSE) -f docker-compose.yml -f docker-compose.loadtest.yml up -d --wait worker
	$(PY) -m scripts.loadtest --messages $(N) --concurrency $(C) --json-out docs/loadtest-latest.json; \
	  status=$$?; $(COMPOSE) up -d --wait worker; exit $$status

wheelhouse: ## Pre-download wheels so `docker build` works on slow/flaky networks
	$(PY) -c "import tomllib;d=tomllib.load(open('pyproject.toml','rb'));print('\n'.join(d['project']['dependencies']+d['project']['optional-dependencies']['dev']+['setuptools>=69','wheel']))" > /tmp/wa-reqs.txt
	$(PY) -m pip download -d wheelhouse -r /tmp/wa-reqs.txt --retries 10 --timeout 120
