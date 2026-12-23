import logging

import pytest

from .. import context_factory


class FakeContext:
    def __init__(self, services=None, config=None):
        self.services = dict(services or {})
        self.config = dict(config or {})
        self.logger = logging.getLogger("file-manager-tests")

    def get_service(self, name):
        return self.services.get(name)

    def register_service(self, name, service):
        self.services[name] = service

    def get_module_config(self, key, module_name, default=None):
        return self.config.get(key, default)


@pytest.fixture(autouse=True)
def without_authentication(monkeypatch):
    """Tests run as if no authentication module is installed, unless they set their own context."""
    monkeypatch.setattr(context_factory, "_module_context", FakeContext())
