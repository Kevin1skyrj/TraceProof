# Shortcuts. Each line also works when typed by hand, for example on Windows without make.
.PHONY: setup dev web test integration coverage lint format types web-check e2e evaluate benchmark up demo down

setup:        ## install everything
	uv sync
	npm --prefix apps/web ci
dev:          ## API and worker without Docker or Redis
	uv run python scripts/dev_stack.py
web:          ## dashboard, next to `make dev`
	npm --prefix apps/web run dev
test:
	uv run pytest tests/unit
integration:  ## uses TEST_DATABASE_URL or an embedded PostgreSQL
	uv run pytest tests/integration
coverage:
	uv run pytest --cov --cov-report=term-missing:skip-covered
lint:
	uv run ruff check .
	uv run ruff format --check .
format:
	uv run ruff check --fix .
	uv run ruff format .
types:
	uv run mypy packages/*/src apps/api/src apps/worker/src examples/src scripts/dev_stack.py --exclude migrations/versions
web-check:
	cd apps/web && npm run lint && npm run format:check && npm run typecheck && npm test
e2e:
	cd apps/web && npm run build && npm run test:e2e
evaluate:     ## the 100-case benchmark, offline
	uv run traceproof evaluate --gate --config datasets/benchmarks/traceproof.yaml --target traceproof_examples.benchmark:target --out reports/benchmark.json
benchmark:    ## speed; needs BENCH_DATABASE_URL
	uv run python scripts/benchmark.py --out benchmark.json
up:
	uv run python scripts/make_env.py || true
	docker compose up --build --detach --wait
demo:         ## demo data; prints the sign-in details
	docker compose --profile demo run --rm demo
down:
	docker compose down
