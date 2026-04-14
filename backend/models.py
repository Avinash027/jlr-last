from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime

class UserCreate(BaseModel):
    username: str
    password: str
    role: str  # 'creator', 'approver', 'user'
    full_name: str

class UserLogin(BaseModel):
    username: str
    password: str

class UserResponse(BaseModel):
    id: str
    username: str
    role: str
    full_name: str

class StepEdit(BaseModel):
    what: str
    how: str
    why: str

class StepEditResponse(BaseModel):
    step_id: str
    what: str
    how: str
    why: str

class CommentCreate(BaseModel):
    step_id: str
    comment: str
    is_flagged: bool = False

class CommentResponse(BaseModel):
    id: str
    step_id: str
    approver_id: str
    approver_name: str
    comment: str
    is_flagged: bool
    created_at: str
    addressed: bool = False

class ProgressUpdate(BaseModel):
    step_id: str
    watch_time: float

class ProgressResponse(BaseModel):
    video_id: str
    completion_percentage: float
    total_steps: int
    completed_steps: int

class VideoResponse(BaseModel):
    id: str
    filename: str
    video_path: str
    uploaded_by: str
    uploaded_at: str
    steps: List[dict]

class EditLogResponse(BaseModel):
    id: str
    step_id: str
    edited_by: str
    editor_name: str
    edited_at: str
    changes: dict

# NEW: WES Number Models
class WESNumberUpdate(BaseModel):
    wes_number: str

class WESNumberResponse(BaseModel):
    video_id: str
    wes_number: str
    message: str

class VideoByWESResponse(BaseModel):
    id: str
    wes_number: str
    filename: str
    video_path: str
    vtt_path: str
    transcript: str
    detected_language: str
    uploaded_at: str
    steps: List[dict]

"""
Additional Pydantic models for ERP endpoints
"""
from pydantic import BaseModel
from typing import Optional, List, Dict
from datetime import datetime

# =============== STATION MODELS ===============
class StationResponse(BaseModel):
    id: str
    station_number: str
    station_name: str
    line: str
    area: str
    status: str

# =============== gspas MODELS ===============
class gspasResponse(BaseModel):
    id: str
    gspas_number: str
    model: str
    variant: str
    revision: str
    status: str

# =============== ELEMENT MODELS ===============
class ElementResponse(BaseModel):
    id: str
    element_number: str
    wes_number: str
    description: str
    has_video: bool
    has_fmea: bool
    has_control_plan: bool

# =============== WES DETAIL MODELS ===============
class WESStepDetail(BaseModel):
    step_number: int
    what: Dict[str, str]  # Multilingual
    how: Dict[str, str]   # Multilingual
    why: Dict[str, str]   # Multilingual
    start_time: float
    end_time: float
    segment_video_path: str
    thumbnail_path: str
    ai_pfmea: Dict[str, List[Dict[str, str]]] = {} # Language -> [{failure_mode, effect, cause, severity...}]
    ai_control_plan: Dict[str, List[Dict[str, str]]] = {} # Language -> [{characteristic, tolerance, method...}]

class FMEADetail(BaseModel):
    failure_mode: str
    effect: str
    severity: int
    occurrence: int
    detection: int
    rpn: int
    caution_points: List[str]
    recommended_action: str

class ControlPlanDetail(BaseModel):
    characteristic: str
    tolerance: str
    method: str
    sample_size: Optional[str] = None
    frequency: Optional[str] = None
    control_record: Optional[str] = None
    reaction_plan: Optional[str] = None

class WESDetailResponse(BaseModel):
    wes_number: str
    element_number: str
    description: str
    video_path: str
    detected_language: str

    # Process tab data
    steps: List[WESStepDetail]

    # FMEA tab data
    fmea: Optional[List[FMEADetail]]

    # Control Plan tab data
    control_plan: Optional[List[ControlPlanDetail]]

# =============== OPERATOR MODELS ===============
class OperatorResponse(BaseModel):
    id: str
    qps_id: str
    name: str
    qualification_level: str
    status: str

# =============== EXECUTION MODELS ===============
class ExecutionCreate(BaseModel):
    station_id: str
    gspas_number: str
    wes_number: str
    qps_id: str
    step_number: int
    measured_value: Optional[float]
    result: str  # OK, NOK, Pending
    comments: Optional[str]

class ExecutionResponse(BaseModel):
    execution_id: str
    timestamp: str
    result: str
    message: str

class StepOrderUpdate(BaseModel):
    id: str
    step_number: int

class UpdateStepsRequest(BaseModel):
    steps: List[StepOrderUpdate]


# =============== PFMEA BUILDER MODELS ===============
class FailureModeSuggestionRequest(BaseModel):
    element_text: str
    station_name: Optional[str] = ""
    process_description: Optional[str] = ""
    tools: Optional[List[str]] = []
    refresh: Optional[bool] = False

class CauseSuggestionRequest(BaseModel):
    element_text: str
    failure_mode: str
    refresh: Optional[bool] = False

class ControlSuggestionRequest(BaseModel):
    element_text: str
    failure_mode: str
    cause: str
    refresh: Optional[bool] = False

class PFMEARow(BaseModel):
    failure_mode: str
    effect: str
    cause: str
    prevention: str
    detection: str
    severity: int
    occurrence: int
    detection_rating: int # 'detection' is a field in detection_rating
    rpn: int

class PFMEABuilderSaveRequest(BaseModel):
    element_id: str
    wes_number: str
    rows: List[PFMEARow]

# =============== ROUTING AND ASSIGNMENT MODELS ===============
class AssignGspasBody(BaseModel):
    gspas_id: str
    station_id: str
    sequence: int = 1
    operator_id: Optional[str] = None

class AssignElementsBody(BaseModel):
    gspas_id: str
    station_id: str
    element_ids: List[str]
    sequences: Optional[List[int]] = None

class MoveElementBody(BaseModel):
    element_id: str
    from_station_id: str
    to_station_id: str
    gspas_id: str
    new_sequence: int = 1

class ReorderBody(BaseModel):
    map_ids: List[str]

class ApprovalQueueSubmit(BaseModel):
    entity_type: str      # "gspas_routing" | "wes_version" | "gspas_version" | "gspas_change"
    entity_id: str
    change_summary: dict  = {}
    notes: Optional[str] = None

class ApprovalDecision(BaseModel):
    comments: Optional[str] = None
    effective_date: Optional[str] = None

# =============== PROACTIVE CHANGE MANAGEMENT MODELS ===============
class ChangeRequest(BaseModel):
    gspas_id: str
    old_version: int
    new_version: int
    changes: dict          # details about additions, deletions, modifications
    status: str            # 'pending', 'approved', 'rejected'
    submitted_by: str
    submitted_at: datetime
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None

class OperatorTask(BaseModel):
    operator_id: str
    station_id: str
    gspas_id: str
    type: str              # 'video_upload', 'review'
    description: str
    status: str            # 'pending', 'completed'
    created_at: datetime
    completed_at: Optional[datetime] = None

class WESVersionHistory(BaseModel):
    wes_number: str
    version: int
    data: dict             # full snapshot of WES at this version
    created_at: datetime
    created_by: str
    status: str            # 'active', 'archived'
