import uuid
from models import WESNumberUpdate, WESNumberResponse, VideoByWESResponse, UpdateStepsRequest
from fastapi import FastAPI, File, UploadFile, HTTPException, Depends, Header, Form
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
import os
import tempfile
import subprocess
import whisper
import re
import shutil
from typing import List, Dict, Optional
from pydantic import BaseModel
import logging
from langchain_groq import ChatGroq
from langchain_core.runnables import RunnablePassthrough
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_text_splitters import CharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings
from dotenv import load_dotenv
from deep_translator import GoogleTranslator
from datetime import datetime
from bson import ObjectId
import bcrypt
import asyncio

# Import our new modules
from database import (
    init_db, get_users_collection, get_videos_collection,
    get_video_steps_collection, get_edit_logs_collection,
    get_comments_collection, get_user_progress_collection, serialize_doc,
    get_stations_collection, get_operators_collection,
    get_elements_collection, get_station_element_map_collection
)
from auth import create_session, get_current_user, hash_password, verify_password
from models import (
    UserCreate, UserLogin, UserResponse, StepEdit, StepEditResponse,
    CommentCreate, CommentResponse, ProgressUpdate, ProgressResponse,
    VideoResponse, EditLogResponse
)

# Load environment variables
load_dotenv()

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_ffmpeg_path():
    possible_paths = [
        r"C:\Users\Avina\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.0.1-full_build\bin\ffmpeg.exe",
        shutil.which("ffmpeg"),
    ]
    for path in possible_paths:
        if path and os.path.exists(path):
            return path
    raise RuntimeError("FFmpeg not found. Please install FFmpeg")

app = FastAPI(title="Video Step Splitter with Authentication")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
static_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
app.mount("/static", StaticFiles(directory=static_dir), name="static")
uploads_dir = os.path.join(os.path.dirname(__file__), "..", "frontend", "uploads")
os.makedirs(uploads_dir, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=uploads_dir), name="uploads")

# Whisper model
model = None

def get_whisper_model():
    global model
    if model is None:
        logger.info("Loading Whisper model...")
        try:
            model = whisper.load_model("medium")
            logger.info("Whisper model loaded successfully")
        except Exception as e:
            logger.error(f"Failed to load Whisper model: {str(e)}")
            raise RuntimeError(f"Failed to load Whisper model. Error: {str(e)}")
    return model

# ==================== SUPPORTED LANGUAGES ====================
SUPPORTED_LANGUAGES = ['en', 'hi', 'mr', 'sk', 'ta', 'te']

# ==================== BATCH TRANSLATION HELPER ====================
async def batch_translate_text(text: str, source_lang: str, target_langs: List[str]) -> Dict[str, str]:
    """
    Translate text into multiple target languages
    Returns dict with language codes as keys and translated text as values
    """
    translations = {}
    translations[source_lang] = text  # Keep original
    
    for target_lang in target_langs:
        if target_lang == source_lang:
            continue
        try:
            translator = GoogleTranslator(source=source_lang, target=target_lang)
            translated = translator.translate(text)
            translations[target_lang] = translated
            logger.info(f"Translated to {target_lang}: {text[:50]}... -> {translated[:50]}...")
        except Exception as e:
            logger.error(f"Translation error for {target_lang}: {str(e)}")
            translations[target_lang] = text  # Fallback to original
    
    return translations

async def batch_translate_step(step_data: Dict, source_lang: str) -> Dict:
    """
    Translate all fields of a step (what, how, why) into all supported languages
    """
    target_langs = [lang for lang in SUPPORTED_LANGUAGES if lang != source_lang]
    
    # Translate what, how, why
    what_translations = await batch_translate_text(step_data['what'], source_lang, target_langs)
    how_translations = await batch_translate_text(step_data['how'], source_lang, target_langs)
    why_translations = await batch_translate_text(step_data['why'], source_lang, target_langs)
    
    return {
        'what': what_translations,
        'how': how_translations,
        'why': why_translations
    }

async def batch_translate_transcript(transcript: str, source_lang: str) -> Dict[str, str]:
    """
    Translate full transcript into all supported languages
    """
    target_langs = [lang for lang in SUPPORTED_LANGUAGES if lang != source_lang]
    return await batch_translate_text(transcript, source_lang, target_langs)

