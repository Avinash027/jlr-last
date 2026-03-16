# 🚀 Google Cloud Run (Serverless) Deployment Guide

This document outlines the steps for launching the application on **Google Cloud Run** with persistent Storage Buckets for your video segments, utilizing your **existing API Keys**.

---

### 🗄️ **Step 1: Create a Google Cloud Storage Bucket**
Since Cloud Run is stateless, all video exports must be placed in a standalone bucket:
1. Go to **Cloud Storage** $\rightarrow$ **Buckets** in your GCP Console.
2. Create a Bucket named: `[YOUR_PROJECT_ID]-video-uploads`.
3. Set Location to **Regional** and Storage Class to **Standard**.

---

### 📦 **Step 2: Build & Push the Docker Image**
You must push your container into Google's fully managed **Artifact Registry** or **Container Registry** before deploying:

```bash
# 1. Authenticate your gcloud shell
gcloud auth configure-docker

# 2. Tag your existing local build for your cloud registry
docker tag jlr-copy-backend gcr.io/[YOUR_PROJECT_ID]/jlr-backend

# 3. Push to Google's Registry
docker push gcr.io/[YOUR_PROJECT_ID]/jlr-backend
```

---

### ☁️ **Step 3: Deploy to Cloud Run**
Run this unified push trigger to provision the container securely with your variables injected:

```bash
gcloud run deploy jlr-service \
  --image gcr.io/[YOUR_PROJECT_ID]/jlr-backend \
  --platform managed \
  --allow-unauthenticated \
  --port 8000 \
  --set-env-vars="GEMINI_API_KEY=[YOUR_CURRENT_KEY]" \
  --set-env-vars="GROQ_API_KEY=[YOUR_CURRENT_KEY]" \
  --set-env-vars="MONGODB_URL=mongodb+srv://[ATLAS_USER]:[ATLAS_PASS]@cluster0.mongodb.net/database"
```

---

### 🚨 **Handling Bucket Volume Mounts (Zero Code Change)**
To ensure videos stored inside `/frontend/uploads` don't disappear on restarts:
1. Go to your **Cloud Run Console Dashboard**.
2. Click into your newly deployed `jlr-service` $\rightarrow$ **Edit & Deploy New Revision**.
3. Scroll to **Volumes** $\rightarrow$ Click **Mount Volume**.
4. Select **Cloud Storage Bucket**.
5. Set Bucket name: `[YOUR_PROJECT_ID]-video-uploads`.
6. Set **Mount Path**: `/frontend/uploads`.
7. Click **Deploy**.

*All heavy cuts will now write securely straight into your low-cost bucket automatically with absolute code continuity!*
