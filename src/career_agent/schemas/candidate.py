from typing import List, Dict, Optional, Any
from pydantic import BaseModel, EmailStr, Field, HttpUrl


class AddressSchema(BaseModel):
    street_address: Optional[str] = Field(None, description="Street / Address Line 1")
    address_line_2: Optional[str] = Field(None, description="Address Line 2")
    city: str = Field(..., description="City")
    state: Optional[str] = Field(None, description="State or Province")
    country: str = Field(..., description="Country")
    postal_code: Optional[str] = Field(None, description="Postal/ZIP code")


class LinksSchema(BaseModel):
    github: Optional[str] = Field(None, description="GitHub profile URL")
    linkedin: Optional[str] = Field(None, description="LinkedIn profile URL")
    website: Optional[str] = Field(None, description="Personal website/portfolio URL")


class PersonalInfoSchema(BaseModel):
    first_name: str = Field(..., description="First / Given name")
    last_name: str = Field(..., description="Last / Family name")
    middle_name: Optional[str] = Field(None, description="Middle name")
    legal_name: Optional[str] = Field(None, description="Full legal name")
    preferred_name: Optional[str] = Field(None, description="Preferred first name")
    email: str = Field(..., description="Email address")
    phone: str = Field(..., description="Phone number")
    address: AddressSchema = Field(..., description="Physical address")
    links: Optional[LinksSchema] = Field(default_factory=LinksSchema, description="Web profiles and links")


class WorkExperienceSchema(BaseModel):
    id: str = Field(..., description="Unique ID for evidence referencing, e.g. exp-1")
    company: str = Field(..., description="Employer company name")
    title: str = Field(..., description="Job title")
    location: Optional[str] = Field(None, description="Location of employment")
    start_date: str = Field(..., description="Start date (YYYY-MM)")
    end_date: Optional[str] = Field(None, description="End date (YYYY-MM or 'Present')")
    is_current: bool = Field(default=False, description="Is current position")
    skills: List[str] = Field(default_factory=list, description="Technologies/skills used")
    bullets: List[str] = Field(default_factory=list, description="Verifiable bullet points describing accomplishments")


class EducationSchema(BaseModel):
    id: str = Field(..., description="Unique ID, e.g. edu-1")
    institution: str = Field(..., description="University / School name")
    degree: str = Field(..., description="Degree obtained, e.g., Bachelor of Technology")
    field_of_study: str = Field(..., description="Major / Field of study")
    start_date: str = Field(..., description="Start date (YYYY-MM)")
    end_date: Optional[str] = Field(None, description="End/Graduation date (YYYY-MM)")
    gpa: Optional[str] = Field(None, description="GPA or grade score")


class ProjectSchema(BaseModel):
    id: str = Field(..., description="Unique ID, e.g. proj-1")
    name: str = Field(..., description="Project name")
    description: str = Field(..., description="Project overview")
    technologies: List[str] = Field(default_factory=list, description="Technologies used")
    role: Optional[str] = Field(None, description="Role in project")
    link: Optional[str] = Field(None, description="Project repository or live link")
    bullets: List[str] = Field(default_factory=list, description="Accomplishment bullet points")


class CertificationSchema(BaseModel):
    id: str = Field(..., description="Unique ID, e.g. cert-1")
    name: str = Field(..., description="Certification name")
    issuer: str = Field(..., description="Issuing organization")
    issue_date: str = Field(..., description="Issue date YYYY-MM")
    expiry_date: Optional[str] = Field(None, description="Expiration date YYYY-MM")
    credential_id: Optional[str] = Field(None, description="Credential ID / Verification URL")


class SkillsMatrixSchema(BaseModel):
    languages: List[str] = Field(default_factory=list, description="Programming languages")
    frameworks: List[str] = Field(default_factory=list, description="Frameworks & libraries")
    databases: List[str] = Field(default_factory=list, description="Databases")
    tools: List[str] = Field(default_factory=list, description="Developer tools & DevOps")
    cloud: List[str] = Field(default_factory=list, description="Cloud platforms")
    other: List[str] = Field(default_factory=list, description="Other technical or soft skills")


class StandardAnswersSchema(BaseModel):
    work_authorization_us: Optional[bool] = Field(default=None, description="None/UNKNOWN if not specified by candidate")
    work_authorization_india: Optional[bool] = Field(default=None, description="None/UNKNOWN if not specified by candidate")
    sponsorship_required: Optional[bool] = Field(default=None)
    notice_period_days: Optional[int] = Field(default=None, description="Notice period in days")
    willing_to_relocate: Optional[bool] = Field(default=None)
    preferred_work_arrangement: Optional[str] = Field(default=None, description="remote | hybrid | on-site | any")
    how_did_you_hear: Optional[str] = Field(default=None, description="Default referral/source answer")
    previously_worked_for_company: Optional[bool] = Field(default=None, description="Default answer for previous employment")
    previously_worked_companies: List[str] = Field(default_factory=list, description="Companies previously worked for")


class CandidateProfileSchema(BaseModel):
    personal: PersonalInfoSchema
    work_experience: List[WorkExperienceSchema] = Field(default_factory=list)
    education: List[EducationSchema] = Field(default_factory=list)
    projects: List[ProjectSchema] = Field(default_factory=list)
    certifications: List[CertificationSchema] = Field(default_factory=list)
    skills_matrix: SkillsMatrixSchema = Field(default_factory=SkillsMatrixSchema)
    standard_answers: StandardAnswersSchema = Field(default_factory=StandardAnswersSchema)


# API Request/Response Models
class CandidateProfileCreate(BaseModel):
    is_active: bool = True
    profile: CandidateProfileSchema


class CandidateProfileUpdate(BaseModel):
    is_active: Optional[bool] = None
    profile: Optional[CandidateProfileSchema] = None


class CandidateProfileResponse(BaseModel):
    id: str
    is_active: bool
    profile: CandidateProfileSchema
    created_at: str
    updated_at: str
