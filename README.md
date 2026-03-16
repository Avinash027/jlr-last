# Keyword-Based Instructional Video Step Splitter MVP

A local-only MVP that processes instructional videos to automatically detect steps based on spoken keywords, create video segments, and provide AI-powered Q&A about the transcript.

## Features

- Upload local video files
- Automatic speech-to-text transcription using Whisper
- Keyword-based step detection (e.g., "step one", "next step")
- Video segmentation - creates individual MP4 files for each step
- WebVTT subtitle generation
- Synchronized video playback with captions
- Interactive step list for navigation
- AI-powered Q&A chat interface using transcript content
- Local processing (no cloud services)

## Technology Stack

- **Backend**: Python + FastAPI
- **Speech-to-Text**: OpenAI Whisper (local model)
- **Video Processing**: FFmpeg
- **AI Q&A**: LangChain + Groq API
- **Embeddings**: Sentence Transformers
- **Vector Store**: FAISS
- **Frontend**: HTML, CSS, Vanilla JavaScript

## Prerequisites

- Python 3.8+
- FFmpeg installed and in PATH
- Sufficient disk space for Whisper model download (~500MB)
- Internet connection for Groq API (Q&A feature)

## Installation

1. Install FFmpeg:
   - On Windows: `winget install ffmpeg`
   - On macOS: `brew install ffmpeg`
   - On Linux: `sudo apt install ffmpeg`

2. Clone or download this project

3. Install backend dependencies:
   ```bash
   cd backend
   pip install -r requirements.txt
   ```

## Running the Application

1. Start the backend server:
   ```bash
   cd backend
   python main.py
   ```

2. Open your browser and go to `http://localhost:8005/static/index.html`

## Usage

1. Click "Choose File" and select a video file (MP4, AVI, MOV, MKV)
2. Click "Process Video"
3. Wait for processing to complete (may take several minutes for longer videos)
4. View the video with captions and navigate using the step list
5. Play individual video segments for each detected step
6. Ask questions about the transcript in the chat interface

## How It Works

1. **Video Processing**: Audio extraction and transcription with Whisper
2. **Step Detection**: Scans transcript for keywords to identify step boundaries
3. **Video Segmentation**: Creates physical video cuts at step timestamps
4. **Caption Generation**: Creates WebVTT files for video subtitles
5. **Q&A System**: Uses LangChain with Groq API to answer questions about transcript content

## Keywords for Step Detection

The system detects steps using these keywords:
- "step one", "step two", etc.
- "next step"
- "after that"
- "now we will"
- "finally"
- "first", "second", "third", etc.

## Q&A Feature

- Uses the full transcript as knowledge base
- Splits text into chunks for efficient retrieval
- Creates embeddings using Sentence Transformers
- Stores in FAISS vector database
- Answers questions using Groq's Mixtral model
- Maintains conversation history in the chat interface

## Demo Use Case

Upload a tutorial video with speech like:
> "Step one, open the box... Next step, remove the components... Finally, assemble everything."

The system will automatically output:
- Step 1: Open the box (18s segment)
- Step 2: Remove components (46s segment)
- Step 3: Assemble everything (1:44s segment)

With captions, navigation, and Q&A capabilities.

## API Key

The Groq API key is included in the code for demo purposes. In production, use environment variables.

## Limitations

- English language only
- Local processing (no cloud services)
- Requires decent CPU/GPU for Whisper
- Q&A responses depend on transcript quality
- No advanced video editing (timestamp-based only)