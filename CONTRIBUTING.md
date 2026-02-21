# Contributing to Digital Twin Platform

We welcome contributions to the Digital Twin Platform project. This document provides guidelines for contributing.

## Code Standards

- All Python code must include type hints
- All functions and classes must have comprehensive docstrings
- Minimum test coverage: 80%
- Follow PEP 8 style guide (enforced via Black)
- Run `black`, `isort`, and `mypy` before submitting PR

## Development Setup

```bash
python -m venv venv
source venv/bin/activate
pip install -e ".[dev]"
```

## Testing

```bash
pytest tests/ --cov=src
```

## Commit Message Format

```
type: subject

body

footer
```

Types: feat, fix, docs, refactor, test, chore

## Pull Request Process

1. Create feature branch from main
2. Write tests for new functionality
3. Ensure all tests pass and coverage maintained
4. Update documentation
5. Submit PR with detailed description

## Code Review

All contributions require code review before merging. Reviewers check:
- Code quality and style
- Test coverage
- Documentation completeness
- Adherence to manufacturing domain best practices

## License

All contributions are licensed under MIT.
