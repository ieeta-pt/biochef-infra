# The whole platform on this machine. `make help` lists the targets.
.DEFAULT_GOAL := help
.PHONY: help up local down reset ps logs shell smoke test demo tre tre-off sitelist env doctor tools
MAKEFLAGS += --no-print-directory

UNITS = central silo-a silo-b
SILO ?= silo-a
S ?= central

help: ## This list
	@awk -F ':.*## ' '/^[a-z-]+:.*## / {printf "make %-8s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

up: env doctor ## Build and start everything, or bring it up to date
	@scripts/up.sh

local: up

down: ## Stop everything; keys, databases and registries stay
	@# `rm` takes the unnamed volumes some images make, which `down` would leave behind.
	@for unit in silo-b silo-a central; do \
	  scripts/compose.sh $$unit rm --stop --force --volumes; \
	  scripts/compose.sh $$unit down --remove-orphans; done

reset: ## Stop everything and delete its data, after asking
	@printf 'This deletes the keys, databases and registries of `make up`. Type y to go on: '; \
	read answer; [ "$$answer" = y ] || { echo "Nothing was deleted."; exit 1; }
	@for unit in silo-b silo-a central; do scripts/compose.sh $$unit down --volumes --remove-orphans; done

ps: ## What is running
	@for unit in $(UNITS); do scripts/compose.sh $$unit ps --format 'table {{.Name}}\t{{.Status}}'; done

logs: ## Follow the logs: make logs S=central|silo-a|silo-b
	@scripts/compose.sh $(S) logs --follow --tail 100

shell: ## A shell in a silo's agent: make shell SILO=silo-a|silo-b
	@scripts/compose.sh $(SILO) exec agent bash

smoke: ## Check that everything works and that the silos are closed
	@scripts/smoke.sh

test: ## The whole flow, from login to result, on both silos and on a connected TRE
	@scripts/test.sh $(T)

demo: ## The same flow on both silos, with you approving on their pages
	@scripts/demo.sh

tre: ## Connect a TRE that runs on this machine: make tre TRE_DIR=../its-folder
	@scripts/tre.sh "$(TRE_DIR)"

tre-off: ## Disconnect it
	@scripts/tre.sh off

sitelist: ## Sign the site list again, from the silos' files, and publish it
	@scripts/sitelist.sh

env: ## Make env/*.env from the examples
	@scripts/env.sh

doctor: ## Say what this machine is missing
	@scripts/doctor.sh

tools: ## Download the signed tools again, and load them into silo B's registry
	@scripts/tools.sh --refresh
	@scripts/compose.sh silo-b up --wait registry-load
