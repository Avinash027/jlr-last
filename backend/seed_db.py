#!/usr/bin/env python3
"""
seed_db.py
Run from backend folder:  python seed_db.py
Creates: 18 stations, 5 operators each, 5 WES videos each station (90 total),
         GSPAS, elements, station_element_map, pfmea_details, control_plan_details
"""
import asyncio, bcrypt, uuid
from motor.motor_asyncio import AsyncIOMotorClient
from datetime import datetime
from bson import ObjectId

MONGO_URL = "mongodb://localhost:27017"
DB_NAME   = "Manufacturing_ERP_Training"   # ← exact name from database.py

STATION_NAMES = [
    "Door Panel Trim",    "Instrument Panel",  "Seat Assembly",
    "Engine Bay",         "Wiring Harness",    "Floor Assembly",
    "Roof Lining",        "Bumper Fitment",    "Tyre Assembly",
    "Glass Installation", "Brake Assembly",    "Exhaust Fitment",
    "Fuel System",        "Suspension Assy",   "HVAC Install",
    "Final Inspection",   "Water Test",        "Audit Station",
]

OPERATOR_NAMES = [
    ("Avinash Shinde",  "P-2024-1001"),
    ("Amit Singh",      "P-2024-1002"),
    ("Rahul Patil",     "P-2024-1003"),
    ("Suresh Kumar",    "P-2024-1004"),
    ("Priya Desai",     "P-2024-1005"),
]

# 5 WES process names per station (reused across stations, numbered uniquely)
WES_PROCESS_NAMES = [
    "Component Placement",
    "Torque Tightening",
    "Visual Inspection",
    "Clip & Fastener Fix",
    "Final Verification",
]

LANGS = ["en", "hi", "mr", "sk", "ta", "te"]

def ml(en, hi="", mr="", sk="", ta="", te=""):
    """Build a multilingual dict — fill blanks with English fallback."""
    return {
        "en": en,
        "hi": hi or en,
        "mr": mr or en,
        "sk": sk or en,
        "ta": ta or en,
        "te": te or en,
    }

