from fastapi import FastAPI, File, UploadFile, HTTPException, Depends, Header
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

# Import our new modules
from database import (
    init_db, get_users_collection, get_videos_collection,
    get_video_steps_collection, get_edit_logs_collection,
    get_comments_collection, get_user_progress_collection, serialize_doc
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
        r"C:\\Users\\Avina\\AppData\\Local\\Microsoft\\WinGet\\Packages\\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\\ffmpeg-8.0.1-full_build\\bin\\ffmpeg.exe",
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

# ==================== MULTILINGUAL STEP DETECTION ====================

class MultilingualStepDetector:
    """
    Advanced multilingual step detector for manufacturing videos.
    Supports: English, Spanish, Hindi, French, German, Slovak, Tamil, Telugu
    """

    def __init__(self):
        # Multilingual transition markers (strong boundaries)
        self.transitions_by_language = {
            'en': [r'^next[,.]?\\s', r'^now[,.]?\\s', r'^then[,.]?\\s', r'^after that[,.]?\\s', 
                   r'^finally[,.]?\\s', r'^first[,.]?\\s', r'^second[,.]?\\s', r'^moving on[,.]?\\s',
                   r'that was the (first|second|third|\\w+) (process|step)', r'completed?[,.]?\\s*(next|now)'],

            'es': [r'^siguiente[,.]?\\s', r'^ahora[,.]?\\s', r'^luego[,.]?\\s', r'^después[,.]?\\s',
                   r'^finalmente[,.]?\\s', r'^primero[,.]?\\s', r'^segundo[,.]?\\s',
                   r'ese fue el (primer|segundo|tercer) proceso', r'completado[,.]?\\s*siguiente'],

            'hi': [r'^अगला[,.]?\\s', r'^अब[,.]?\\s', r'^फिर[,.]?\\s', r'^उसके बाद[,.]?\\s',
                   r'^अंत में[,.]?\\s', r'^पहले[,.]?\\s', r'^दूसरे[,.]?\\s'],

            'fr': [r'^ensuite[,.]?\\s', r'^maintenant[,.]?\\s', r'^puis[,.]?\\s', r'^après[,.]?\\s',
                   r'^finalement[,.]?\\s', r'^premier[,.]?\\s', r'^deuxième[,.]?\\s',
                   r"c'était le (premier|deuxième|troisième) processus"],

            'de': [r'^nächste[,.]?\\s', r'^jetzt[,.]?\\s', r'^dann[,.]?\\s', r'^danach[,.]?\\s',
                   r'^schließlich[,.]?\\s', r'^erste[,.]?\\s', r'^zweite[,.]?\\s',
                   r'das war der (erste|zweite|dritte) prozess'],

            'sk': [r'^ďalej[,.]?\\s', r'^ďalší[,.]?\\s', r'^teraz[,.]?\\s', r'^potom[,.]?\\s', 
                   r'^nakoniec[,.]?\\s', r'^najprv[,.]?\\s', r'^za ďalšie[,.]?\\s',
                   r'to bol (prvý|druhý|tretí) proces', r'hotovo[,.]?\\s*ďalej'],

            'ta': [r'^அடுத்து[,.]?\\s', r'^இப்போது[,.]?\\s', r'^பின்னர்[,.]?\\s', r'^கடைசியாக[,.]?\\s',
                   r'^முதலில்[,.]?\\s', r'^இரண்டாவது[,.]?\\s'],

            'te': [r'^తరువాత[,.]?\\s', r'^ఇప్పుడు[,.]?\\s', r'^అప్పుడు[,.]?\\s', r'^చివరగా[,.]?\\s',
                   r'^మొదట[,.]?\\s', r'^రెండవది[,.]?\\s']
        }

        # Multilingual new object patterns
        self.object_patterns_by_language = {
            'en': [r'(next|now|then)[,.]?\\s*we take (the|this|a)', r'(next|now|then)[,.]?\\s*take (the|this|a)',
                   r'(next|now|then)[,.]?\\s*grab (the|this|a)', r'(next|now|then)[,.]?\\s*get (the|this|a)'],

            'es': [r'(siguiente|ahora|luego)[,.]?\\s*tomamos (el|la|un|una)', r'(siguiente|ahora|luego)[,.]?\\s*tomar (el|la|un|una)',
                   r'(siguiente|ahora|luego)[,.]?\\s*agarrar (el|la|un|una)'],

            'hi': [r'(अगला|अब|फिर)[,.]?\\s*हम लेते हैं', r'(अगला|अब|फिर)[,.]?\\s*लें'],

            'fr': [r'(ensuite|maintenant|puis)[,.]?\\s*nous prenons (le|la|un|une)', r'(ensuite|maintenant|puis)[,.]?\\s*prendre (le|la|un|une)',
                   r'(ensuite|maintenant|puis)[,.]?\\s*saisir (le|la|un|une)'],

            'de': [r'(nächste|jetzt|dann)[,.]?\\s*nehmen wir (den|die|das|ein|eine)', r'(nächste|jetzt|dann)[,.]?\\s*nehmen (den|die|das|ein|eine)'],

            'sk': [r'(ďalej|ďalší|teraz|potom)[,.]?\\s*vezmeme (si )?(ten|túto|toto)', r'(ďalej|ďalší|teraz|potom)[,.]?\\s*vziať (ten|túto|toto)',
                   r'(ďalej|ďalší|teraz|potom)[,.]?\\s*zoberte (si )?(ten|túto|toto)'],

            'ta': [r'(அடுத்து|இப்போது|பின்னர்)[,.]?\\s*நாம் எடுக்க', r'(அடுத்து|இப்போது|பின்னர்)[,.]?\\s*எடுக்கவும்'],

            'te': [r'(తరువాత|ఇప్పుడు|అప్పుడు)[,.]?\\s*మనం తీసుకుంటాము', r'(తరువాత|ఇప్పుడు|అప్పుడు)[,.]?\\s*తీసుకోండి']
        }

        # Multilingual action verbs
        self.action_verbs_by_language = {
            'en': {
                'install': ['install', 'insert', 'place', 'position', 'mount', 'put in', 'fit'],
                'adjust': ['adjust', 'align', 'set', 'orient', 'arrange'],
                'secure': ['tighten', 'fasten', 'secure', 'lock', 'clamp', 'attach', 'close'],
                'verify': ['check', 'inspect', 'verify', 'ensure', 'confirm', 'test', 'examine'],
                'remove': ['remove', 'detach', 'pull out', 'extract', 'disconnect', 'take off'],
                'apply': ['apply', 'spread', 'press', 'push', 'slide'],
                'prepare': ['take', 'grab', 'pick up', 'get', 'retrieve', 'select'],
                'clean': ['clean', 'wipe', 'clear', 'wash']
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
        text = re.sub(r'\\s*/\\s*', ' alebo ' if self.current_language == 'sk' else ' or ', text)
        text = re.sub(r'\\s+slash\\s+', ' alebo ' if self.current_language == 'sk' else ' or ', text, flags=re.IGNORECASE)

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

        text = re.sub(r'\\s+', ' ', text).strip()

        if text:
            text = text[0].upper() + text[1:]

        return text

    def _generate_what(self, text: str) -> str:
        """Generate WHAT in detected language"""
        text_lower = text.lower()

        action_verbs = self.action_verbs_by_language.get(self.current_language, self.action_verbs_by_language['en'])

        for category, verbs in action_verbs.items():
            for verb in verbs:
                pattern = rf'\\b{re.escape(verb)}\\b\\s+(?:the\\s+|this\\s+|a\\s+|si\\s+|ten\\s+|túto\\s+|toto\\s+)?([\\w\\s]+?)(?:\\.|,|\\s+and\\s+|\\s+in\\s+|\\s+to\\s+|\\s+into\\s+|\\s+a\\s+)'
                match = re.search(pattern, text_lower)

                if match:
                    obj = match.group(1).strip()
                    obj_words = obj.split()[:3]
                    obj_clean = ' '.join(obj_words)
                    return f"{verb.capitalize()} {obj_clean}"

        words = text.split()[:8]
        return ' '.join(words) if len(words) < 8 else ' '.join(words) + '...'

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
    detected_language: str  # NEW: return detected language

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

    ffmpeg_bin_dir = r"C:\\Users\\Avina\\AppData\\Local\\Microsoft\\WinGet\\Packages\\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\\ffmpeg-8.0.1-full_build\\bin"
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
        f.write("WEBVTT\\n\\n")
        for i, segment in enumerate(transcript_segments, 1):
            start = segment["start"]
            end = segment["end"]
            text = segment["text"].strip()
            start_str = f"{int(start//3600):02d}:{int((start%3600)//60):02d}:{start%60:.3f}"
            end_str = f"{int(end//3600):02d}:{int((end%3600)//60):02d}:{end%60:.3f}"
            f.write(f"{i}\\n")
            f.write(f"{start_str} --> {end_str}\\n")
            f.write(f"{text}\\n\\n")
    logger.info("VTT generation completed")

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

    if user_data.role not in ["creator", "approver", "user"]:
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

# ==================== VIDEO PROCESSING ====================

@app.post("/process-video", response_model=ProcessingResult)
async def process_video(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    if current_user["role"] != "creator":
        raise HTTPException(status_code=403, detail="Only creators can process videos")

    logger.info(f"Received video upload: {file.filename}")

    if not file.filename.endswith(('.mp4', '.avi', '.mov', '.mkv')):
        raise HTTPException(status_code=400, detail="Unsupported file type")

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

            # Use multilingual step detection
            steps = detect_steps(segments, detected_language)

            generate_vtt(segments, vtt_path)

            uploads_dir = "../frontend/uploads"
            os.makedirs(uploads_dir, exist_ok=True)

            perm_video_path = os.path.join(uploads_dir, file.filename)
            perm_vtt_path = os.path.join(uploads_dir, f"{os.path.splitext(file.filename)[0]}.vtt")

            shutil.copy(video_path, perm_video_path)
            shutil.copy(vtt_path, perm_vtt_path)

            videos = get_videos_collection()
            video_doc = {
                "filename": file.filename,
                "video_path": f"/uploads/{file.filename}",
                "vtt_path": f"/uploads/{os.path.splitext(file.filename)[0]}.vtt",
                "transcript": transcript,
                "detected_language": detected_language,  # NEW: store detected language
                "uploaded_by": current_user["user_id"],
                "uploaded_at": datetime.utcnow()
            }
            video_result = await videos.insert_one(video_doc)
            video_id = str(video_result.inserted_id)

            video_steps = get_video_steps_collection()
            step_responses = []

            for step in steps:
                segment_filename = f"{os.path.splitext(file.filename)[0]}_step_{step['number']}.mp4"
                segment_path = os.path.join(uploads_dir, segment_filename)

                trim_video_segment(perm_video_path, segment_path, step["start_time"], step["end_time"])

                thumbnail_filename = f"{os.path.splitext(file.filename)[0]}_step_{step['number']}_thumb.jpg"
                thumbnail_path = os.path.join(uploads_dir, thumbnail_filename)
                thumb_time = step["start_time"] + (step["end_time"] - step["start_time"]) / 2
                generate_thumbnail(perm_video_path, thumbnail_path, thumb_time)

                step_doc = {
                    "video_id": ObjectId(video_id),
                    "step_number": step["number"],
                    "start_time": step["start_time"],
                    "end_time": step["end_time"],
                    "what": step["what"],
                    "how": step["how"],
                    "why": step["why"],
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

            logger.info(f"Video processed successfully: {file.filename} with {len(steps)} steps in {detected_language}")

            return ProcessingResult(
                video_path=f"/uploads/{file.filename}",
                vtt_path=f"/uploads/{os.path.splitext(file.filename)[0]}.vtt",
                steps=step_responses,
                transcript=transcript,
                video_id=video_id,
                detected_language=detected_language  # NEW: return to frontend
            )

    except Exception as e:
        logger.error(f"Error processing video: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Processing failed: {str(e)}")

# (Continue with all other endpoints - I'll generate the rest in next part)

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

    return StepEditResponse(
        step_id=step_id,
        what=edit_data.what,
        how=edit_data.how,
        why=edit_data.why
    )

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
    if current_user["role"] != "approver":
        raise HTTPException(status_code=403, detail="Only approvers can add comments")

    comments = get_comments_collection()
    comment_doc = {
        "step_id": ObjectId(step_id),
        "approver_id": current_user["user_id"],
        "approver_name": current_user["username"],
        "comment": comment_data.comment,
        "is_flagged": comment_data.is_flagged,
        "created_at": datetime.utcnow()
    }
    result = await comments.insert_one(comment_doc)
    logger.info(f"Comment added by {current_user['username']} on step {step_id}")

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
            "filename": video["filename"],
            "video_path": video["video_path"],
            "uploaded_at": video["uploaded_at"].isoformat(),
            "step_count": len(steps),
            "detected_language": video.get("detected_language", "en")  # NEW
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
        "detected_language": video.get("detected_language", "en")  # NEW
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
        "filename": video["filename"],
        "video_path": video["video_path"],
        "vtt_path": video["vtt_path"],
        "transcript": video["transcript"],
        "uploaded_at": video["uploaded_at"].isoformat(),
        "detected_language": video.get("detected_language", "en"),  # NEW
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

@app.get("/user.js")
async def serve_user_js():
    return FileResponse(os.path.join(static_dir, "user.js"), media_type="application/javascript")

@app.get("/script.js")
async def serve_script_js():
    return FileResponse(os.path.join(static_dir, "script.js"), media_type="application/javascript")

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

@app.get("/user")
async def user_page():
    return FileResponse(os.path.join(static_dir, "user.html"))

# ==================== RUN APPLICATION ====================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8005)

