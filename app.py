import os
from datetime import datetime, timezone

from bson.errors import InvalidDocument
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

# Load environment variables
load_dotenv()

# Initialize Flask application
app = Flask(__name__)

# Maximum request size of 1 MB
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024

# MongoDB configuration
MONGO_HOST = os.getenv("MONGO_HOST", "localhost")
MONGO_PORT = int(os.getenv("MONGO_PORT", "27017"))
MONGO_DATABASE = os.getenv("MONGO_DATABASE", "flask_db")
MONGO_USERNAME = os.environ["MONGO_USERNAME"]
MONGO_PASSWORD = os.environ["MONGO_PASSWORD"]
MONGO_AUTH_SOURCE = os.getenv("MONGO_AUTH_SOURCE", "flask_db")

if not MONGO_USERNAME or not MONGO_PASSWORD:
    raise RuntimeError("MongoDB credentials must be configured.")

# Authenticated MongoDB connection
client = MongoClient(
    host=MONGO_HOST,
    port=MONGO_PORT,
    username=MONGO_USERNAME,
    password=MONGO_PASSWORD,
    authSource=MONGO_AUTH_SOURCE,
    serverSelectionTimeoutMS=5000,
    connectTimeoutMS=5000,
    socketTimeoutMS=5000,
)

# Database and collection
db = client[MONGO_DATABASE]
collection = db["data"]


# Home endpoint
@app.get("/")
def index():
    current_time = datetime.now(timezone.utc)
    return f"Welcome to the Flask app! The current time is: {current_time}"


# Insert data into MongoDB
@app.post("/data")
def insert_data():
    if not request.is_json:
        return jsonify({
            "error": "Content-Type must be application/json"
        }), 415

    data = request.get_json(silent=True)

    if not isinstance(data, dict) or not data:
        return jsonify({
            "error": "A non-empty JSON object is required"
        }), 400

    if "_id" in data:
        return jsonify({
            "error": "The _id field is reserved"
        }), 400

    try:
        collection.insert_one(data)
        return jsonify({"status": "Data inserted"}), 201

    except DuplicateKeyError:
        return jsonify({"error": "Duplicate document"}), 409

    except (InvalidDocument, OverflowError):
        return jsonify({"error": "Invalid document"}), 400

    except PyMongoError:
        app.logger.error("MongoDB insertion failed")
        return jsonify({"error": "Database unavailable"}), 503


# Retrieve data from MongoDB
@app.get("/data")
def get_data():
    try:
        documents = list(collection.find({}, {"_id": 0}))
        return jsonify(documents), 200

    except PyMongoError:
        app.logger.error("MongoDB retrieval failed")
        return jsonify({"error": "Database unavailable"}), 503


# Kubernetes liveness probe
@app.get("/health")
def health():
    return jsonify({"status": "healthy"}), 200


# Kubernetes readiness probe
@app.get("/ready")
def readiness():
    try:
        client.admin.command("ping")
        return jsonify({"status": "ready"}), 200

    except PyMongoError:
        return jsonify({"status": "not ready"}), 503


# Handle oversized requests
@app.errorhandler(413)
def request_too_large(error):
    return jsonify({"error": "Request exceeds 1 MB"}), 413


# Start Flask development server
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)