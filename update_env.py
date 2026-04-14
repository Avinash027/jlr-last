import subprocess
import sys

cmd = '''gcloud run services update jlr-erp-backend --region us-central1 --project project-35a19390-6fd7-4e66-8ed --update-env-vars="MONGODB_URL=mongodb+srv://avinash106shinde_db_user:lVdmgTHL8hQeiYXU@cluster0.9uhcbta.mongodb.net/Manufacturing_ERP_Training?retryWrites=true^&w=majority^&appName=Cluster0"'''

print(f"Executing: {cmd}")
process = subprocess.Popen(cmd, stdout=sys.stdout, stderr=sys.stderr, shell=True)
process.wait()
print(f"Exit code: {process.returncode}")
