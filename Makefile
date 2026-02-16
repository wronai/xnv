.PHONY: help build publish clean test install dev

help:
	@echo "Available targets:"
	@echo "  build    - Build the package (wheel and sdist)"
	@echo "  publish  - Build and publish to PyPI"
	@echo "  clean    - Remove build artifacts"
	@echo "  test     - Run tests"
	@echo "  install  - Install the package"
	@echo "  dev      - Install in editable mode with dev dependencies"

build:
	python -m pip install --upgrade build twine
	python -m build

publish: build
	python -m twine upload dist/*
	@echo "Published to PyPI. Don't forget to git tag the release:"
	@echo "  git tag v$$(python -c 'from xnv import __version__; print(__version__)')"
	@echo "  git push origin --tags"

clean:
	rm -rf build/ dist/ *.egg-info/
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete

test:
	python -m pytest tests/ -v

install:
	pip install .

dev:
	pip install -e ".[dev]"
