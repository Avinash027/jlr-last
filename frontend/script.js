// Global state
let wesSteps = [];
let currentLanguage = 'en';
let processingResult = null;

// ===== INIT =====
document.addEventListener('DOMContentLoaded', function () {
    initFileUpload();
    initLanguageDropdown();
    initPrintButton();
    initViewFullVideo();
});

// ===== FILE UPLOAD WITH ANIMATION =====
function initFileUpload() {
    document.getElementById('videoFile').addEventListener('change', async function (e) {
        const file = e.target.files[0];
        if (!file) return;

        // Hide empty state
        document.getElementById('emptyState').style.display = 'none';

        // Show progress
        const progressContainer = document.getElementById('progressContainer');
        const progressBar = document.getElementById('progressBar');
        const progressText = document.getElementById('progressText');

        progressContainer.style.display = 'flex';
        animateProgress(progressBar, progressText);

        try {
            const formData = new FormData();
            formData.append('file', file);

            const response = await fetch('/process-video', {
                method: 'POST',
                body: formData
            });

            if (!response.ok) throw new Error('Processing failed');

            processingResult = await response.json();

            // Transform to WES format
            wesSteps = processingResult.steps.map((step, index) => ({
                process_id: index + 1,
                what: `Complete ${step.title.substring(0, 50)}...`,
                how: step.text.substring(0, 100) + (step.text.length > 100 ? '...' : ''),
                why: 'Ensures safety, quality standards, and process efficiency',
                video_clip: step.segment_video_path,
                thumbnail: step.thumbnail_path,
                original: step
            }));

            // Complete progress
            progressBar.style.setProperty('--progress', '100%');
            progressText.textContent = 'Complete ✓';

            setTimeout(() => {
                progressContainer.style.display = 'none';
                renderWESTable();
                document.getElementById('viewFullVideoBtn').style.display = 'block';
            }, 800);

        } catch (error) {
            alert('❌ Error: ' + error.message);
            progressContainer.style.display = 'none';
            document.getElementById('emptyState').style.display = 'block';
        }
    });
}

function animateProgress(progressBar, progressText) {
    let progress = 0;
    const interval = setInterval(() => {
        progress += Math.random() * 15;
        if (progress >= 90) {
            clearInterval(interval);
            progress = 90;
        }
        progressBar.style.setProperty('--progress', progress + '%');
        progressText.textContent = `Processing ${Math.floor(progress)}%`;
    }, 300);
}

// ===== RENDER WES TABLE WITH STAGGER ANIMATION =====
function renderWESTable() {
    const container = document.getElementById('wesRows');
    container.innerHTML = '';

    wesSteps.forEach((step, index) => {
        const row = document.createElement('div');
        row.className = 'wes-row';
        row.style.animationDelay = `${index * 0.1}s`;

        row.innerHTML = `
            <div class="process-number">
                <div>
                    PROCESS<br>
                    <span style="font-size:28px; display:block; margin-top:4px;">${step.process_id}</span>
                </div>
            </div>
            
            <div class="content-section">
                <div class="what-section">
                    <strong>WHAT</strong>
                    <p>${step.what}</p>
                </div>
                <div class="how-why-grid">
                    <div class="how-section">
                        <strong>HOW</strong>
                        <p>${step.how}</p>
                    </div>
                    <div class="why-section">
                        <strong>WHY</strong>
                        <p>${step.why}</p>
                    </div>
                </div>
            </div>
            
            <div class="video-thumbnail-container" onclick="playVideo('${step.video_clip}')">
                <img src="${step.thumbnail}" alt="Process ${step.process_id}" class="video-thumbnail">
                <div class="play-overlay">
                    <div class="play-icon">▶</div>
                </div>
                <div class="thumbnail-caption">
                    Click to play • Process ${step.process_id}
                </div>
            </div>
        `;

        container.appendChild(row);
    });
}

// ===== VIDEO MODAL =====
function playVideo(videoSrc) {
    const modal = document.getElementById('videoModal');
    const source = document.getElementById('modalSource');
    const video = document.getElementById('modalVideo');

    source.src = videoSrc;
    video.load();
    modal.style.display = 'block';
    setTimeout(() => video.play(), 150);
}

function closeModal() {
    const modal = document.getElementById('videoModal');
    const video = document.getElementById('modalVideo');
    modal.style.display = 'none';
    video.pause();
}

function toggleFullscreen() {
    const video = document.getElementById('modalVideo');
    if (video.requestFullscreen) video.requestFullscreen();
    else if (video.webkitRequestFullscreen) video.webkitRequestFullscreen();
}

function popoutVideo() {
    const src = document.getElementById('modalSource').src;
    window.open(src, 'Video', 'width=900,height=600');
}

// ===== VIEW FULL VIDEO =====
function initViewFullVideo() {
    document.getElementById('viewFullVideoBtn').addEventListener('click', () => {
        if (!processingResult) return;

        const modal = document.getElementById('fullVideoModal');
        const video = document.getElementById('fullVideo');
        const track = document.getElementById('captionTrack');

        video.src = processingResult.video_path;
        track.src = processingResult.vtt_path;
        modal.style.display = 'block';
        setTimeout(() => video.play(), 150);
    });
}

function closeFullVideoModal() {
    const modal = document.getElementById('fullVideoModal');
    const video = document.getElementById('fullVideo');
    modal.style.display = 'none';
    video.pause();
}

// ===== LANGUAGE DROPDOWN =====
function initLanguageDropdown() {
    document.getElementById('languageDropdown').addEventListener('change', async function () {
        currentLanguage = this.value;
        await translateWES(currentLanguage);
    });
}

async function translateWES(lang) {
    if (wesSteps.length === 0 || lang === 'en') return;

    for (let step of wesSteps) {
        const [whatTrans, howTrans, whyTrans] = await Promise.all([
            translateText(step.what, lang),
            translateText(step.how, lang),
            translateText(step.why, lang)
        ]);
        step.what = whatTrans;
        step.how = howTrans;
        step.why = whyTrans;
    }
    renderWESTable();
}

async function translateText(text, targetLang) {
    if (targetLang === 'en') return text;
    try {
        const res = await fetch('/translate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text, target_language: targetLang })
        });
        const data = await res.json();
        return data.translated_text;
    } catch { return text; }
}

// ===== PRINT FUNCTIONALITY =====
function initPrintButton() {
    document.getElementById('printBtn').addEventListener('click', () => {
        window.print();
    });
}

// Close modals on Escape
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        closeModal();
        closeFullVideoModal();
    }
});

// Update progress bar dynamically
const style = document.createElement('style');
style.textContent = `
    .progress-bar::after { width: var(--progress, 0%); }
`;
document.head.appendChild(style);

