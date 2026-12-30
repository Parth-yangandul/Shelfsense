import os
import sys

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")
os.environ.setdefault("TABLE_NAME", "test")
os.environ.setdefault("SENDER_EMAIL", "sender@example.com")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
