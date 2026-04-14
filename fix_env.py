import subprocess
import sys
import os

project_id = "project-35a19390-6fd7-4e66-8ed"
region = "us-central1"
service = "jlr-erp-backend"

MONGODB_URL = "mongodb+srv://avinash106shinde_db_user:lVdmgTHL8hQeiYXU@cluster0.9uhcbta.mongodb.net/Manufacturing_ERP_Training?retryWrites=true&w=majority&appName=Cluster0"
GEMINI_API_KEY = "AIzaSyDL87lcuy8SnPjtz3Ti0nx-jjn6FCkbp3k"
GROQ_API_KEY = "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"

env = os.environ.copy()
env["MONGODB_URL"] = MONGODB_URL
env["GEMINI_API_KEY"] = GEMINI_API_KEY
env["GROQ_API_KEY"] = GROQ_API_KEY

cmd = [
    "gcloud", "run", "services", "update", service,
    "--region", region,
    "--project", project_id,
    "--update-env-vars",
    f"MONGODB_URL={MONGODB_URL},GEMINI_API_KEY={GEMINI_API_KEY},GROQ_API_KEY={GROQ_API_KEY}"
]

print(f"Updating Cloud Run environment variables...")
print(f"MONGODB_URL = {MONGODB_URL}")

process = subprocess.Popen(cmd, stdout=sys.stdout, stderr=sys.stderr, shell=True)
process.wait()
print(f"\nDone. Exit code: {process.returncode}")
