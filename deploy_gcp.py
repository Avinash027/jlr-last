import subprocess
import sys

project_id = "supple-apricot-499604-n8"
region = "us-central1"
service_name = "jlr-erp-backend"
bucket_name = "jlr-video-uploads-supple-apricot-499604-n8"

def run_cmd(cmd):
    print(f"Running: {' '.join(cmd)}")
    process = subprocess.Popen(cmd, stdout=sys.stdout, stderr=sys.stderr, shell=True)
    process.wait()
    if process.returncode != 0:
        print(f"Command failed with exit code {process.returncode}")
        sys.exit(process.returncode)

# 1. Enable APIs
print("Enabling necessary GCP APIs...")
run_cmd([
    "gcloud", "services", "enable", 
    "run.googleapis.com", 
    "cloudbuild.googleapis.com", 
    "artifactregistry.googleapis.com",
    "secretmanager.googleapis.com",
    "--project", project_id
])

# 2. Deploy to Cloud Run with GCS Volume Mount and Secret Manager secrets
print("Starting Cloud Run Deployment...")

# Set up environment variables
env_vars = (
    f"PROJECT_ID={project_id},"
    f"LOCATION={region},"
    f"GCS_BUCKET_NAME={bucket_name},"
    "DB_NAME=Manufacturing_ERP_Training,"
    "GEMINI_MODEL=gemini-2.5-flash"
)

# Reference secrets stored in GCP Secret Manager (must exist and be granted access)
secrets = "MONGODB_URL=MONGODB_URL:latest,GROQ_API_KEY=GROQ_API_KEY:latest"

# Cloud Storage volume mount flags
volume_flag = f"name=uploads-vol,type=cloud-storage,bucket={bucket_name}"
mount_flag = "volume=uploads-vol,mount-path=/frontend/uploads"

run_cmd([
    "gcloud", "run", "deploy", service_name,
    "--source", ".",
    "--region", region,
    "--project", project_id,
    "--allow-unauthenticated",
    "--port", "8000",
    "--set-env-vars", env_vars,
    "--set-secrets", secrets,
    "--add-volume", volume_flag,
    "--add-volume-mount", mount_flag,
    "--use-http2",
    "--cpu", "4",
    "--memory", "8Gi",
    "--timeout", "3600",           # Max Cloud Run timeout (1hr) for long video processing
    "--concurrency", "10",         # Each instance handles up to 10 concurrent requests
    "--min-instances", "1",        # Keep at least 1 warm instance (avoids cold-start delays)
    "--max-instances", "5",        # Auto-scale up to 5 instances under heavy load
    "--quiet"
])

print("\nDeployment completed successfully!")