WES_STEPS_TEMPLATE = [
    {
        "what": ml("Pick up the component from the tray",
                   "ट्रे से घटक उठाएं",
                   "ट्रेमधून घटक उचला",
                   "Zdvihnite komponent z podnosu",
                   "தட்டில் இருந்து கூறை எடுக்கவும்",
                   "ట్రే నుండి భాగాన్ని తీసుకోండి"),
        "how": ml("Use both hands; ensure no burrs on the part before proceeding",
                  "दोनों हाथों का उपयोग करें; आगे बढ़ने से पहले भाग पर कोई बर्र न हो",
                  "दोन्ही हात वापरा; पुढे जाण्यापूर्वी भागावर कोणतेही बर्र नाहीत",
                  "Použite obe ruky; pred pokračovaním skontrolujte, či nie sú na dieli žiadne otrepky",
                  "இரண்டு கைகளையும் பயன்படுத்தவும்; தொடர்வதற்கு முன் பகுதியில் ஏதும் கூர்மை இல்லை என்பதை உறுதிப்படுத்தவும்",
                  "రెండు చేతులు ఉపయోగించండి; కొనసాగించే ముందు భాగంపై బర్ర్‌లు లేవని నిర్ధారించండి"),
        "why": ml("Ensures correct component selection and prevents mix-up",
                  "सही घटक चयन सुनिश्चित करता है और मिश्रण को रोकता है",
                  "योग्य घटक निवड सुनिश्चित करते आणि मिश्रण टाळते",
                  "Zabezpečuje správny výber komponentu a predchádza zámene",
                  "சரியான கூறு தேர்வை உறுதி செய்து கலவைப்படுவதைத் தடுக்கிறது",
                  "సరైన భాగ ఎంపికను నిర్ధారిస్తుంది మరియు కలగలుపు నిరోధిస్తుంది"),
    },
    {
        "what": ml("Align component to the mounting hole",
                   "घटक को माउंटिंग होल से संरेखित करें",
                   "घटक माउंटिंग होलशी संरेखित करा",
                   "Zarovnajte komponent k montážnemu otvoru",
                   "கூறை பொருத்தும் துளையுடன் சீரமைக்கவும்",
                   "భాగాన్ని మౌంటింగ్ రంధ్రానికి అమర్చండి"),
        "how": ml("Check alignment markings on fixture; align until click is felt",
                  "फिक्स्चर पर अलाइनमेंट मार्किंग जांचें; क्लिक महसूस होने तक संरेखित करें",
                  "फिक्स्चरवरील संरेखण चिन्हे तपासा; क्लिक जाणवेपर्यंत संरेखित करा",
                  "Skontrolujte značky zarovnania na prípravku; zarovnávajte, kým neucítite cvaknutie",
                  "சாதனத்தில் சீரமைப்பு குறியீடுகளை சரிபார்க்கவும்; கிளிக் உணர்வு வரும் வரை சீரமைக்கவும்",
                  "ఫిక్స్చర్‌పై అమరిక గుర్తులు తనిఖీ చేయండి; క్లిక్ అనిపించే వరకు అమర్చండి"),
        "why": ml("Prevents misalignment which could cause assembly defects",
                  "गलत संरेखण को रोकता है जो असेंबली दोष पैदा कर सकता है",
                  "चुकीचे संरेखण टाळते जे असेंबली दोष निर्माण करू शकते",
                  "Predchádza nesprávnemu zarovnaniu, ktoré by mohlo spôsobiť montážne chyby",
                  "தவறான சீரமைப்பைத் தடுக்கிறது, இது சட்டகோளாறுகளை ஏற்படுத்தலாம்",
                  "తప్పు అమరికను నిరోధిస్తుంది, ఇది అసెంబ్లీ లోపాలకు కారణమవుతుంది"),
    },
    {
        "what": ml("Insert and hand-tighten the bolt",
                   "बोल्ट डालें और हाथ से कसें",
                   "बोल्ट घाला आणि हाताने घट्ट करा",
                   "Vložte skrutku a dotiahnite rukou",
                   "திருகையை செருகி கையால் இறுக்கவும்",
                   "బోల్ట్ చొప్పించి చేతితో బిగించండి"),
        "how": ml("Thread bolt 3 turns minimum by hand before using torque wrench",
                  "टॉर्क रिंच का उपयोग करने से पहले बोल्ट को हाथ से न्यूनतम 3 बार घुमाएं",
                  "टॉर्क रिंच वापरण्यापूर्वी बोल्ट किमान 3 वेळा हाताने फिरवा",
                  "Skrutku zaskrutkujte ručne minimálne 3 otáčky pred použitím momentového kľúča",
                  "டார்க் வாஞ்சை பயன்படுத்துவதற்கு முன் திருகை கையால் குறைந்தது 3 முறை திருப்பவும்",
                  "టార్క్ రెంచ్ ఉపయోగించే ముందు బోల్ట్‌ను చేతితో కనీసం 3 సార్లు తిప్పండి"),
        "why": ml("Prevents cross-threading and ensures correct engagement before torquing",
                  "क्रॉस-थ्रेडिंग को रोकता है और टॉर्किंग से पहले सही जुड़ाव सुनिश्चित करता है",
                  "क्रॉस-थ्रेडिंग टाळते आणि टॉर्किंगपूर्वी योग्य गुंतवणूक सुनिश्चित करते",
                  "Predchádza krížovému závitovaniu a zabezpečuje správne záber pred utiahnutím",
                  "குறுக்கு-திருகுவதை தடுக்கிறது மற்றும் இறுக்கும் முன் சரியான ஈடுபாட்டை உறுதி செய்கிறது",
                  "క్రాస్-థ్రెడింగ్ నిరోధిస్తుంది మరియు టార్క్ చేయడానికి ముందు సరైన ఎంగేజ్‌మెంట్ నిర్ధారిస్తుంది"),
    },
    {
        "what": ml("Apply specified torque with torque wrench",
                   "टॉर्क रिंच से निर्दिष्ट टॉर्क लगाएं",
                   "टॉर्क रिंचने निर्दिष्ट टॉर्क लावा",
                   "Utiahnite na predpísaný moment pomocou momentového kľúča",
                   "டார்க் வாஞ்சை பயன்படுத்தி குறிப்பிட்ட டார்க் செய்யவும்",
                   "టార్క్ రెంచ్‌తో నిర్దేశిత టార్క్ వర్తించండి"),
        "how": ml("Set torque wrench to 25 Nm; tighten until wrench clicks",
                  "टॉर्क रिंच को 25 Nm पर सेट करें; रिंच क्लिक होने तक कसें",
                  "टॉर्क रिंच 25 Nm वर सेट करा; रिंच क्लिक होईपर्यंत घट्ट करा",
                  "Nastavte momentový kľúč na 25 Nm; utiahnite, kým kľúč neklikne",
                  "டார்க் வாஞ்சை 25 Nm க்கு அமைக்கவும்; வாஞ்ச் கிளிக் செய்யும் வரை இறுக்கவும்",
                  "టార్క్ రెంచ్‌ను 25 Nm కి సెట్ చేయండి; రెంచ్ క్లిక్ అయ్యే వరకు బిగించండి"),
        "why": ml("Achieves the specified clamping force to prevent bolt loosening in service",
                  "सेवा में बोल्ट ढीला होने से बचाने के लिए निर्दिष्ट क्लैम्पिंग फोर्स प्राप्त करता है",
                  "सेवेत बोल्ट सैल होण्यापासून रोखण्यासाठी निर्दिष्ट क्लॅम्पिंग फोर्स साध्य करते",
                  "Dosahuje predpísanú upínaciu silu na zabránenie uvoľneniu skrutky počas prevádzky",
                  "சேவையில் திருகு தளர்வதை தடுக்க குறிப்பிட்ட கிளாம்பிங் விசையை அடைகிறது",
                  "సేవలో బోల్ట్ వదులుకోకుండా నిరోధించడానికి నిర్దేశిత క్లాంపింగ్ ఫోర్స్ సాధిస్తుంది"),
    },
    {
        "what": ml("Inspect and mark completed assembly",
                   "पूर्ण असेंबली का निरीक्षण करें और चिह्नित करें",
                   "पूर्ण असेंबलीची तपासणी करा आणि चिन्हांकित करा",
                   "Skontrolujte a označte dokončenú montáž",
                   "முடிந்த சட்டகத்தை ஆய்வு செய்து குறிப்பிடவும்",
                   "పూర్తయిన అసెంబ్లీని తనిఖీ చేసి గుర్తించండి"),
        "how": ml("Visual check: no gaps, no missing clips; apply green OK sticker",
                  "दृश्य जांच: कोई गैप नहीं, कोई मिसिंग क्लिप नहीं; हरी OK स्टिकर लगाएं",
                  "दृश्य तपासणी: कोणतेही अंतर नाही, कोणत्याही क्लिप गहाळ नाहीत; हिरवा OK स्टिकर लावा",
                  "Vizuálna kontrola: žiadne medzery, žiadne chýbajúce spony; nalepte zelenú nálepku OK",
                  "பார்வை சரிபார்ப்பு: இடைவெளி இல்லை, கிளிப் இல்லை; பச்சை OK ஸ்டிக்கர் ஒட்டவும்",
                  "దృశ్య తనిఖీ: అంతరాలు లేవు, క్లిప్‌లు మిస్సింగ్ లేవు; ఆకుపచ్చ OK స్టిక్కర్ అంటించండి"),
        "why": ml("Confirms assembly quality and provides traceability for audit",
                  "असेंबली गुणवत्ता की पुष्टि करता है और ऑडिट के लिए ट्रेसबिलिटी प्रदान करता है",
                  "असेंबली गुणवत्ता पुष्टी करते आणि ऑडिटसाठी ट्रेसेबिलिटी प्रदान करते",
                  "Potvrdzuje kvalitu montáže a poskytuje sledovateľnosť pre audit",
                  "சட்டக தரத்தை உறுதி செய்து தணிக்கைக்கான தடமறிதலை வழங்குகிறது",
                  "అసెంబ్లీ నాణ్యతను నిర్ధారిస్తుంది మరియు ఆడిట్ కోసం ట్రేసబిలిటీ అందిస్తుంది"),
    },
]