# ==================== WES NUMBER GENERATION ====================
def generate_wes_number():
    """Generate unique WES number: YYYYMMDD-01, YYYYMMDD-02, etc."""
    import time
    date_part = datetime.utcnow().strftime('%Y%m%d')
    # Use timestamp milliseconds to generate sequential-looking number
    timestamp_ms = int(time.time() * 1000) % 10000
    sequence = (timestamp_ms // 100) + 1  # Creates sequence 01-99
    return f"{date_part}-{sequence:02d}"

# ==================== MULTILINGUAL STEP DETECTION ====================
class MultilingualStepDetector:
    """
    Advanced multilingual step detector for manufacturing videos.
    Supports: English, Hindi, Marathi, Slovak, Tamil, Telugu
    """
    def __init__(self):
        # Multilingual transition markers (strong boundaries)
        self.transitions_by_language = {
            'en': [r'^next[,.]?\s', r'^now[,.]?\s', r'^then[,.]?\s', r'^after that[,.]?\s',
                   r'^finally[,.]?\s', r'^first[,.]?\s', r'^second[,.]?\s', r'^moving on[,.]?\s',
                   r'that was the (first|second|third|\w+) (process|step)', r'completed?[,.]?\s*(next|now)',
                   r'\belement\b'],
            'es': [r'^siguiente[,.]?\s', r'^ahora[,.]?\s', r'^luego[,.]?\s', r'^después[,.]?\s',
                   r'^finalmente[,.]?\s', r'^primero[,.]?\s', r'^segundo[,.]?\s',
                   r'ese fue el (primer|segundo|tercer) proceso', r'completado[,.]?\s*siguiente'],
            'hi': [r'^अगला[,.]?\s', r'^अब[,.]?\s', r'^फिर[,.]?\s', r'^उसके बाद[,.]?\s',
                   r'^अंत में[,.]?\s', r'^पहले[,.]?\s', r'^दूसरे[,.]?\s'],
            'fr': [r'^ensuite[,.]?\s', r'^maintenant[,.]?\s', r'^puis[,.]?\s', r'^après[,.]?\s',
                   r'^finalement[,.]?\s', r'^premier[,.]?\s', r'^deuxième[,.]?\s',
                   r"c'était le (premier|deuxième|troisième) processus"],
            'de': [r'^nächste[,.]?\s', r'^jetzt[,.]?\s', r'^dann[,.]?\s', r'^danach[,.]?\s',
                   r'^schließlich[,.]?\s', r'^erste[,.]?\s', r'^zweite[,.]?\s',
                   r'das war der (erste|zweite|dritte) prozess'],
            'sk': [r'^ďalej[,.]?\s', r'^ďalší[,.]?\s', r'^teraz[,.]?\s', r'^potom[,.]?\s',
                   r'^nakoniec[,.]?\s', r'^najprv[,.]?\s', r'^za ďalšie[,.]?\s',
                   r'to bol (prvý|druhý|tretí) proces', r'hotovo[,.]?\s*ďalej'],
            'ta': [r'^அடுத்து[,.]?\s', r'^இப்போது[,.]?\s', r'^பின்னர்[,.]?\s', r'^கடைசியாக[,.]?\s',
                   r'^முதலில்[,.]?\s', r'^இரண்டாவது[,.]?\s'],
            'te': [r'^తరువాత[,.]?\s', r'^ఇప్పుడు[,.]?\s', r'^అప్పుడు[,.]?\s', r'^చివరగా[,.]?\s',
                   r'^మొదట[,.]?\s', r'^రెండవది[,.]?\s']
        }

        # Multilingual new object patterns
        self.object_patterns_by_language = {
            'en': [r'(next|now|then)[,.]?\s*we take (the|this|a)', r'(next|now|then)[,.]?\s*take (the|this|a)',
                   r'(next|now|then)[,.]?\s*grab (the|this|a)', r'(next|now|then)[,.]?\s*get (the|this|a)',
                   r'(next|now|then)[,.]?\s*we take (the|this|a) element', r'(next|now|then)[,.]?\s*take (the|this|a) element'],
            'es': [r'(siguiente|ahora|luego)[,.]?\s*tomamos (el|la|un|una)', r'(siguiente|ahora|luego)[,.]?\s*tomar (el|la|un|una)',
                   r'(siguiente|ahora|luego)[,.]?\s*agarrar (el|la|un|una)'],
            'hi': [r'(अगला|अब|फिर)[,.]?\s*हम लेते हैं', r'(अगला|अब|फिर)[,.]?\s*लें'],
            'fr': [r'(ensuite|maintenant|puis)[,.]?\s*nous prenons (le|la|un|une)', r'(ensuite|maintenant|puis)[,.]?\s*prendre (le|la|un|une)',
                   r'(ensuite|maintenant|puis)[,.]?\s*saisir (le|la|un|une)'],
            'de': [r'(nächste|jetzt|dann)[,.]?\s*nehmen wir (den|die|das|ein|eine)', r'(nächste|jetzt|dann)[,.]?\s*nehmen (den|die|das|ein|eine)'],
            'sk': [r'(ďalej|ďalší|teraz|potom)[,.]?\s*vezmeme (si )?(ten|túto|toto)', r'(ďalej|ďalší|teraz|potom)[,.]?\s*vziať (ten|túto|toto)',
                   r'(ďalej|ďalší|teraz|potom)[,.]?\s*zoberte (si )?(ten|túto|toto)'],
            'ta': [r'(அடுத்து|இப்போது|பின்னர்)[,.]?\s*நாம் எடுக்க', r'(அடுத்து|இப்போது|பின்னர்)[,.]?\s*எடுக்கவும்'],
            'te': [r'(తరువాత|ఇప్పుడు|అప్పుడు)[,.]?\s*మనం తీసుకుంటాము', r'(తరువాత|ఇప్పుడు|అప్పుడు)[,.]?\s*తీసుకోండి']
        }

        # Multilingual action verbs
        self.action_verbs_by_language = {
            'en': {
                'install': ['install', 'insert', 'place', 'position', 'mount', 'put in', 'fit'],
                'adjust': ['adjust', 'set', 'orient', 'arrange'],
                'secure': ['tighten', 'fasten', 'secure', 'lock', 'clamp', 'attach', 'close'],
                'verify': ['check', 'inspect', 'verify', 'ensure', 'confirm', 'test', 'examine'],
                'remove': ['remove', 'detach', 'pull out', 'extract', 'disconnect', 'take off'],
                'apply': ['apply', 'spread', 'press', 'push', 'slide'],
                'prepare': ['take', 'grab', 'pick up', 'get', 'retrieve', 'select'],
                'clean': ['clean', 'wipe', 'clear', 'wash'],
                'element': ['element', 'component', 'part', 'piece']
            },
            'es': {
                'install': ['instalar', 'insertar', 'colocar', 'posicionar', 'montar'],
                'adjust': ['ajustar', 'alinear', 'configurar', 'orientar'],
                'secure': ['apretar', 'asegurar', 'fijar', 'cerrar', 'sujetar'],
                'verify': ['verificar', 'inspeccionar', 'comprobar', 'confirmar', 'examinar'],
                'remove': ['quitar', 'retirar', 'extraer', 'desconectar'],
                'apply': ['aplicar', 'extender', 'presionar', 'empujar', 'deslizar'],
                'prepare': ['tomar', 'agarrar', 'coger', 'obtener'],
                'clean': ['limpiar', 'lavar']
            },
            'hi': {
                'install': ['इंस्टॉल', 'डालें', 'रखें', 'लगाएं'],
                'adjust': ['समायोजित', 'सेट', 'व्यवस्थित'],
                'secure': ['कसें', 'सुरक्षित', 'बंद'],
                'verify': ['जांचें', 'सत्यापित', 'पुष्टि'],
                'remove': ['हटाएं', 'निकालें'],
                'apply': ['लगाएं', 'दबाएं'],
                'prepare': ['लें', 'उठाएं'],
                'clean': ['साफ', 'धोएं']
            },
            'fr': {
                'install': ['installer', 'insérer', 'placer', 'positionner', 'monter'],
                'adjust': ['ajuster', 'aligner', 'régler', 'arranger'],
                'secure': ['serrer', 'fixer', 'attacher', 'fermer'],
                'verify': ['vérifier', 'inspecter', 'contrôler', 'confirmer'],
                'remove': ['retirer', 'enlever', 'extraire', 'déconnecter'],
                'apply': ['appliquer', 'étaler', 'presser', 'pousser'],
                'prepare': ['prendre', 'saisir', 'obtenir'],
                'clean': ['nettoyer', 'laver']
            },
            'de': {
                'install': ['installieren', 'einsetzen', 'platzieren', 'montieren'],
                'adjust': ['anpassen', 'ausrichten', 'einstellen'],
                'secure': ['festziehen', 'sichern', 'befestigen', 'schließen'],
                'verify': ['überprüfen', 'prüfen', 'bestätigen', 'kontrollieren'],
                'remove': ['entfernen', 'herausnehmen', 'trennen'],
                'apply': ['auftragen', 'drücken', 'schieben'],
                'prepare': ['nehmen', 'greifen', 'holen'],
                'clean': ['reinigen', 'waschen']
            },
            'sk': {
                'install': ['nainštalovať', 'vložiť', 'umiestniť', 'namontovať', 'dať'],
                'adjust': ['upraviť', 'zarovnať', 'nastaviť'],
                'secure': ['utiahnuť', 'zabezpečiť', 'upevniť', 'zatvoriť', 'pripojiť'],
                'verify': ['skontrolovať', 'overiť', 'potvrdiť', 'preskúmať'],
                'remove': ['odstrániť', 'vybrať', 'vytiahnuť', 'odpojiť'],
                'apply': ['aplikovať', 'naniesť', 'stlačiť', 'posunúť'],
                'prepare': ['vziať', 'uchopiť', 'získať'],
                'clean': ['vyčistiť', 'umyť']
            },
            'ta': {
                'install': ['நிறுவு', 'உள்ளிடு', 'வை', 'பொருத்து'],
                'adjust': ['சரி செய்', 'சீரமை'],
                'secure': ['இறுக்கு', 'பாதுகாப்பு', 'மூடு'],
                'verify': ['சரிபார்', 'ஆய்வு', 'உறுதிப்படுத்து'],
                'remove': ['அகற்று', 'வெளியே எடு'],
                'apply': ['பயன்படுத்து', 'அழுத்து'],
                'prepare': ['எடு', 'பிடி'],
                'clean': ['சுத்தம்', 'கழுவு']
            },
            'te': {
                'install': ['ఇన్స్టాల్', 'చొప్పించు', 'ఉంచు'],
                'adjust': ['సర్దుబాటు', 'సెట్'],
                'secure': ['బిగించు', 'భద్రపరచు', 'మూసివేయి'],
                'verify': ['తనిఖీ', 'నిర్ధారించు'],
                'remove': ['తొలగించు', 'బయటకు తీయండి'],
                'apply': ['వర్తించు', 'నొక్కండి'],
                'prepare': ['తీసుకో', 'పట్టుకో'],
                'clean': ['శుభ్రం', 'కడగండి']
            }
        }

        # Multilingual WHY templates
        self.why_templates_by_language = {
            'en': {
                'install': 'Ensures correct component placement and secure installation',
                'adjust': 'Ensures proper fit and alignment for optimal assembly',
                'secure': 'Prevents loosening during operation and ensures component stability',
                'verify': 'Ensures quality standards and prevents defects or damage',
                'remove': 'Prepares area for next assembly step and prevents contamination',
                'apply': 'Ensures proper application and secure attachment',
                'prepare': 'Prepares necessary component for installation',
                'clean': 'Maintains cleanliness and prevents contamination',
                'default': 'Ensures correct assembly process and component functionality'
            },
            'es': {
                'install': 'Asegura la colocación correcta del componente e instalación segura',
                'adjust': 'Asegura el ajuste y alineación adecuados para un ensamblaje óptimo',
                'secure': 'Previene el aflojamiento durante la operación y asegura la estabilidad',
                'verify': 'Asegura los estándares de calidad y previene defectos',
                'remove': 'Prepara el área para el siguiente paso y previene contaminación',
                'apply': 'Asegura la aplicación adecuada y fijación segura',
                'prepare': 'Prepara el componente necesario para la instalación',
                'clean': 'Mantiene la limpieza y previene contaminación',
                'default': 'Asegura el proceso de ensamblaje correcto'
            },
            'hi': {
                'install': 'सही घटक स्थान और सुरक्षित स्थापना सुनिश्चित करता है',
                'adjust': 'इष्टतम असेंबली के लिए उचित फिट और संरेखण सुनिश्चित करता है',
                'secure': 'संचालन के दौरान ढीलेपन को रोकता है और स्थिरता सुनिश्चित करता है',
                'verify': 'गुणवत्ता मानकों को सुनिश्चित करता है और दोषों को रोकता है',
                'remove': 'अगले चरण के लिए क्षेत्र तैयार करता है',
                'apply': 'उचित आवेदन और सुरक्षित संलग्नता सुनिश्चित करता है',
                'prepare': 'स्थापना के लिए आवश्यक घटक तैयार करता है',
                'clean': 'स्वच्छता बनाए रखता है और संदूषण रोकता है',
                'default': 'सही असेंबली प्रक्रिया सुनिश्चित करता है'
            },
            'fr': {
                'install': 'Assure le placement correct du composant et une installation sécurisée',
                'adjust': 'Assure un ajustement et un alignement appropriés',
                'secure': 'Empêche le desserrage pendant l\'opération',
                'verify': 'Assure les normes de qualité et prévient les défauts',
                'remove': 'Prépare la zone pour l\'étape suivante',
                'apply': 'Assure une application correcte et une fixation sécurisée',
                'prepare': 'Prépare le composant nécessaire pour l\'installation',
                'clean': 'Maintient la propreté et prévient la contamination',
                'default': 'Assure le processus d\'assemblage correct'
            },
            'de': {
                'install': 'Stellt korrekte Komponentenplatzierung und sichere Installation sicher',
                'adjust': 'Stellt richtige Passform und Ausrichtung sicher',
                'secure': 'Verhindert Lockerung während des Betriebs',
                'verify': 'Stellt Qualitätsstandards sicher und verhindert Mängel',
                'remove': 'Bereitet Bereich für nächsten Schritt vor',
                'apply': 'Stellt richtige Anwendung und sichere Befestigung sicher',
                'prepare': 'Bereitet notwendige Komponente für Installation vor',
                'clean': 'Erhält Sauberkeit und verhindert Kontamination',
                'default': 'Stellt korrekten Montageprozess sicher'
            },
            'sk': {
                'install': 'Zabezpečuje správne umiestnenie komponentu a bezpečnú inštaláciu',
                'adjust': 'Zabezpečuje správne prispôsobenie a zarovnanie',
                'secure': 'Zabráni uvoľneniu počas prevádzky a zabezpečí stabilitu',
                'verify': 'Zabezpečuje štandardy kvality a predchádza defektom',
                'remove': 'Pripraví oblasť na ďalší krok montáže',
                'apply': 'Zabezpečuje správnu aplikáciu a bezpečné pripevnenie',
                'prepare': 'Pripraví potrebný komponent na inštaláciu',
                'clean': 'Udržuje čistotu a predchádza kontaminácii',
                'default': 'Zabezpečuje správny proces montáže'
            },
            'ta': {
                'install': 'சரியான கூறு வைப்பு மற்றும் பாதுகாப்பான நிறுவலை உறுதி செய்கிறது',
                'adjust': 'சரியான பொருத்தம் மற்றும் சீரமைப்பை உறுதி செய்கிறது',
                'secure': 'செயல்பாட்டின் போது தளர்வதைத் தடுக்கிறது',
                'verify': 'தர தரத்தை உறுதி செய்து குறைபாடுகளைத் தடுக்கிறது',
                'remove': 'அடுத்த படிக்கு பகுதியைத் தயார் செய்கிறது',
                'apply': 'சரியான பயன்பாடு மற்றும் பாதுகாப்பான இணைப்பை உறுதி செய்கிறது',
                'prepare': 'நிறுவலுக்கு தேவையான கூறுகளை தயார் செய்கிறது',
                'clean': 'சுத்தத்தை பராமரிக்கிறது மற்றும் மாசுபடுவதைத் தடுக்கிறது',
                'default': 'சரியான அசெம்பிளி செயல்முறையை உறுதி செய்கிறது'
            },
            'te': {
                'install': 'సరైన భాగం స్థానం మరియు సురక్షిత సంస్థాపనను నిర్ధారిస్తుంది',
                'adjust': 'సరైన సరిపోయేలా మరియు అమరికను నిర్ధారిస్తుంది',
                'secure': 'ఆపరేషన్ సమయంలో వదులుకోకుండా నిరోధిస్తుంది',
                'verify': 'నాణ్యత ప్రమాణాలను నిర్ధారిస్తుంది మరియు లోపాలను నిరోధిస్తుంది',
                'remove': 'తదుపరి దశ కోసం ప్రాంతాన్ని సిద్ధం చేస్తుంది',
                'apply': 'సరైన అప్లికేషన్ మరియు సురక్షిత అటాచ్మెంట్ను నిర్ధారిస్తుంది',
                'prepare': 'సంస్థాపన కోసం అవసరమైన భాగాన్ని సిద్ధం చేస్తుంది',
                'clean': 'పరిశుభ్రతను నిర్వహిస్తుంది మరియు కలుషితాన్ని నిరోధిస్తుంది',
                'default': 'సరైన అసెంబ్లీ ప్రక్రియను నిర్ధారిస్తుంది'
            }
        }

        self.current_language = 'en'  # Default

    def set_language(self, lang_code: str):
        """Set the detected language for step processing"""
        if lang_code in self.transitions_by_language:
            self.current_language = lang_code
            logger.info(f"Step detector language set to: {lang_code}")
        else:
            logger.warning(f"Language {lang_code} not fully supported, using English fallback")
            self.current_language = 'en'

    def detect_steps_from_segments(self, segments: List[Dict], detected_language: str = 'en') -> List[Dict]:
        """Main detection function with language support"""
        self.set_language(detected_language)
        logger.info(f"Starting multilingual step detection from {len(segments)} segments in {detected_language}")
        
        steps = []
        current_step_segments = []
        step_number = 0

        # Get language-specific patterns
        strong_transitions = self.transitions_by_language.get(self.current_language, self.transitions_by_language['en'])
        object_patterns = self.object_patterns_by_language.get(self.current_language, self.object_patterns_by_language['en'])

        for i, segment in enumerate(segments):
            text = segment["text"].strip()
            if not text:
                continue
            
            text_lower = text.lower()
            start_time = segment["start"]
            end_time = segment["end"]
            is_new_step = False

            # 1. Check for strong transition
            for pattern in strong_transitions:
                if re.search(pattern, text_lower):
                    is_new_step = True
                    logger.info(f"Transition found ({self.current_language}): '{text[:50]}'")
                    break

            # 2. Check for new object introduction
            if not is_new_step:
                for pattern in object_patterns:
                    if re.search(pattern, text_lower):
                        is_new_step = True
                        logger.info(f"New object ({self.current_language}): '{text[:50]}'")
                        break

            # 3. Check for long silence
            if not is_new_step and current_step_segments:
                last_end = current_step_segments[-1]["end"]
                silence_duration = start_time - last_end
                if silence_duration > 3.0:
                    is_new_step = True
                    logger.info(f"Long silence detected: {silence_duration:.2f}s")

            # Save current step and start new one
            if is_new_step and current_step_segments:
                step_number += 1
                step_data = self._create_step_from_segments(current_step_segments, step_number)
                steps.append(step_data)
                current_step_segments = []
            
            current_step_segments.append(segment)

        # Add final step
        if current_step_segments:
            step_number += 1
            step_data = self._create_step_from_segments(current_step_segments, step_number)
            steps.append(step_data)
        
        logger.info(f"Detected {len(steps)} logical steps in {self.current_language}")
        return steps

    def _create_step_from_segments(self, segments: List[Dict], step_number: int) -> Dict:
        """Create step with language-aware WHAT/HOW/WHY"""
        full_text = " ".join([seg["text"].strip() for seg in segments])
        start_time = segments[0]["start"]
        end_time = segments[-1]["end"]
        
        cleaned_text = self._clean_text(full_text)
        what = self._generate_what(cleaned_text)
        how = cleaned_text
        why = self._generate_why(cleaned_text)
        
        return {
            "number": step_number,
            "start_time": start_time,
            "end_time": end_time,
            "text": cleaned_text,
            "title": what,
            "what": what,
            "how": how,
            "why": why
        }

    def _clean_text(self, text: str) -> str:
        """Clean transcript text"""
        text = re.sub(r'\s*/\s*', ' alebo ' if self.current_language == 'sk' else ' or ', text)
        text = re.sub(r'\s+slash\s+', ' alebo ' if self.current_language == 'sk' else ' or ', text, flags=re.IGNORECASE)
        
        # Language-specific filler words
        fillers = {
            'en': [' um ', ' uh ', ' like ', ' you know ', ' basically ', ' actually '],
            'es': [' eh ', ' este ', ' pues '],
            'sk': [' ehm ', ' teda ', ' takže '],
            'de': [' ähm ', ' also ', ' halt '],
            'fr': [' euh ', ' ben ', ' alors ']
        }
        
        current_fillers = fillers.get(self.current_language, fillers['en'])
        for filler in current_fillers:
            text = re.sub(filler, ' ', text, flags=re.IGNORECASE)
        
        text = re.sub(r'\s+', ' ', text).strip()
        if text:
            text = text[0].upper() + text[1:]
        return text

    def _generate_what(self, text: str) -> str:
        """Generate WHAT in detected language"""
        text_lower = text.lower()
        action_verbs = self.action_verbs_by_language.get(self.current_language, self.action_verbs_by_language['en'])
        
        for category, verbs in action_verbs.items():
            for verb in verbs:
                pattern = rf'\b{re.escape(verb)}\b\s+(?:the\s+|this\s+|a\s+|si\s+|ten\s+|túto\s+|toto\s+)?([\w\s]+?)(?:\.|,|\s+and\s+|\s+in\s+|\s+to\s+|\s+into\s+|\s+a\s+)'
                match = re.search(pattern, text_lower)
                if match:
                    obj = match.group(1).strip()
                    obj_words = obj.split()[:3]
                    obj_clean = ' '.join(obj_words)
                    result = f"{verb.capitalize()} {obj_clean}"
                    if result and result.strip():
                        return result
        
        words = text.split()[:8]
        result = ' '.join(words) if len(words) < 8 else ' '.join(words) + '...'
        # Ensure we always return something non-empty
        return result.strip() if result.strip() else "Process step"

    def _generate_why(self, text: str) -> str:
        """Generate WHY in detected language"""
        text_lower = text.lower()
        action_verbs = self.action_verbs_by_language.get(self.current_language, self.action_verbs_by_language['en'])
        why_templates = self.why_templates_by_language.get(self.current_language, self.why_templates_by_language['en'])
        
        for category, verbs in action_verbs.items():
            for verb in verbs:
                if f' {verb} ' in f' {text_lower} ':
                    return why_templates.get(category, why_templates['default'])
        
        return why_templates['default']

# Global detector instance
step_detector = MultilingualStepDetector()

class Step(BaseModel):
    number: int
    start_time: float
    end_time: float
    text: str
    title: str
    segment_video_path: str
    thumbnail_path: str

class ProcessingResult(BaseModel):
    video_path: str
    vtt_path: str
    steps: List[Step]
    transcript: str
    video_id: str
    detected_language: str

class QARequest(BaseModel):
    transcript: str
    question: str

class QAResponse(BaseModel):
    answer: str

class TranslateRequest(BaseModel):
    text: str
    target_language: str

class TranslateResponse(BaseModel):
    translated_text: str

# ==================== HELPER FUNCTIONS ====================
def extract_audio(video_path: str, audio_path: str):
    logger.info(f"Extracting audio from {video_path} to {audio_path}")
    ffmpeg_path = get_ffmpeg_path()
    cmd = [
        ffmpeg_path, "-i", video_path, "-vn", "-acodec", "pcm_s16le",
        "-ar", "16000", "-ac", "1", audio_path, "-y"
    ]
    subprocess.run(cmd, check=True)
    logger.info("Audio extraction completed")

def transcribe_audio(audio_path: str) -> Dict:
    logger.info(f"Starting transcription for {audio_path}")
    model = get_whisper_model()
    ffmpeg_bin_dir = r"C:\Users\Avina\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.0.1-full_build\bin"
    original_path = os.environ.get('PATH', '')
    os.environ['PATH'] = ffmpeg_bin_dir + ";" + original_path
    
    try:
        result = model.transcribe(
            audio_path,
            word_timestamps=True,
            verbose=False
        )
        detected_lang = result.get('language', 'unknown')
        logger.info(f"Transcription completed, detected language: {detected_lang}")
        return result
    except Exception as e:
        logger.error(f"Transcription error: {str(e)}")
        raise
    finally:
        os.environ['PATH'] = original_path

def detect_steps(transcript_segments: List[Dict], detected_language: str = 'en') -> List[Dict]:
    """Use multilingual step detector"""
    return step_detector.detect_steps_from_segments(transcript_segments, detected_language)

def trim_video_segment(input_path: str, output_path: str, start_time: float, end_time: float):
    duration = end_time - start_time
    ffmpeg_path = get_ffmpeg_path()
    cmd = [
        ffmpeg_path, "-ss", str(start_time), "-i", input_path, "-t", str(duration),
        "-c:v", "libx264", "-c:a", "aac", "-strict", "experimental",
        output_path, "-y"
    ]
    subprocess.run(cmd, check=True)
    logger.info(f"Segment saved to {output_path}")

def generate_thumbnail(video_path: str, thumbnail_path: str, time: float):
    ffmpeg_path = get_ffmpeg_path()
    cmd = [
        ffmpeg_path, "-ss", str(time), "-i", video_path,
        "-vframes", "1", "-q:v", "2",
        thumbnail_path, "-y"
    ]
    subprocess.run(cmd, check=True)
    logger.info(f"Thumbnail saved to {thumbnail_path}")

def generate_vtt(transcript_segments: List[Dict], vtt_path: str):
    logger.info(f"Generating VTT file at {vtt_path}")
    with open(vtt_path, "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n")
        for i, segment in enumerate(transcript_segments, 1):
            start = segment["start"]
            end = segment["end"]
            text = segment["text"].strip()
            start_str = f"{int(start//3600):02d}:{int((start%3600)//60):02d}:{start%60:.3f}"
            end_str = f"{int(end//3600):02d}:{int((end%3600)//60):02d}:{end%60:.3f}"
            f.write(f"{i}\n")
            f.write(f"{start_str} --> {end_str}\n")
            f.write(f"{text}\n\n")
    logger.info("VTT generation completed")

def generate_wes_number():
    """Generate unique WES number: WES-YYYYMMDD-XXXXX"""
    date_part = datetime.utcnow().strftime('%Y%m%d')
    unique_part = str(uuid.uuid4())[:8].upper()
    return f"WES-{date_part}-{unique_part}"


# ==================== STARTUP EVENT ====================
@app.on_event("startup")
async def startup_event():
    await init_db()
    logger.info("🚀 Application started successfully")

# ==================== AUTH ENDPOINTS ====================
@app.post("/register", response_model=UserResponse)
async def register(user_data: UserCreate):
    users = get_users_collection()
    existing = await users.find_one({"username": user_data.username})
    if existing:
        raise HTTPException(status_code=400, detail="Username already exists")
    if user_data.role not in ["creator", "approver", "user", "auditor", "admin"]:
        raise HTTPException(status_code=400, detail="Invalid role")
    hashed_pw = await hash_password(user_data.password)
    user_doc = {
        "username": user_data.username,
        "password_hash": hashed_pw,
        "role": user_data.role,
        "full_name": user_data.full_name,
        "created_at": datetime.utcnow()
    }
    result = await users.insert_one(user_doc)
    logger.info(f"New user registered: {user_data.username} ({user_data.role})")
    return UserResponse(
        id=str(result.inserted_id),
        username=user_data.username,
        role=user_data.role,
        full_name=user_data.full_name
    )

@app.post("/login")
async def login(credentials: UserLogin):
    users = get_users_collection()
    user = await users.find_one({"username": credentials.username})
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not await verify_password(credentials.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = await create_session(str(user["_id"]), user["username"], user["role"])
    logger.info(f"User logged in: {user['username']} ({user['role']})")
    return {
        "token": token,
        "user": {
            "id": str(user["_id"]),
            "username": user["username"],
            "role": user["role"],
            "full_name": user["full_name"]
        }
    }

@app.get("/me", response_model=UserResponse)
async def get_me(current_user: dict = Depends(get_current_user)):
    users = get_users_collection()
    user = await users.find_one({"_id": ObjectId(current_user["user_id"])})
    return UserResponse(
        id=str(user["_id"]),
        username=user["username"],
        role=user["role"],
        full_name=user.get("full_name", "")
    )

@app.post("/logout")
async def logout(current_user: dict = Depends(get_current_user)):
    from database import get_sessions_collection
    sessions = get_sessions_collection()
    await sessions.delete_many({"user_id": current_user["user_id"]})
    logger.info(f"User logged out: {current_user['username']}")
    return {"message": "Logged out successfully"}

# ==================== VIDEO PROCESSING WITH PRE-TRANSLATION ====================
@app.post("/process-video", response_model=ProcessingResult)
async def process_video(
    file: UploadFile = File(...), 
    station_id: str = Form(...),
    qps_id: str = Form(...),
    wes_number: Optional[str] = Form(None),
    wes_description: Optional[str] = Form(None),
    current_user: dict = Depends(get_current_user)
):
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can process videos")
    
    logger.info(f"Received video upload: {file.filename}")
    
    if not file.filename.endswith(('.mp4', '.avi', '.mov', '.mkv')):
        raise HTTPException(status_code=400, detail="Unsupported file type")
    
    # Ensure station and qps are valid/created
    stations_col = get_stations_collection()
    try:
        station = await stations_col.find_one({"_id": ObjectId(station_id)})
    except:
        raise HTTPException(status_code=400, detail="Invalid station_id format")
        
    if not station:
        raise HTTPException(status_code=404, detail="Station not found")
    
    operators_col = get_operators_collection()
    operator = await operators_col.find_one({"qps_id": qps_id, "station_id": station_id})
    if not operator:
        # Create a basic operator profile if it doesn't exist
        operator_doc = {
            "qps_id": qps_id,
            "station_id": station_id,
            "station_number": station.get("station_number", ""),
            "name": f"Operator {qps_id}",
            "status": "Active",
            "created_at": datetime.utcnow()
        }
        await operators_col.insert_one(operator_doc)
        logger.info(f"Created new operator profile for QPS: {qps_id}")

    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = os.path.join(temp_dir, "video.mp4")
            audio_path = os.path.join(temp_dir, "audio.wav")
            vtt_path = os.path.join(temp_dir, "subtitles.vtt")
            
            with open(video_path, "wb") as f:
                content = await file.read()
                f.write(content)
            
            extract_audio(video_path, audio_path)
            result = transcribe_audio(audio_path)
            segments = result["segments"]
            transcript = result["text"]
            detected_language = result.get("language", "en")
            
            logger.info(f"🌍 Detected language: {detected_language}")
            
            # Use multilingual step detection
            steps = detect_steps(segments, detected_language)
            generate_vtt(segments, vtt_path)
            
            uploads_dir = "../frontend/uploads"
            os.makedirs(uploads_dir, exist_ok=True)
            
            perm_video_path = os.path.join(uploads_dir, file.filename)
            perm_vtt_path = os.path.join(uploads_dir, f"{os.path.splitext(file.filename)[0]}.vtt")
            
            shutil.copy(video_path, perm_video_path)
            shutil.copy(vtt_path, perm_vtt_path)
            
            # ==================== PHASE 1: PRE-TRANSLATE TRANSCRIPT ====================
            logger.info("🔄 Starting batch translation of full transcript...")
            transcript_translations = await batch_translate_transcript(transcript, detected_language)
            logger.info(f"✅ Transcript translated to {len(transcript_translations)} languages")
            
            # Use provided WES number or generate one
            if not wes_number:
                wes_number = generate_wes_number()
            logger.info(f"🔢 WES number: {wes_number}")

            # ── Upsert Element record (avoids duplicate-key on re-upload) ──
            elements_col = get_elements_collection()
            element_doc_fields = {
                "wes_number":    wes_number,
                "description":   wes_description or f"Process video for {wes_number}",
                "station_id":    station_id,
                "station_number": station.get("station_number", ""),
                "has_video":     True,
                "status":        "Active",
            }
            existing_elem = await elements_col.find_one({"wes_number": wes_number})
            if existing_elem:
                await elements_col.update_one({"_id": existing_elem["_id"]}, {"$set": element_doc_fields})
                element_id = str(existing_elem["_id"])
            else:
                element_doc_fields["created_at"] = datetime.utcnow()
                elem_result = await elements_col.insert_one(element_doc_fields)
                element_id = str(elem_result.inserted_id)

            # Ensure SEM mapping exists (idempotent)
            sem_col = get_station_element_map_collection()
            existing_sem = await sem_col.find_one({"station_id": station_id, "element_id": element_id})
            if not existing_sem:
                await sem_col.insert_one({
                    "station_id":  station_id,
                    "element_id":  element_id,
                    "wes_number":  wes_number,
                    "created_at":  datetime.utcnow()
                })


            # ── Upsert Video record ──
            videos = get_videos_collection()
            video_doc = {
                "filename":               file.filename,
                "wes_number":             wes_number,
                "description":            wes_description or f"Process video for {wes_number}",
                "element_id":             element_id,
                "station_id":             station_id,
                "video_path":             f"/uploads/{file.filename}",
                "vtt_path":               f"/uploads/{os.path.splitext(file.filename)[0]}.vtt",
                "transcript":             transcript,
                "transcript_translations": transcript_translations,
                "detected_language":      detected_language,
                "uploaded_by":            current_user["user_id"],
                "uploaded_at":            datetime.utcnow(),
                "review_status":          "pending",
                "is_corrected":           False
            }
            existing_video = await videos.find_one({"wes_number": wes_number})
            if existing_video:
                # Update in place and reuse the existing _id
                video_id = str(existing_video["_id"])
                await videos.update_one({"_id": existing_video["_id"]}, {"$set": video_doc})
                # Clear old steps so they're replaced cleanly
                video_steps_col_ref = get_video_steps_collection()
                await video_steps_col_ref.delete_many({"video_id": existing_video["_id"]})
                logger.info(f"🔄 Updating existing video record for WES {wes_number}")
            else:
                video_result = await videos.insert_one(video_doc)
                video_id = str(video_result.inserted_id)
                logger.info(f"➕ Created new video record for WES {wes_number}")

            
            video_steps = get_video_steps_collection()
            step_responses = []
            
            # ==================== PHASE 1: PRE-TRANSLATE EACH STEP ====================
            logger.info(f"🔄 Starting batch translation of {len(steps)} steps...")
            
            for idx, step in enumerate(steps):
                logger.info(f"Translating step {idx + 1}/{len(steps)}...")
                
                # Translate what, how, why for this step
                step_translations = await batch_translate_step(step, detected_language)
                
                # Validate translations are not empty
                if not step_translations['what'] or not any(step_translations['what'].values()):
                    logger.warning(f"Step {idx + 1} has empty 'what' translations, using fallback")
                    step_translations['what'] = {
                        lang: (step.get('what') or f"Step {step.get('number', idx+1)}") 
                        for lang in SUPPORTED_LANGUAGES
                    }
                
                if not step_translations['how'] or not any(step_translations['how'].values()):
                    logger.warning(f"Step {idx + 1} has empty 'how' translations, using fallback")
                    step_translations['how'] = {
                        lang: (step.get('how') or step.get('text') or f"Process step {step.get('number', idx+1)}")
                        for lang in SUPPORTED_LANGUAGES
                    }
                
                if not step_translations['why'] or not any(step_translations['why'].values()):
                    logger.warning(f"Step {idx + 1} has empty 'why' translations, using fallback")
                    step_translations['why'] = {
                        lang: "Ensures correct assembly process and component functionality"
                        for lang in SUPPORTED_LANGUAGES
                    }
                
                segment_filename = f"{os.path.splitext(file.filename)[0]}_step_{step['number']}.mp4"
                segment_path = os.path.join(uploads_dir, segment_filename)
                trim_video_segment(perm_video_path, segment_path, step["start_time"], step["end_time"])
                
                thumbnail_filename = f"{os.path.splitext(file.filename)[0]}_step_{step['number']}_thumb.jpg"
                thumbnail_path = os.path.join(uploads_dir, thumbnail_filename)
                thumb_time = step["start_time"] + (step["end_time"] - step["start_time"]) / 2
                generate_thumbnail(perm_video_path, thumbnail_path, thumb_time)
                
                # NEW: Store translated versions in database
                step_doc = {
                    "video_id": ObjectId(video_id),
                    "step_number": step["number"],
                    "start_time": step["start_time"],
                    "end_time": step["end_time"],
                    "what": step_translations['what'],  # Dict with all languages
                    "how": step_translations['how'],    # Dict with all languages
                    "why": step_translations['why'],    # Dict with all languages
                    "title": step["title"],
                    "segment_video_path": f"/uploads/{segment_filename}",
                    "thumbnail_path": f"/uploads/{thumbnail_filename}"
                }
                
                step_result = await video_steps.insert_one(step_doc)
                
                step_responses.append(Step(
                    number=step["number"],
                    start_time=step["start_time"],
                    end_time=step["end_time"],
                    text=step["text"],
                    title=step["title"],
                    segment_video_path=f"/uploads/{segment_filename}",
                    thumbnail_path=f"/uploads/{thumbnail_filename}"
                ))
                
                logger.info(f"✅ Step {idx + 1} translated and saved")
            
            logger.info(f"✅ Video processed with WES number {wes_number}: {file.filename} ({len(steps)} steps in {detected_language})")
            
            return ProcessingResult(
                video_path=f"/uploads/{file.filename}",
                vtt_path=f"/uploads/{os.path.splitext(file.filename)[0]}.vtt",
                steps=step_responses,
                transcript=transcript,
                video_id=video_id,
                detected_language=detected_language
            )
    
    except Exception as e:
        logger.error(f"Error processing video: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Processing failed: {str(e)}")

@app.put("/videos/{video_id}/update-steps")
async def update_video_steps(
    video_id: str,
    request: UpdateStepsRequest,
    current_user: dict = Depends(get_current_user)
):
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can update layout")
        
    video_steps = get_video_steps_collection()
    
    kept_step_ids = []
    for step_item in request.steps:
        if step_item.id:  # existing step
            kept_step_ids.append(ObjectId(step_item.id))
            await video_steps.update_one(
                {"_id": ObjectId(step_item.id), "video_id": ObjectId(video_id)},
                {"$set": {"step_number": step_item.step_number}}
            )
            
    # Delete removed steps
    if kept_step_ids:
        await video_steps.delete_many({
            "video_id": ObjectId(video_id),
            "_id": {"$nin": kept_step_ids}
        })
    else:
        await video_steps.delete_many({"video_id": ObjectId(video_id)})
        
    return {"message": "Steps updated successfully"}


@app.post("/videos/{video_id}/add-custom-step")
async def add_custom_step(
    video_id: str,
    file: UploadFile = File(...),
    step_number: int = Form(...),
    icons: str = Form("[]"),
    current_user: dict = Depends(get_current_user)
):
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can add steps")
        
    videos = get_videos_collection()
    video = await videos.find_one({"_id": ObjectId(video_id)})
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")
        
    detected_language = video.get("detected_language", "en")
    import json
    
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = os.path.join(temp_dir, "segment.mp4")
            audio_path = os.path.join(temp_dir, "segment.wav")
            
            with open(video_path, "wb") as f:
                content = await file.read()
                f.write(content)
                
            extract_audio(video_path, audio_path)
            result = transcribe_audio(audio_path)
            transcript = result["text"]
            segments = result.get("segments", [])
            step_language = result.get("language", "en")
            
            single_step = {
                "number": step_number,
                "start_time": 0.0,
                "end_time": segments[-1]["end"] if segments else 0.0,
                "text": transcript,
                "title": f"Step {step_number}",
                "what": f"Step {step_number}",
                "how": transcript,
                "why": "Ensures correct assembly"
            }
            
            step_translations = await batch_translate_step(single_step, step_language)
            
            if not step_translations['what'] or not any(step_translations['what'].values()):
                step_translations['what'] = {lang: single_step['what'] for lang in SUPPORTED_LANGUAGES}
            if not step_translations['how'] or not any(step_translations['how'].values()):
                step_translations['how'] = {lang: single_step['how'] for lang in SUPPORTED_LANGUAGES}
            if not step_translations['why'] or not any(step_translations['why'].values()):
                step_translations['why'] = {lang: single_step['why'] for lang in SUPPORTED_LANGUAGES}
            
            uploads_dir = "../frontend/uploads"
            os.makedirs(uploads_dir, exist_ok=True)
            
            segment_filename = f"custom_step_{uuid.uuid4().hex}_{file.filename}"
            segment_path = os.path.join(uploads_dir, segment_filename)
            shutil.copy(video_path, segment_path)
            
            thumbnail_filename = f"custom_step_{uuid.uuid4().hex}_thumb.jpg"
            thumbnail_path = os.path.join(uploads_dir, thumbnail_filename)
            
            # Use generate_thumbnail correctly
            generate_thumbnail(segment_path, thumbnail_path, single_step["end_time"]/2)
            
            icons_list = json.loads(icons)
            
            step_doc = {
                "video_id": ObjectId(video_id),
                "step_number": step_number,
                "start_time": single_step["start_time"],
                "end_time": single_step["end_time"],
                "what": step_translations['what'],
                "how": step_translations['how'],
                "why": step_translations['why'],
                "title": single_step["title"],
                "segment_video_path": f"/uploads/{segment_filename}",
                "thumbnail_path": f"/uploads/{thumbnail_filename}",
                "icons": icons_list
            }
            
            video_steps = get_video_steps_collection()
            step_result = await video_steps.insert_one(step_doc)
            
            new_step = {
                "_id": str(step_result.inserted_id),
                "step_number": step_number,
                "what_translations": step_doc["what"],
                "how_translations": step_doc["how"],
                "why_translations": step_doc["why"],
                "segment_video_path": step_doc["segment_video_path"],
                "thumbnail_path": step_doc["thumbnail_path"],
                "icons": icons_list
            }
            return new_step
            
    except Exception as e:
        logger.error(f"Error processing custom step: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

# ==================== STEP EDITING (CREATOR ONLY) ====================
@app.put("/steps/{step_id}/edit", response_model=StepEditResponse)
async def edit_step(step_id: str, edit_data: StepEdit, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can edit steps")
    
    video_steps = get_video_steps_collection()
    edit_logs = get_edit_logs_collection()
    
    step = await video_steps.find_one({"_id": ObjectId(step_id)})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    
    changes = {}
    if step.get("what") != edit_data.what:
        changes["what"] = {"old": step.get("what"), "new": edit_data.what}
    if step.get("how") != edit_data.how:
        changes["how"] = {"old": step.get("how"), "new": edit_data.how}
    if step.get("why") != edit_data.why:
        changes["why"] = {"old": step.get("why"), "new": edit_data.why}
    
    if changes:
        await edit_logs.insert_one({
            "step_id": ObjectId(step_id),
            "edited_by": current_user["user_id"],
            "editor_name": current_user["username"],
            "edited_at": datetime.utcnow(),
            "changes": changes
        })
        logger.info(f"Step {step_id} edited by {current_user['username']}")
    
    await video_steps.update_one(
        {"_id": ObjectId(step_id)},
        {"$set": {
            "what": edit_data.what,
            "how": edit_data.how,
            "why": edit_data.why
        }}
    )

    # 🚩 SOFT-CLEAR FEEDBACK LOOP: 
    # Mark comments as addressed instead of deleting them to preserve history
    comments_col = get_comments_collection()
    await comments_col.update_many(
        {"step_id": ObjectId(step_id)},
        {"$set": {"addressed": True}}
    )

    # Also update the video meta to mark it as 'pending' (back in the loop) and 'corrected'
    videos_col = get_videos_collection()
    await videos_col.update_one(
        {"_id": step["video_id"]},
        {"$set": {"review_status": "pending", "is_corrected": True}}
    )
    
    return StepEditResponse(
        step_id=step_id,
        what=edit_data.what,
        how=edit_data.how,
        why=edit_data.why
    )


@app.put("/steps/{step_id}/icons")
async def update_step_icons(step_id: str, payload: dict, current_user: dict = Depends(get_current_user)):
    """Save the creator-selected icons for a step (e.g. ['safety', 'quality'])."""
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can update step icons")
    video_steps = get_video_steps_collection()
    icons = payload.get("icons", [])
    if not isinstance(icons, list):
        raise HTTPException(status_code=400, detail="icons must be a list")
    await video_steps.update_one(
        {"_id": ObjectId(step_id)},
        {"$set": {"icons": icons}}
    )
    return {"step_id": step_id, "icons": icons}



@app.get("/steps/{step_id}/edit-logs", response_model=List[EditLogResponse])
async def get_edit_logs(step_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can view edit logs")
    
    edit_logs = get_edit_logs_collection()
    logs = await edit_logs.find({"step_id": ObjectId(step_id)}).sort("edited_at", -1).to_list(100)
    
    return [EditLogResponse(
        id=str(log["_id"]),
        step_id=step_id,
        edited_by=log["edited_by"],
        editor_name=log["editor_name"],
        edited_at=log["edited_at"].isoformat(),
        changes=log["changes"]
    ) for log in logs]

# ==================== COMMENTS & FLAGS (APPROVER) ====================
@app.post("/steps/{step_id}/comments", response_model=CommentResponse)
async def add_comment(step_id: str, comment_data: CommentCreate, current_user: dict = Depends(get_current_user)):
    if current_user["role"] not in ["approver", "auditor"]:
        raise HTTPException(status_code=403, detail="Only approvers and auditors can add comments")
    
    comments = get_comments_collection()
    comment_doc = {
        "step_id": ObjectId(step_id),
        "approver_id": current_user["user_id"],
        "approver_name": current_user["username"],
        "comment": comment_data.comment,
        "is_flagged": comment_data.is_flagged,
        "addressed": False,
        "created_at": datetime.utcnow()
    }
    
    result = await comments.insert_one(comment_doc)
    logger.info(f"Comment added by {current_user['username']} on step {step_id}")

    # Update the video status to 'flagged' and reset 'is_corrected'
    video_steps = get_video_steps_collection()
    step = await video_steps.find_one({"_id": ObjectId(step_id)})
    if step:
        videos_col = get_videos_collection()
        await videos_col.update_one(
            {"_id": step["video_id"]},
            {"$set": {"review_status": "flagged", "is_corrected": False}}
        )
    
    return CommentResponse(
        id=str(result.inserted_id),
        step_id=step_id,
        approver_id=current_user["user_id"],
        approver_name=current_user["username"],
        comment=comment_data.comment,
        is_flagged=comment_data.is_flagged,
        created_at=datetime.utcnow().isoformat()
    )

@app.get("/steps/{step_id}/comments", response_model=List[CommentResponse])
async def get_comments(step_id: str, current_user: dict = Depends(get_current_user)):
    comments = get_comments_collection()
    comment_list = await comments.find({"step_id": ObjectId(step_id)}).sort("created_at", -1).to_list(100)
    
    return [CommentResponse(
        id=str(c["_id"]),
        step_id=step_id,
        approver_id=c["approver_id"],
        approver_name=c["approver_name"],
        comment=c["comment"],
        is_flagged=c["is_flagged"],
        addressed=c.get("addressed", False),
        created_at=c["created_at"].isoformat()
    ) for c in comment_list]

@app.delete("/comments/{comment_id}")
async def delete_comment(comment_id: str, current_user: dict = Depends(get_current_user)):
    comments = get_comments_collection()
    comment = await comments.find_one({"_id": ObjectId(comment_id)})
    
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    
    if current_user["role"] != "creator" and comment["approver_id"] != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="Not authorized to delete this comment")
    
    await comments.delete_one({"_id": ObjectId(comment_id)})
    logger.info(f"Comment {comment_id} deleted by {current_user['username']}")
    
    return {"message": "Comment deleted successfully"}

@app.get("/videos/pending")
async def get_pending_approvals(current_user: dict = Depends(get_current_user)):
    if current_user["role"] not in ["approver", "auditor"]:
        raise HTTPException(status_code=403, detail="Not authorized")
        
    videos_col = get_videos_collection()
    stations_col = get_stations_collection()
    
    # Fetch all 'pending' videos
    pending_videos = await videos_col.find({"review_status": "pending"}).to_list(1000)
    
    new_wes = []
    corrected_wes = []
    
    for vid in pending_videos:
        # Get station info
        stn = None
        if vid.get("station_id"):
            try:
                stn = await stations_col.find_one({"_id": ObjectId(vid["station_id"])})
            except:
                pass
        
        uploaded_at = vid.get("uploaded_at")
        if isinstance(uploaded_at, datetime):
            uploaded_at_str = uploaded_at.isoformat()
        else:
            uploaded_at_str = str(uploaded_at) if uploaded_at else "Unknown"

        item = {
            "id": str(vid["_id"]),
            "wes_number": vid.get("wes_number", "N/A"),
            "description": vid.get("description", ""),
            "station_number": stn.get("station_number", "N/A") if stn else "N/A",
            "uploaded_at": uploaded_at_str
        }
        
        if vid.get("is_corrected"):
            corrected_wes.append(item)
        else:
            new_wes.append(item)
            
    return {
        "new": new_wes,
        "corrected": corrected_wes
    }

@app.post("/videos/{video_id}/approve")
async def approve_video(video_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] not in ["approver", "auditor"]:
        raise HTTPException(status_code=403, detail="Not authorized")
        
    videos_col = get_videos_collection()
    await videos_col.update_one(
        {"_id": ObjectId(video_id)},
        {"$set": {"review_status": "approved"}}
    )
    logger.info(f"Video {video_id} approved by {current_user['username']}")
    return {"message": "Video approved successfully"}

@app.get("/videos/{video_id}/history")
async def get_video_history(video_id: str, current_user: dict = Depends(get_current_user)):
    steps_col = get_video_steps_collection()
    steps = await steps_col.find({"video_id": ObjectId(video_id)}).to_list(100)
    step_ids = [s["_id"] for s in steps]
    
    edit_logs_col = get_edit_logs_collection()
    edit_logs = await edit_logs_col.find({"step_id": {"$in": step_ids}}).sort("edited_at", -1).to_list(200)
    
    comments_col = get_comments_collection()
    comments = await comments_col.find({"step_id": {"$in": step_ids}}).sort("created_at", -1).to_list(200)
    
    history = []
    for log in edit_logs:
        edited_at = log.get("edited_at")
        if isinstance(edited_at, datetime):
            ts = edited_at.isoformat()
        else:
            ts = str(edited_at) if edited_at else ""

        history.append({
            "type": "edit",
            "timestamp": ts,
            "user": log.get("editor_name", "Unknown"),
            "details": log.get("changes", {}),
            "step_id": str(log.get("step_id", ""))
        })
    for c in comments:
        created_at = c.get("created_at")
        if isinstance(created_at, datetime):
            ts = created_at.isoformat()
        else:
            ts = str(created_at) if created_at else ""

        history.append({
            "type": "comment",
            "timestamp": ts,
            "user": c.get("approver_name", "Unknown"),
            "details": c.get("comment", ""),
            "is_flagged": c.get("is_flagged", False),
            "addressed": c.get("addressed", False),
            "step_id": str(c.get("step_id", ""))
        })
        
    # Sort by timestamp, handle potential None/str issues
    history.sort(key=lambda x: x["timestamp"] or "", reverse=True)
    return history

@app.get("/videos/flagged")
async def get_flagged_videos(current_user: dict = Depends(get_current_user)):
    """Returns a list of WES records that have comments or flags."""
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can access corrections")
        
    try:
        comments_col = get_comments_collection()
        video_steps_col = get_video_steps_collection()
        videos_col = get_videos_collection()
        stations_col = get_stations_collection()
        
        # 1. Get all active (not addressed) comments
        all_comments = await comments_col.find({"addressed": {"$ne": True}}).to_list(2000)
        
        # Extract unique step IDs
        raw_step_ids = []
        for c in all_comments:
            sid = c.get("step_id")
            if sid:
                raw_step_ids.append(sid)
        
        step_ids = list(set(raw_step_ids))
        if not step_ids:
            return []
            
        # 2. Get video_ids for those steps
        oid_step_ids = []
        for sid in step_ids:
            if isinstance(sid, str):
                try:
                    oid_step_ids.append(ObjectId(sid))
                except:
                    pass
            else:
                oid_step_ids.append(sid)

        steps = await video_steps_col.find({"_id": {"$in": oid_step_ids}}).to_list(1000)
        
        raw_video_ids = []
        for s in steps:
            vid = s.get("video_id")
            if vid:
                raw_video_ids.append(vid)
                
        video_ids = list(set(raw_video_ids))
        if not video_ids:
            return []
            
        # Ensure video_ids are ObjectIds
        oid_video_ids = []
        for vid in video_ids:
            if isinstance(vid, str):
                try:
                    oid_video_ids.append(ObjectId(vid))
                except:
                    pass
            else:
                oid_video_ids.append(vid)

        # 3. Get video details
        flagged_videos = await videos_col.find({"_id": {"$in": oid_video_ids}}).to_list(1000)
        
        results = []
        for vid in flagged_videos:
            # Fetch station info for numbering
            st_id = vid.get("station_id")
            st_num = "N/A"
            if st_id:
                try:
                    station = await stations_col.find_one({"_id": ObjectId(st_id)})
                    if station:
                        st_num = station.get("station_number", "Unknown")
                except:
                    pass

            # Safely handle uploaded_at
            uploaded_at_val = ""
            if vid.get("uploaded_at"):
                if hasattr(vid["uploaded_at"], "isoformat"):
                    uploaded_at_val = vid["uploaded_at"].isoformat()
                else:
                    uploaded_at_val = str(vid["uploaded_at"])

            results.append({
                "id": str(vid["_id"]),
                "wes_number": vid.get("wes_number", "Unknown"),
                "station_number": st_num,
                "description": vid.get("description", ""),
                "uploaded_at": uploaded_at_val
            })
            
        return results
    except Exception as e:
        logger.error(f"Error in get_flagged_videos: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        logger.error(f"Error in get_flagged_videos: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/videos/{video_id}/all-comments", response_model=List[CommentResponse])
async def get_all_video_comments(video_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can view all comments")
    
    video_steps = get_video_steps_collection()
    comments_col = get_comments_collection()
    
    steps = await video_steps.find({"video_id": ObjectId(video_id)}).to_list(1000)
    step_ids = [step["_id"] for step in steps]
    
    all_comments = await comments_col.find({"step_id": {"$in": step_ids}}).sort("created_at", -1).to_list(1000)
    
    return [CommentResponse(
        id=str(c["_id"]),
        step_id=str(c["step_id"]),
        approver_id=c["approver_id"],
        approver_name=c["approver_name"],
        comment=c["comment"],
        is_flagged=c["is_flagged"],
        created_at=c["created_at"].isoformat()
    ) for c in all_comments]

# ==================== PROGRESS TRACKING (USER) ====================
@app.post("/progress/update")
async def update_progress(progress_data: ProgressUpdate, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "user":
        return {"message": "Progress tracking only for users"}
    
    user_progress = get_user_progress_collection()
    video_steps = get_video_steps_collection()
    
    step = await video_steps.find_one({"_id": ObjectId(progress_data.step_id)})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    
    video_id = step["video_id"]
    
    await user_progress.update_one(
        {
            "user_id": current_user["user_id"],
            "step_id": ObjectId(progress_data.step_id)
        },
        {
            "$set": {
                "video_id": video_id,
                "watch_time": progress_data.watch_time,
                "last_watched": datetime.utcnow()
            }
        },
        upsert=True
    )
    
    return {"message": "Progress updated"}

@app.get("/progress/video/{video_id}", response_model=ProgressResponse)
async def get_video_progress(video_id: str, current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "user":
        raise HTTPException(status_code=403, detail="Progress tracking only for users")
    
    user_progress_col = get_user_progress_collection()
    video_steps = get_video_steps_collection()
    
    all_steps = await video_steps.find({"video_id": ObjectId(video_id)}).to_list(1000)
    total_steps = len(all_steps)
    
    if total_steps == 0:
        return ProgressResponse(
            video_id=video_id,
            completion_percentage=0.0,
            total_steps=0,
            completed_steps=0
        )
    
    completed_count = 0
    
    for step in all_steps:
        progress = await user_progress_col.find_one({
            "user_id": current_user["user_id"],
            "step_id": step["_id"]
        })
        
        if progress:
            step_duration = step["end_time"] - step["start_time"]
            watch_percentage = (progress["watch_time"] / step_duration) * 100 if step_duration > 0 else 0
            
            if watch_percentage >= 100:
                completed_count += 1
    
    completion_percentage = (completed_count / total_steps) * 100
    
    return ProgressResponse(
        video_id=video_id,
        completion_percentage=round(completion_percentage, 2),
        total_steps=total_steps,
        completed_steps=completed_count
    )

# ==================== VIDEO & STEPS MANAGEMENT ====================
@app.get("/videos/list")
async def list_videos(current_user: dict = Depends(get_current_user)):
    videos = get_videos_collection()
    video_steps = get_video_steps_collection()
    
    all_videos = await videos.find().sort("uploaded_at", -1).to_list(100)
    result = []
    
    for video in all_videos:
        steps = await video_steps.find({"video_id": video["_id"]}).to_list(1000)
        result.append({
            "id": str(video["_id"]),
            "wes_number": video.get("wes_number", ""),
            "filename": video["filename"],
            "video_path": video["video_path"],
            "uploaded_at": video["uploaded_at"].isoformat(),
            "step_count": len(steps),
            "detected_language": video.get("detected_language", "en")
        })
    
    return result

@app.get("/videos/{video_id}/steps")
async def get_video_steps_list(video_id: str, current_user: dict = Depends(get_current_user)):
    video_steps = get_video_steps_collection()
    steps = await video_steps.find({"video_id": ObjectId(video_id)}).sort("step_number", 1).to_list(1000)
    return [serialize_doc(step) for step in steps]

@app.get("/videos/{video_id}/transcript")
async def get_video_transcript(video_id: str, current_user: dict = Depends(get_current_user)):
    videos = get_videos_collection()
    video = await videos.find_one({"_id": ObjectId(video_id)})
    
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")
    
    return {
        "transcript": video.get("transcript", ""),
        "video_id": str(video["_id"]),
        "filename": video.get("filename", ""),
        "detected_language": video.get("detected_language", "en"),
        "translations": video.get("transcript_translations", {})  # NEW: Return all translations
    }

@app.get("/videos/{video_id}/full")
async def get_video_full(video_id: str, current_user: dict = Depends(get_current_user)):
    """Return everything needed to re-populate the creator form for an existing WES."""
    videos_col = get_videos_collection()
    video_steps_col = get_video_steps_collection()
    elements_col = get_elements_collection()
    stations_col = get_stations_collection()

    video = None
    # ── Try 1: lookup by video _id ──
    try:
        video = await videos_col.find_one({"_id": ObjectId(video_id)})
    except Exception:
        pass

    # ── Try 2: the id might actually be an element_id (seeded SEM chain data) ──
    if not video:
        try:
            video = await videos_col.find_one({"element_id": video_id})
        except Exception:
            pass

    # ── Try 3: id could be a wes_number string ──
    if not video:
        video = await videos_col.find_one({"wes_number": video_id})

    if not video:
        raise HTTPException(status_code=404, detail=f"Video not found for id={video_id}")

    # Fetch associated element (for form metadata)
    elem = None
    if video.get("element_id"):
        try:
            elem = await elements_col.find_one({"_id": ObjectId(video["element_id"])})
        except Exception:
            pass

    # Fetch station info
    station = None
    station_id = video.get("station_id") or (elem.get("station_id") if elem else None)
    if station_id:
        try:
            station = await stations_col.find_one({"_id": ObjectId(station_id)})
        except Exception:
            pass

    # Fetch steps (try by real video ObjectId)
    real_vid_oid = video["_id"]
    steps = await video_steps_col.find({"video_id": real_vid_oid}).sort("step_number", 1).to_list(1000)

    return {
        "id":           str(video["_id"]),
        "wes_number":   video.get("wes_number", ""),
        "description":  video.get("description", elem.get("description", "") if elem else ""),
        "station_id":   station_id or "",
        "station_number": station.get("station_number", "") if station else "",
        "station_name": station.get("station_name", "") if station else "",
        "qps_id":       video.get("qps_id", ""),
        "gspas_id":     elem.get("gspas_id", "") if elem else "",
        "department":   elem.get("department", "") if elem else "",
        "area":         elem.get("area", "") if elem else "",
        "model":        elem.get("model", "") if elem else "",
        "spec":         elem.get("spec", "") if elem else "",
        "tool":         elem.get("tool", "") if elem else "",
        "attachment":   elem.get("attachment", "") if elem else "",
        "nom":          elem.get("nom", "") if elem else "",
        "var_field":    elem.get("var_field", "") if elem else "",
        "care_point":   elem.get("care_point", "") if elem else "",
        "video_path":   video.get("video_path", ""),
        "vtt_path":     video.get("vtt_path", ""),
        "transcript":   video.get("transcript", ""),
        "transcript_translations": video.get("transcript_translations", {}),
        "detected_language": video.get("detected_language", "en"),
        "uploaded_at":  video["uploaded_at"].isoformat() if video.get("uploaded_at") else "",
        "steps":        [serialize_doc(s) for s in steps],
    }


@app.get("/videos/{video_id}")
async def get_video_details(video_id: str, current_user: dict = Depends(get_current_user)):
    videos = get_videos_collection()
    video_steps = get_video_steps_collection()
    
    video = await videos.find_one({"_id": ObjectId(video_id)})
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")
    
    steps = await video_steps.find({"video_id": ObjectId(video_id)}).sort("step_number", 1).to_list(1000)
    
    return {
        "id": str(video["_id"]),
        "wes_number": video.get("wes_number", ""),
        "filename": video["filename"],
        "video_path": video["video_path"],
        "vtt_path": video["vtt_path"],
        "transcript": video["transcript"],
        "uploaded_at": video["uploaded_at"].isoformat(),
        "detected_language": video.get("detected_language", "en"),
        "steps": [serialize_doc(step) for step in steps]
    }

# ==================== TRANSLATION & Q&A ====================
@app.post("/translate", response_model=TranslateResponse)
async def translate_text(request: TranslateRequest):
    try:
        logger.info(f"Translating to {request.target_language}")
        translator = GoogleTranslator(source='auto', target=request.target_language)
        translated = translator.translate(request.text)
        return TranslateResponse(translated_text=translated)
    except Exception as e:
        logger.error(f"Translation error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Translation failed: {str(e)}")

@app.post("/ask-question", response_model=QAResponse)
async def ask_question(request: QARequest):
    try:
        logger.info("Received Q&A request")
        groq_api_key = os.getenv("GROQ_API_KEY")
        if not groq_api_key:
            raise HTTPException(status_code=500, detail="GROQ_API_KEY not found")
        
        llm = ChatGroq(groq_api_key=groq_api_key, model_name="llama-3.3-70b-versatile")
        text_splitter = CharacterTextSplitter(separator="\n", chunk_size=1000, chunk_overlap=200, length_function=len)
        texts = text_splitter.split_text(request.transcript)
        embeddings = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
        vectorstore = FAISS.from_texts(texts, embeddings)
        retriever = vectorstore.as_retriever()
        
        qa_template = """Answer the question based only on the following context:
{context}

Question: {question}
"""
        prompt = ChatPromptTemplate.from_template(qa_template)
        rag_chain = (
            {"context": retriever, "question": RunnablePassthrough()}
            | prompt
            | llm
            | StrOutputParser()
        )
        
        answer = rag_chain.invoke(request.question)
        logger.info("Q&A completed successfully")
        
        return QAResponse(answer=answer)
    
    except Exception as e:
        logger.error(f"Error in Q&A: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Q&A failed: {str(e)}")

# ==================== WES NUMBER MANAGEMENT ====================

@app.put("/videos/{video_id}/wes-number", response_model=WESNumberResponse)
async def update_wes_number(
    video_id: str, 
    wes_data: WESNumberUpdate, 
    current_user: dict = Depends(get_current_user)
):
    """Update WES number for a video (Creator only)"""
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can edit WES numbers")
    
    videos = get_videos_collection()
    
    # Check if video exists
    video = await videos.find_one({"_id": ObjectId(video_id)})
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")
    
    # Check if WES number already exists (for another video)
    existing = await videos.find_one({"wes_number": wes_data.wes_number})
    if existing and str(existing["_id"]) != video_id:
        raise HTTPException(status_code=400, detail=f"WES number '{wes_data.wes_number}' is already in use")
    
    # Update WES number
    await videos.update_one(
        {"_id": ObjectId(video_id)},
        {"$set": {"wes_number": wes_data.wes_number}}
    )
    
    logger.info(f"WES number updated: {video_id} -> {wes_data.wes_number}")
    
    return WESNumberResponse(
        video_id=video_id,
        wes_number=wes_data.wes_number,
        message="WES number updated successfully"
    )

@app.get("/videos/by-wes/{wes_number}", response_model=VideoByWESResponse)
async def get_video_by_wes(wes_number: str, current_user: dict = Depends(get_current_user)):
    """Retrieve video and all its data by WES number"""
    videos = get_videos_collection()
    video_steps = get_video_steps_collection()
    
    # Find video by WES number
    video = await videos.find_one({"wes_number": wes_number})
    if not video:
        raise HTTPException(status_code=404, detail=f"Video with WES number '{wes_number}' not found")
    
    # Get all steps for this video
    steps = await video_steps.find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
    
    logger.info(f"Retrieved video by WES number: {wes_number}")
    
    return VideoByWESResponse(
        id=str(video["_id"]),
        wes_number=video.get("wes_number", ""),
        filename=video["filename"],
        video_path=video["video_path"],
        vtt_path=video["vtt_path"],
        transcript=video["transcript"],
        detected_language=video.get("detected_language", "en"),
        uploaded_at=video["uploaded_at"].isoformat(),
        steps=[serialize_doc(step) for step in steps]
    )

@app.get("/videos/{video_id}/export")
async def export_video_data(video_id: str, current_user: dict = Depends(get_current_user)):
    """Export complete video data as JSON for backup/restore"""
    videos = get_videos_collection()
    video_steps = get_video_steps_collection()
    comments_col = get_comments_collection()
    edit_logs = get_edit_logs_collection()
    
    # Get video
    video = await videos.find_one({"_id": ObjectId(video_id)})
    if not video:
        raise HTTPException(status_code=404, detail="Video not found")
    
    # Get all related data
    steps = await video_steps.find({"video_id": video["_id"]}).sort("step_number", 1).to_list(1000)
    step_ids = [step["_id"] for step in steps]
    comments = await comments_col.find({"step_id": {"$in": step_ids}}).to_list(1000) if step_ids else []
    logs = await edit_logs.find({"step_id": {"$in": step_ids}}).to_list(1000) if step_ids else []
    
    # Create export package
    export_data = {
        "wes_number": video.get("wes_number", ""),
        "video": serialize_doc(video),
        "steps": [serialize_doc(step) for step in steps],
        "comments": [serialize_doc(comment) for comment in comments],
        "edit_logs": [serialize_doc(log) for log in logs],
        "export_date": datetime.utcnow().isoformat()
    }
    
    logger.info(f"Exported video data: {video.get('wes_number', video_id)}")
    
    return export_data


# ═══════════════════════════════════════════════════════════
#  ERP ROUTES
# ═══════════════════════════════════════════════════════════

@app.get("/erp/stations")
async def get_stations(current_user: dict = Depends(get_current_user)):
    stations_col = get_stations_collection()
    stations = await stations_col.find({"status": "Active"}).sort("station_number", 1).to_list(None)
    result = []
    for s in stations:
        result.append({
            "id":             str(s["_id"]),
            "station_number": s.get("station_number", ""),
            "station_name":   s.get("station_name", ""),
            "line":           s.get("line", ""),
            "area":           s.get("area", ""),
            "status":         s.get("status", "Active"),
        })
    return result


@app.get("/erp/stations/{station_id}/operators")
async def get_station_operators(station_id: str, current_user: dict = Depends(get_current_user)):
    operators_col = get_operators_collection()
    operators = await operators_col.find({"station_id": station_id}).sort("qps_id", 1).to_list(None)
    result = []
    for op in operators:
        result.append({
            "id":                  str(op["_id"]),
            "qps_id":              op.get("qps_id", ""),
            "name":                op.get("name", ""),
            "pno":                 op.get("pno", ""),
            "qualification_level": op.get("qualification_level", ""),
            "status":              op.get("status", "Active"),
        })
    return result


@app.get("/erp/operators/{operator_id}/wes")
async def get_operator_wes(operator_id: str, current_user: dict = Depends(get_current_user)):
    operators_col = get_operators_collection()
    try:
        op = await operators_col.find_one({"_id": ObjectId(operator_id)})
    except Exception:
        op = None

    if not op:
        raise HTTPException(status_code=404, detail="Operator not found")

    station_id    = op.get("station_id", "")
    elements_col  = get_elements_collection()
    videos_col    = get_videos_collection()
    sem_col       = get_station_element_map_collection()

    mappings    = await sem_col.find({"station_id": station_id}).to_list(None)
    element_ids = [m["element_id"] for m in mappings]

    result = []
    seen_video_ids = set()

    # ── Approach 1: SEM → element → video (for seeded/structured data) ──
    for elem_id in element_ids:
        video = await videos_col.find_one({"element_id": elem_id})
        if not video:
            continue
        vid_id = str(video["_id"])
        if vid_id in seen_video_ids:
            continue
        seen_video_ids.add(vid_id)

        try:
            elem = await elements_col.find_one({"_id": ObjectId(elem_id)})
        except Exception:
            elem = None

        result.append({
            "id":             vid_id,
            "wes_number":     video.get("wes_number",  elem.get("wes_number",  "") if elem else ""),
            "description":    video.get("description", elem.get("description", "") if elem else ""),
            "element_id":     elem_id,
            "gspas_number":   elem.get("gspas_id",   "") if elem else "",
            "department":     elem.get("department", "") if elem else "",
            "area":           elem.get("area",       "") if elem else "",
            "model":          elem.get("model",      "") if elem else "",
            "care_point":     elem.get("care_point", "") if elem else "",
            "station_number": op.get("station_number", ""),
        })

    # ── Approach 2: direct station_id lookup on videos (catches creator uploads) ──
    direct_videos = await videos_col.find({"station_id": station_id}).to_list(None)
    for video in direct_videos:
        vid_id = str(video["_id"])
        if vid_id in seen_video_ids:
            continue              # already included above
        seen_video_ids.add(vid_id)

        elem_id = video.get("element_id", "")
        elem = None
        if elem_id:
            try:
                elem = await elements_col.find_one({"_id": ObjectId(elem_id)})
            except Exception:
                pass

        result.append({
            "id":             vid_id,
            "wes_number":     video.get("wes_number",  elem.get("wes_number",  "") if elem else ""),
            "description":    video.get("description", elem.get("description", "") if elem else ""),
            "element_id":     elem_id,
            "gspas_number":   elem.get("gspas_id",   "") if elem else "",
            "department":     elem.get("department", "") if elem else "",
            "area":           elem.get("area",       "") if elem else "",
            "model":          elem.get("model",      "") if elem else "",
            "care_point":     elem.get("care_point", "") if elem else "",
            "station_number": op.get("station_number", ""),
        })

    return result


@app.get("/erp/wes/{wes_number}")
async def get_wes_by_number(wes_number: str, current_user: dict = Depends(get_current_user)):
    videos_col = get_videos_collection()
    video = await videos_col.find_one({"wes_number": wes_number})
    if not video:
        raise HTTPException(status_code=404, detail=f"WES {wes_number} not found")
    return {
        "id":          str(video["_id"]),
        "wes_number":  video.get("wes_number", ""),
        "description": video.get("description", ""),
    }



# ==================== ADMIN API ENDPOINTS ====================

def require_admin(current_user: dict = Depends(get_current_user)):
    if current_user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user

@app.get("/admin/overview")
async def admin_overview(current_user: dict = Depends(require_admin)):
    """Return system-wide statistics for the admin dashboard."""
    users_col    = get_users_collection()
    videos_col   = get_videos_collection()
    edit_col     = get_edit_logs_collection()
    comments_col = get_comments_collection()
    stations_col = get_stations_collection()

    total_users    = await users_col.count_documents({})
    total_videos   = await videos_col.count_documents({})
    total_edits    = await edit_col.count_documents({})
    total_comments = await comments_col.count_documents({})
    flagged_issues = await comments_col.count_documents({"is_flagged": True})
    total_stations = await stations_col.count_documents({})

    role_counts = {}
    for role in ["creator", "approver", "auditor", "user"]:
        role_counts[role] = await users_col.count_documents({"role": role})

    return {
        "total_users"    : total_users,
        "total_videos"   : total_videos,
        "total_edits"    : total_edits,
        "total_comments" : total_comments,
        "flagged_issues" : flagged_issues,
        "total_stations" : total_stations,
        "role_counts"    : role_counts
    }

@app.get("/admin/users")
async def admin_get_users(role: str, current_user: dict = Depends(require_admin)):
    """Return all users of a given role with per-user stats."""
    users_col    = get_users_collection()
    videos_col   = get_videos_collection()
    edit_col     = get_edit_logs_collection()
    comments_col = get_comments_collection()

    cursor = users_col.find({"role": role})
    users  = []
    async for u in cursor:
        users.append(serialize_doc(u))

    # Compute per-user stats
    stats = {}
    for u in users:
        uid = u["_id"]
        videos_count   = await videos_col.count_documents({"uploaded_by": u["username"]})
        edits_count    = await edit_col.count_documents({"edited_by": uid})
        comments_count = await comments_col.count_documents({"approver_id": uid})
        stats[uid] = {
            "videos"  : videos_count,
            "edits"   : edits_count,
            "comments": comments_count
        }

    # Remove password hash from response
    for u in users:
        u.pop("password_hash", None)

    return {"users": users, "stats": stats}

@app.get("/admin/user-activity/{user_id}")
async def admin_user_activity(user_id: str, current_user: dict = Depends(require_admin)):
    """Return full activity history of a specific user."""
    videos_col   = get_videos_collection()
    edit_col     = get_edit_logs_collection()
    comments_col = get_comments_collection()
    progress_col = get_user_progress_collection()
    users_col    = get_users_collection()

    # Get user info
    try:
        user = await users_col.find_one({"_id": ObjectId(user_id)})
    except Exception:
        user = None

    username = user["username"] if user else None

    # Edits by this user
    edits = []
    async for e in edit_col.find({"edited_by": user_id}).sort("edited_at", -1).limit(100):
        edits.append(serialize_doc(e))

    # Videos uploaded by this user
    videos = []
    if username:
        async for v in videos_col.find({"uploaded_by": username}).sort("uploaded_at", -1).limit(50):
            doc = serialize_doc(v)
            doc.pop("steps", None)  # Too large
            videos.append(doc)

    # Comments by this user
    comments = []
    async for c in comments_col.find({"approver_id": user_id}).sort("created_at", -1).limit(100):
        comments.append(serialize_doc(c))

    # Progress records for this user
    progress = []
    async for p in progress_col.find({"user_id": user_id}).sort("updated_at", -1).limit(50):
        progress.append(serialize_doc(p))

    return {
        "edits"   : edits,
        "videos"  : videos,
        "comments": comments,
        "progress": progress
    }

@app.get("/admin/edit-logs")
async def admin_edit_logs(limit: int = 100, current_user: dict = Depends(require_admin)):
    """Return system-wide edit logs."""
    edit_col = get_edit_logs_collection()
    logs = []
    async for log in edit_col.find({}).sort("edited_at", -1).limit(limit):
        logs.append(serialize_doc(log))
    return {"logs": logs, "total": len(logs)}

@app.get("/admin/all-videos")
async def admin_all_videos(current_user: dict = Depends(require_admin)):
    """Return all WES videos in the system."""
    videos_col = get_videos_collection()
    videos = []
    async for v in videos_col.find({}).sort("uploaded_at", -1).limit(200):
        doc = serialize_doc(v)
        doc.pop("steps", None)  # Too large for list view
        videos.append(doc)
    return {"videos": videos, "total": len(videos)}

# ==================== SERVE STATIC FILES ====================
@app.get("/auth.css")
async def serve_auth_css():
    return FileResponse(os.path.join(static_dir, "auth.css"), media_type="text/css")

@app.get("/style.css")
async def serve_style_css():
    return FileResponse(os.path.join(static_dir, "style.css"), media_type="text/css")

@app.get("/auth.js")
async def serve_auth_js():
    return FileResponse(os.path.join(static_dir, "auth.js"), media_type="application/javascript")

@app.get("/creator.js")
async def serve_creator_js():
    return FileResponse(os.path.join(static_dir, "creator.js"), media_type="application/javascript")

@app.get("/approver.js")
async def serve_approver_js():
    return FileResponse(os.path.join(static_dir, "approver.js"), media_type="application/javascript")

@app.get("/auditor.js")
async def serve_auditor_js():
    return FileResponse(os.path.join(static_dir, "auditor.js"), media_type="application/javascript")

@app.get("/user.js")
async def serve_user_js():
    return FileResponse(os.path.join(static_dir, "user.js"), media_type="application/javascript")

@app.get("/script.js")
async def serve_script_js():
    return FileResponse(os.path.join(static_dir, "script.js"), media_type="application/javascript")

@app.get("/admin.js")
async def serve_admin_js():
    return FileResponse(os.path.join(static_dir, "admin.js"), media_type="application/javascript")

# ==================== HTML PAGES ====================
@app.get("/")
async def root():
    return FileResponse(os.path.join(static_dir, "login.html"))

@app.get("/login")
async def login_page():
    return FileResponse(os.path.join(static_dir, "login.html"))

@app.get("/register")
async def register_page():
    return FileResponse(os.path.join(static_dir, "register.html"))

@app.get("/creator")
async def creator_page():
    return FileResponse(os.path.join(static_dir, "creator.html"))

@app.get("/approver")
async def approver_page():
    return FileResponse(os.path.join(static_dir, "approver.html"))

@app.get("/auditor")
async def auditor_page():
    return FileResponse(os.path.join(static_dir, "auditor.html"))

@app.get("/user")
async def user_page():
    return FileResponse(os.path.join(static_dir, "user.html"))

@app.get("/admin")
async def admin_page():
    return FileResponse(os.path.join(static_dir, "admin.html"))

# ==================== RUN APPLICATION ====================
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8005)
