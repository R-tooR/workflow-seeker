import pytest

from session_parser.path_resolver import PathResolver, KiroV2PathResolver


class TestPathResolver:
    def test_resolve_session_path(self):
        resolver = PathResolver("dumb_session")
        with pytest.raises(NotImplementedError):
            resolver.resolve_session_path()

class KiroTestPathResolver:
    def test_resolve_session_path(self):
        resolver = KiroV2PathResolver("dumb_session")
        with pytest.raises(NotImplementedError):
            resolver.resolve_session_path()