FMEA_TEMPLATE = [
    {"failure_mode": "Component installed upside-down",  "effect": "Assembly failure at customer", "severity": 8, "occurrence": 3, "detection": 4, "caution_points": ["Check orientation marks before insertion", "Verify arrow/label direction"], "recommended_action": "Add poka-yoke fixture to prevent reverse installation"},
    {"failure_mode": "Under-torque on fastener",         "effect": "Bolt loosens in service",       "severity": 9, "occurrence": 2, "detection": 3, "caution_points": ["Always use calibrated torque wrench", "Check wrench calibration date"], "recommended_action": "Implement torque monitoring with automatic OK/NOK signal"},
    {"failure_mode": "Missing clip/fastener",            "effect": "Panel rattle / detachment",     "severity": 7, "occurrence": 4, "detection": 5, "caution_points": ["Count clips before and after", "Use clip counter jig"],         "recommended_action": "Error-proof with clip counter sensor"},
]

CP_TEMPLATE = [
    {"characteristic": "Torque value",        "tolerance": "25 ± 2 Nm",         "method": "Torque wrench",          "sample_size": 1,  "frequency": "Every part",   "reaction_plan": "Re-torque and notify supervisor"},
    {"characteristic": "Clip engagement",     "tolerance": "All clips seated",   "method": "Visual / push test",     "sample_size": 1,  "frequency": "Every part",   "reaction_plan": "Re-seat clip; if failed, scrap and replace"},
    {"characteristic": "Component alignment", "tolerance": "Gap ≤ 1.5 mm",       "method": "Gap gauge",              "sample_size": 5,  "frequency": "Every 30 min", "reaction_plan": "Adjust fixture; re-inspect last 30 parts"},
]

