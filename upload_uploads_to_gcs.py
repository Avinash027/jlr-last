import os
import sys
from google.cloud import storage as gcs_storage

PROJECT_ID = "supple-apricot-499604-n8"
GCS_BUCKET = "jlr-video-uploads-supple-apricot-499604-n8"
LOCAL_DIR = "frontend/uploads"

def upload_files():
    print(f"Connecting to GCS project {PROJECT_ID}...")
    client = gcs_storage.Client(project=PROJECT_ID)
    try:
        bucket = client.get_bucket(GCS_BUCKET)
    except Exception as e:
        print(f"Error getting bucket {GCS_BUCKET}: {e}")
        # Try to create it
        try:
            print(f"Attempting to create bucket {GCS_BUCKET}...")
            bucket = client.create_bucket(GCS_BUCKET, location="us-central1")
            print("Bucket created.")
        except Exception as create_err:
            print(f"Failed to create bucket: {create_err}")
            sys.exit(1)

    if not os.path.exists(LOCAL_DIR):
        print(f"Local uploads directory {LOCAL_DIR} does not exist!")
        sys.exit(1)

    files = [f for f in os.listdir(LOCAL_DIR) if os.path.isfile(os.path.join(LOCAL_DIR, f))]
    print(f"Found {len(files)} files to upload to GCS...")

    uploaded_count = 0
    skipped_count = 0

    for i, filename in enumerate(files, 1):
        local_path = os.path.join(LOCAL_DIR, filename)
        blob_name = filename  # Mount point is /frontend/uploads, so we upload directly to root of bucket
        blob = bucket.blob(blob_name)
        
        # Check if already exists in GCS with same size to save bandwidth
        try:
            blob.reload()
            gcs_size = blob.size
            local_size = os.path.getsize(local_path)
            if gcs_size == local_size:
                print(f"[{i}/{len(files)}] Skipping {filename} (Already exists with same size {gcs_size} bytes)")
                skipped_count += 1
                continue
        except Exception:
            # Blob doesn't exist or error, we'll upload
            pass

        print(f"[{i}/{len(files)}] Uploading {filename} ({os.path.getsize(local_path)} bytes)...")
        try:
            blob.chunk_size = 5 * 1024 * 1024  # 5MB chunks
            blob.upload_from_filename(local_path, timeout=600)
            print(f"  ✅ Uploaded {filename}")
            uploaded_count += 1
        except Exception as e:
            print(f"  ❌ Failed to upload {filename}: {e}")

    print(f"\nUpload run complete: {uploaded_count} uploaded, {skipped_count} skipped, {len(files)} total files.")

if __name__ == "__main__":
    upload_files()
