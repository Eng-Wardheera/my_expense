# app/extensions.py

from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_pymongo import PyMongo
from flask_mail import Mail


# PostgreSQL / Neon
db = SQLAlchemy()
migrate = Migrate()

# MongoDB — retained for existing Maareeye features
mongo = PyMongo()

# Email
mail = Mail()