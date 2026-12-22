.DEFAULT_GOAL := help
.PHONY: help install run lint format test check build clean

# ---- Справка ----
help: ## Показать список целей
	@grep -hE '^[a-zA-Z0-9_-]+:.*## ' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ---- Установка ----
install: ## Установить зависимости
	uv sync

# ---- Запуск ----
run: ## Запустить приложение
	uv run carnival-agent

# ---- Проверка ----
lint: ## Проверить код ruff
	uv run ruff check src tests

format: ## Отформатировать код
	uv run ruff check --fix src tests
	uv run ruff format src tests

test: ## Запустить тесты
	uv run pytest -q

check: lint test ## Линтер и тесты

# ---- Сборка ----
build: ## Собрать exe через PyInstaller (на Windows даёт CarnivalAgent.exe)
	uv run pyinstaller --noconfirm --onefile --windowed --name CarnivalAgent --copy-metadata carnival-agent packaging/launcher.py

# ---- Обслуживание ----
clean: ## Удалить артефакты сборки
	rm -rf build dist *.spec .pytest_cache .ruff_cache
