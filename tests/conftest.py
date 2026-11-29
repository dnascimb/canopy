import pytest

from canopy import create_app
from canopy.config import TestConfig
from canopy.extensions import db
from canopy.services.seed import seed_demo


@pytest.fixture()
def app(tmp_path):
    app = create_app(TestConfig)
    # Photo uploads go under the instance folder; keep them out of the real one.
    app.instance_path = str(tmp_path)
    with app.app_context():
        db.drop_all()
        db.create_all()
        seed_demo()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def runner(app):
    return app.test_cli_runner()
