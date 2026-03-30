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

# =============== GSPAS MODELS ===============
class GSPASResponse(BaseModel):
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
    sample_size: int
    frequency: str
    reaction_plan: str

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

class StationAssignRequest(BaseModel):
    station_id: str
    operator_id: str

class StationUnassignRequest(BaseModel):
    station_id: str
    operator_id: str

class GspasMapRequest(BaseModel):
    station_id: str
    gspas_id: str
    operator_id: Optional[str] = None
