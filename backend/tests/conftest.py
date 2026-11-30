import pytest
from evaluation import gt
from evaluation.fixture_server import FixtureServer

from rivalwatch.config import Settings
from rivalwatch.llm_client import FakeLLM


@pytest.fixture(scope="session")
def server():
    with FixtureServer(slow_seconds=4.0) as s:
        yield s


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path, gemini_api_key="", timeout=2.0, request_delay=0.0,
                    tuned_params_path=None)


@pytest.fixture
def oracle_llm():
    return FakeLLM(gt.oracle_responder(gt.load()))
