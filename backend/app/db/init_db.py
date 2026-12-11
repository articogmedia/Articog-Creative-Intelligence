from app.db import models
from app.db.session import engine


def initialize_database() -> None:
    if not models.Base.metadata.tables:
        raise RuntimeError("No database models have been registered.")
    models.Base.metadata.create_all(bind=engine)


if __name__ == "__main__":
    initialize_database()
    print("Database tables created.")
