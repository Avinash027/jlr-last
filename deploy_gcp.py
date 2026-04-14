import subprocess
import sys

project_id = "project-35a19390-6fd7-4e66-8ed"

def run_cmd(cmd):
    print(f"Running: {' '.join(cmd)}")
    process = subprocess.Popen(cmd, stdout=sys.stdout, stderr=sys.stderr, shell=True)
    process.wait()
    if process.returncode != 0:
        print(f"Command failed with exit code {process.returncode}")
        # sys.exit(process.returncode)

# 1. Enable APIs
print("Enabling necessary GCP APIs...")
run_cmd([
    "gcloud", "services", "enable", 
    "run.googleapis.com", 
    "cloudbuild.googleapis.com", 
    "artifactregistry.googleapis.com", 
    "--project", project_id
])

# 2. Deploy to Cloud Run
print("Starting Cloud Run Deployment...")
mongo_uri = "mongodb+srv://avinash106shinde_db_user:lVdmgTHL8hQeiYXU@cluster0.9uhcbta.mongodb.net/Manufacturing_ERP_Training?retryWrites=true&w=majority&appName=Cluster0"
gemini_key = "AIzaSyDL87lcuy8SnPjtz3Ti0nx-jjn6FCkbp3k"
groq_key = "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"

env_vars = f"GEMINI_API_KEY={gemini_key},GROQ_API_KEY={groq_key},MONGODB_URL={mongo_uri}"

run_cmd([
    "gcloud", "run", "deploy", "jlr-erp-backend",
    "--source", ".",
    "--region", "us-central1",
    "--project", project_id,
    "--allow-unauthenticated",
    "--port", "8000",
    "--set-env-vars", env_vars,
    "--quiet"
])
