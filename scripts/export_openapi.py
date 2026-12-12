import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import json

from app.main import app

with open("api/openapi.json", "w") as f:
    json.dump(app.openapi(), f, indent=2)
print("wrote api/openapi.json")
