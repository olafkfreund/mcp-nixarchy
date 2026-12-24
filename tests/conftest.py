"""Minimal test configuration for refactored MCP-NixOS."""

import pytest
from mcp_nixos.caches import nixdev_cache, noogle_cache, nvf_cache


@pytest.fixture(autouse=True)
def _forget_failed_loads():
    """A failed load in one test must not answer the next one from the shared caches."""
    for cache in (nvf_cache, nixdev_cache, noogle_cache):
        cache._failed_at = None
        cache._failure = None


def pytest_addoption(parser):
    """Add test filtering options."""
    parser.addoption("--unit", action="store_true", help="Run unit tests only")
    parser.addoption("--integration", action="store_true", help="Run integration tests only")


def pytest_configure(config):
    """Configure pytest markers."""
    config.addinivalue_line("markers", "integration: mark test as integration test")
    config.addinivalue_line("markers", "slow: mark test as slow")
    config.addinivalue_line("markers", "asyncio: mark test as async")

    # Handle test filtering
    if config.getoption("--unit"):
        config.option.markexpr = "not integration"
    elif config.getoption("--integration"):
        config.option.markexpr = "integration"