async def seed():
    client = AsyncIOMotorClient(MONGO_URL)
    db     = client[DB_NAME]

    print(f"\n{'='*60}")
    print(f"  SEEDING: {DB_NAME}")
    print(f"{'='*60}")

    # ── DROP ALL ───────────────────────────────────────────────
    for col in ["users","stations","operators","gspas","elements",
                "station_element_map","videos","video_steps",
                "pfmea_details","control_plan_details","sessions","user_progress"]:
        await db[col].drop()
    print("  ✅ Old data cleared\n")

    # ── 1. USERS ──────────────────────────────────────────────
    print("[1/7] Creating users...")
    user_ids = {}

    for uname, pwd, role, fname in [
        ("creator",  "creator123",  "creator",  "Default Creator"),
        ("approver", "approver123", "approver", "Default Approver"),
    ]:
        hp = bcrypt.hashpw(pwd.encode(), bcrypt.gensalt())
        r  = await db.users.insert_one({"username": uname, "password_hash": hp.decode(),
                                        "role": role, "full_name": fname,
                                        "created_at": datetime.utcnow()})
        user_ids[uname] = r.inserted_id
        print(f"   ✅ {role:10s}  {uname}  /  {pwd}")

    for i, (fname, pno) in enumerate(OPERATOR_NAMES, 1):
        uname = f"operator{i}"
        hp    = bcrypt.hashpw(b"operator123", bcrypt.gensalt())
        r     = await db.users.insert_one({"username": uname, "password_hash": hp.decode(),
                                           "role": "user", "full_name": fname,
                                           "pno": pno, "blood_group": "B+",
                                           "created_at": datetime.utcnow()})
        user_ids[uname] = r.inserted_id
        print(f"   ✅ user       {uname}  ({fname})")

    await db.users.create_index("username", unique=True)

    # ── 2. GSPAS ──────────────────────────────────────────────
    print("\n[2/7] Creating GSPAS...")
    gspas_data = [
        {"gspas_number": "GSPAS-2026-001", "model": "XF",      "variant": "Standard", "revision": "Rev A"},
        {"gspas_number": "GSPAS-2026-002", "model": "F-PACE",  "variant": "Premium",  "revision": "Rev B"},
        {"gspas_number": "GSPAS-2026-003", "model": "XE",      "variant": "Sport",    "revision": "Rev A"},
        {"gspas_number": "GSPAS-2026-004", "model": "E-PACE",  "variant": "Standard", "revision": "Rev C"},
    ]
    gspas_ids = []
    for g in gspas_data:
        g.update({"status": "Active", "effective_from": datetime.utcnow(),
                  "effective_to": None, "created_at": datetime.utcnow()})
        r = await db.gspas.insert_one(g)
        gspas_ids.append(r.inserted_id)
        print(f"   ✅ {g['gspas_number']}  ({g['model']} {g['variant']})")

    # ── 3. STATIONS ───────────────────────────────────────────
    print("\n[3/7] Creating 18 stations...")
    station_ids = []
    for i, name in enumerate(STATION_NAMES, 1):
        line   = "Line A" if i <= 9 else "Line B"
        gspas  = gspas_ids[(i - 1) % len(gspas_ids)]
        r = await db.stations.insert_one({
            "station_number": f"ST-{i:03d}",
            "station_name":   name,
            "line":           line,
            "area":           "Assembly",
            "status":         "Active",
            "gspas_id":       gspas,
            "created_at":     datetime.utcnow(),
        })
        station_ids.append(r.inserted_id)
        print(f"   ✅ ST-{i:03d}  {name}  ({line})")

    await db.stations.create_index("station_number", unique=True)

    # ── 4. OPERATORS (5 per station = 90 total, but 5 users shared) ──
    print("\n[4/7] Creating operators (5 per station)...")
    operator_ids = {}   # (station_idx, op_idx) -> operator _id
    op_count = 0
    for si, station_id in enumerate(station_ids):
        for oi, (fname, pno) in enumerate(OPERATOR_NAMES):
            uname = f"operator{oi+1}"
            qps_id = f"QPS-{si+1:02d}-{oi+1:02d}"
            r = await db.operators.insert_one({
                "qps_id":             qps_id,
                "user_id":            str(user_ids[uname]),
                "name":               fname,
                "pno":                pno,
                "station_id":         str(station_id),
                "station_number":     f"ST-{si+1:03d}",
                "qualification_level":"Level 2",
                "status":             "Active",
                "created_at":         datetime.utcnow(),
            })
            operator_ids[(si, oi)] = r.inserted_id
            op_count += 1
    await db.operators.create_index("qps_id", unique=True)
    print(f"   ✅ {op_count} operators created (5 per station)")

    # ── 5. ELEMENTS + VIDEOS + VIDEO_STEPS ────────────────────
    print("\n[5/7] Creating 5 WES processes per station (90 total)...")
    element_ids = {}   # (si, wi) -> element _id
    video_ids   = {}   # (si, wi) -> video _id
    total_videos = 0
    total_steps  = 0

    for si, station_id in enumerate(station_ids):
        st_num = f"ST-{si+1:03d}"
        gspas_id = gspas_ids[si % len(gspas_ids)]

        for wi, proc_name in enumerate(WES_PROCESS_NAMES):
            wes_no      = f"WES-{si+1:02d}-{wi+1:02d}"
            elem_no     = f"ELEM-{si+1:02d}-{wi+1:02d}"
            description = f"{STATION_NAMES[si]} — {proc_name}"

            # ── Element ──
            r_elem = await db.elements.insert_one({
                "element_number":    elem_no,
                "wes_number":        wes_no,
                "description":       description,
                "gspas_id":          str(gspas_id),
                "station_id":        str(station_id),
                "station_number":    st_num,
                "model":             gspas_data[si % len(gspas_data)]["model"],
                "department":        "Assembly",
                "area":              "Body",
                "care_point":        f"Ensure correct torque and orientation for {proc_name}",
                "tools_required":    ["Torque wrench 25Nm", "Alignment jig", "Green OK sticker"],
                "safety_notes":      "Wear gloves and safety glasses at all times",
                "has_video":         True,
                "has_fmea":          True,
                "has_control_plan":  True,
                "status":            "Active",
                "created_at":        datetime.utcnow(),
            })
            element_ids[(si, wi)] = r_elem.inserted_id

            # ── Station-Element Map ──
            await db.station_element_map.insert_one({
                "station_id":  str(station_id),
                "element_id":  str(r_elem.inserted_id),
                "wes_number":  wes_no,
                "created_at":  datetime.utcnow(),
            })

            # ── Video ──
            r_vid = await db.videos.insert_one({
                "filename":           f"{wes_no}.mp4",
                "wes_number":         wes_no,
                "element_id":         str(r_elem.inserted_id),
                "station_id":         str(station_id),
                "station_number":     st_num,
                "description":        description,
                "video_path":         f"uploads/{wes_no}.mp4",
                "vtt_path":           f"uploads/{wes_no}.vtt",
                "transcript":         f"This video covers the {proc_name} process at {STATION_NAMES[si]}.",
                "transcript_translations": {l: f"[{l}] {proc_name} process at {STATION_NAMES[si]}" for l in LANGS},
                "detected_language":  "en",
                "uploaded_by":        str(user_ids["creator"]),
                "uploaded_at":        datetime.utcnow(),
            })
            video_ids[(si, wi)] = r_vid.inserted_id
            total_videos += 1

            # ── Video Steps (5 steps per video) ──
            for step_idx, step_tmpl in enumerate(WES_STEPS_TEMPLATE):
                await db.video_steps.insert_one({
                    "video_id":           r_vid.inserted_id,
                    "wes_number":         wes_no,
                    "step_number":        step_idx + 1,
                    "title":              step_tmpl["what"]["en"],
                    "what":               step_tmpl["what"],
                    "how":                step_tmpl["how"],
                    "why":                step_tmpl["why"],
                    "start_time":         float(step_idx * 30),
                    "end_time":           float((step_idx + 1) * 30),
                    "segment_video_path": f"uploads/{wes_no}_step{step_idx+1}.mp4",
                    "thumbnail_path":     f"uploads/{wes_no}_step{step_idx+1}_thumb.jpg",
                    "created_at":         datetime.utcnow(),
                })
                total_steps += 1

    await db.elements.create_index("wes_number", unique=True, sparse=True)
    await db.video_steps.create_index("video_id")
    await db.videos.create_index("wes_number", unique=True, sparse=True)
    print(f"   ✅ {total_videos} videos, {total_steps} steps created")

    # ── 6. PFMEA ──────────────────────────────────────────────
    print("\n[6/7] Creating PFMEA details...")
    pfmea_count = 0
    for (si, wi), elem_id in element_ids.items():
        wes_no = f"WES-{si+1:02d}-{wi+1:02d}"
        for row in FMEA_TEMPLATE:
            rpn = row["severity"] * row["occurrence"] * row["detection"]
            await db.pfmea_details.insert_one({
                "element_id":         str(elem_id),
                "wes_number":         wes_no,
                "failure_mode":       row["failure_mode"],
                "effect":             row["effect"],
                "severity":           row["severity"],
                "occurrence":         row["occurrence"],
                "detection":          row["detection"],
                "rpn":                rpn,
                "caution_points":     row["caution_points"],
                "recommended_action": row["recommended_action"],
                "created_at":         datetime.utcnow(),
            })
            pfmea_count += 1
    print(f"   ✅ {pfmea_count} PFMEA rows created")

    # ── 7. CONTROL PLAN ───────────────────────────────────────
    print("\n[7/7] Creating Control Plan details...")
    cp_count = 0
    for (si, wi), elem_id in element_ids.items():
        wes_no = f"WES-{si+1:02d}-{wi+1:02d}"
        for row in CP_TEMPLATE:
            await db.control_plan_details.insert_one({
                "element_id":      str(elem_id),
                "wes_number":      wes_no,
                "characteristic":  row["characteristic"],
                "tolerance":       row["tolerance"],
                "method":          row["method"],
                "sample_size":     row["sample_size"],
                "frequency":       row["frequency"],
                "reaction_plan":   row["reaction_plan"],
                "created_at":      datetime.utcnow(),
            })
            cp_count += 1
    print(f"   ✅ {cp_count} Control Plan rows created")

    # ── INDEXES ───────────────────────────────────────────────
    await db.pfmea_details.create_index([("element_id", 1), ("wes_number", 1)])
    await db.control_plan_details.create_index([("element_id", 1), ("wes_number", 1)])
    await db.station_element_map.create_index([("station_id", 1), ("element_id", 1)])
    await db.operators.create_index("station_id")

    # ── SUMMARY ───────────────────────────────────────────────
    print(f"\n{'='*60}")
    print("  SEED COMPLETE!")
    print(f"{'='*60}")
    for col, label in [
        ("users",              "Users"),
        ("stations",           "Stations"),
        ("operators",          "Operators"),
        ("gspas",              "GSPAS"),
        ("elements",           "Elements (WES)"),
        ("videos",             "Videos"),
        ("video_steps",        "Video Steps"),
        ("pfmea_details",      "PFMEA rows"),
        ("control_plan_details","Control Plan rows"),
    ]:
        n = await db[col].count_documents({})
        print(f"  {label:25s}: {n}")
    print()
    print("  LOGINS:")
    print("  creator   /  creator123")
    print("  approver  /  approver123")
    print("  operator1-5  /  operator123")
    print(f"{'='*60}\n")
    client.close()

if __name__ == "__main__":
    asyncio.run(seed())
