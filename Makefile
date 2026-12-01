.DEFAULT_GOAL := help
BACKEND := backend
export COMPOSE_PROJECT_NAME ?= myinvoices-dev
export MYINVOICES_PORT ?= 8001
COMPOSE := docker compose -f deploy/docker-compose.yml
export MYINVOICES_UID ?= $(shell id -u)
export MYINVOICES_GID ?= $(shell id -g)

PYTHON3 ?= python3

.PHONY: privacy-check help install lint format typecheck test test-quick coverage-domain check run \
        docker-build docker-up docker-down monitoring-up deploy hooks

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

install: ## Install backend dependencies
	cd $(BACKEND) && uv sync

lint: ## Ruff lint + format check
	cd $(BACKEND) && uv run ruff check . && uv run ruff format --check .

format: ## Auto-fix lint issues and format
	cd $(BACKEND) && uv run ruff check . --fix && uv run ruff format .

e2e: ## Browser tests (needs: uv run playwright install chromium)
	cd backend && uv run pytest -m e2e --no-cov

typecheck: ## mypy --strict
	cd $(BACKEND) && uv run mypy

test: ## Full test suite with coverage gate
	cd $(BACKEND) && uv run pytest

test-quick: ## Skip slow tests, no coverage
	cd $(BACKEND) && uv run pytest -m "not slow" --no-cov -q

coverage-domain: ## Domain and KSeF adapter must stay >= 95% covered
	cd $(BACKEND) && uv run coverage report --include="*/myinvoices/domain/*,*/myinvoices/integrations/ksef/*" --fail-under=95

privacy-check: ## Block real invoice and personal data from being committed
	$(PYTHON3) scripts/privacy_check.py

check: privacy-check lint typecheck test coverage-domain ## Everything CI runs; run before every commit

run: ## Run the API locally with reload (http://localhost:8000)
	cd $(BACKEND) && MYINVOICES_LOG_JSON=false uv run uvicorn --factory myinvoices.main:create_app --reload

docker-build: ## Build the application image
	$(COMPOSE) build

docker-up: ## Start the app in Docker (http://localhost:8000)
	$(COMPOSE) up -d --build --wait

docker-down: ## Stop the stack
	$(COMPOSE) --profile monitoring down

monitoring-up: ## Start the app plus Prometheus (9090) and Grafana (3000)
	$(COMPOSE) --profile monitoring up -d --build --wait

deploy: ## Health-gated deploy with rollback (needs INVOICES_HOME; same script CI uses)
	python3 scripts/deploy.py

hooks: ## Install git pre-commit hooks
	cd $(BACKEND) && uv run pre-commit install --config ../.pre-commit-config.yaml
