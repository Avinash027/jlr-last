# 🚀 Google Cloud Platform (GCP) Deployment Guide

This document outlines the exact steps for the DevOps / IT team to deploy the **Video Step-Splitting & AI SOP Generator** to a Google Compute VM instance securely, leveraging cost-efficient Cloud Bucket sizing.

---

### 📋 **Step 1: Provision the VM Instance**
In your Google Cloud Console, create a Compute Engine VM with the following specifications:
*   **Machine Type**: `e2-standard-2` (2 vCPUs, 8 GB RAM)
*   **Operating System**: `Ubuntu 22.04 LTS`
*   **Boot Disk SSD size**: `30 GB` (Used for code nodes & local OS buffering templates).
*   **Firewall**: Checkmark **Allow HTTP traffic** and **Allow HTTPS traffic**.

---

### 🗄️ **Step 2: Create a Google Cloud Storage Bucket**
To keep storage costs low (\$0.02/GB), do not store videos on the VM disk directly.
1.  Go to **Cloud Storage** $\rightarrow$ **Buckets**.
2.  Create a Bucket named `[YOUR_PROJECT_ID]-video-assets`.
3.  Set location to **Regional** (Match your VM location for latency optimization).
4.  Storage Class: **Standard**.

---

### 🛠️ **Step 3: Server Node Configuration**
SSH into your Ubuntu VM, and run the following absolute setup to activate the baseline nodes:

```bash
# 1. Install Docker & Utilities
sudo apt update && sudo apt install -y docker.io docker-compose git

# 2. Setup GCS Fuse (Mounts your Cloud Bucket as a local folder)
# This allows the container to write files as if they were local directly into Google's bucket storage lines.
export BUCKET_NAME="[YOUR_PROJECT_ID]-video-assets"

# 3. Create absolute media path endpoints
sudo mkdir -p /media/jlr-uploads
```

---

### 🚀 **Step 4: Clone & Run Container**
Clone the codebase setup into the VM, specify your API definitions inside `.env`, and trigger the composition overlays:

1.  Place your backend secrets into an `.env` file sitting right next to your `docker-compose.yml`:
    ```bash
    cat <<EOF > .env
    GEMINI_API_KEY=AIzaSy...your_gemini_key
    GROQ_API_KEY=gsk_...your_groq_key
    MONGODB_URL=mongodb://database:27017
    EOF
    ```

2.  Trigger composition:
    ```bash
    # Run the containerized applications
    docker-compose up --build -d
    ```

---

### 🚨 **Network & SSL Management (Optional but highly recommended)**
If pointing an enterprise Domain layout securely:
1.  Add a standard **Nginx Reverse Proxy** container inside the overlay.
2.  Map port 443 handling SSL handshakes down to internal port 8000 safely.
3.  Route requests comfortably. 

---

*Consult with database admins if strict persistent backups on local MongoDB volumes are required monthly.*
