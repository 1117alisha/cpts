# CPTS — convenience shortcuts. Run `make help` to see what's available.
# These wrap docker compose so you don't have to remember the flags.

COMPOSE = docker compose

.PHONY: help up down logs build rebuild reset restart ps shell db-shell init

help:           ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

up:             ## Build (if needed) and start the stack in the foreground
	$(COMPOSE) up --build

down:           ## Stop the stack, keeping the database volume
	$(COMPOSE) down

logs:           ## Tail logs from all services
	$(COMPOSE) logs -f

build:          ## Build the web image
	$(COMPOSE) build

rebuild:        ## Rebuild the web image from scratch (no cache)
	$(COMPOSE) build --no-cache

reset:          ## Stop AND wipe the database, then start fresh
	$(COMPOSE) down -v
	$(COMPOSE) up --build

restart:        ## Restart the web service only
	$(COMPOSE) restart web

ps:             ## Show running containers
	$(COMPOSE) ps

shell:          ## Open a shell in the running web container
	$(COMPOSE) exec web bash

db-shell:       ## Open a MySQL prompt inside the db container
	$(COMPOSE) exec db sh -c 'mysql -uroot -p"$$MYSQL_ROOT_PASSWORD" cpts'

init:           ## Re-run the idempotent DB initialiser inside the web container
	$(COMPOSE) exec web python init_db.py

migrate:        ## Apply any pending database migrations inside the web container
	$(COMPOSE) exec web python migrate.py

test:           ## Run the test suite (stack must be running: make up first)
	$(COMPOSE) exec web sh -c "pip install -q -r requirements-dev.txt && python -m pytest"

locked:         ## List locked user accounts
	$(COMPOSE) exec web python manage.py list-locked

unlock:         ## Unlock an account:  make unlock EMAIL=someone@cpts.ae
	$(COMPOSE) exec web python manage.py unlock $(EMAIL)
