import os
import sys
sys.stdout.reconfigure(encoding='utf-8')

from career_agent.db.session import SessionLocal
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.services.resume_generator import ResumeGeneratorService
from career_agent.services.provenance import ProvenanceVerifier
from career_agent.schemas.candidate import CandidateProfileSchema

db = SessionLocal()

cand = db.query(CandidateProfile).filter(CandidateProfile.id == 'cand-bitra-pavan-kumar').first()
prof = cand.profile_json if cand else {}

# Ensure JobPosting record exists in DB
job_record = db.query(JobPosting).filter(JobPosting.id == 'mongodb-8097618').first()
if not job_record:
    job_record = JobPosting(
        id='mongodb-8097618',
        company_id='comp-mongodb-101',
        title='Associate TSE I',
        normalized_title='associate tse i',
        job_url='https://www.mongodb.com/careers/job/?gh_jid=8097618',
        apply_url='https://boards.greenhouse.io/mongodb/jobs/8097618#app',
        location='Bengaluru',
        raw_description='MongoDB, Node.js, Express, React, JavaScript, Python, REST APIs, MySQL, Cloud, Troubleshooting',
        canonical_hash='hash-mongodb-8097618'
    )
    db.add(job_record)
    db.commit()

# Create or get Application record for MongoDB job ID 8097618
app = db.query(Application).filter(Application.candidate_id == cand.id, Application.job_id == 'mongodb-8097618').first()
if not app:
    app = Application(
        id='app-mongodb-8097618',
        candidate_id=cand.id,
        job_id='mongodb-8097618',
        status='IN_PROGRESS',
        match_score=0.73
    )
    db.add(app)
    db.commit()

gen_resume = ResumeGeneratorService.generate_for_application(db, app.id)

print('=== STEP 3: TAILORED RESUME GENERATION REPORT ===')
print('Generated Resume ID:', gen_resume.id)
print('PDF Path:', gen_resume.pdf_blob_path)
print('Provenance Verified:', gen_resume.provenance_verified)

pdf_path = gen_resume.pdf_blob_path
if pdf_path and os.path.exists(pdf_path):
    print(f'PDF File Size: {os.path.getsize(pdf_path)} bytes')

content_json = gen_resume.resume_content_json
print('\nTailored Work Experience Items:')
for exp in content_json.get('work_experience', []):
    print(f"- {exp.get('role')} at {exp.get('company')} ({exp.get('dates')})")

print('\nTailored Projects:')
for proj in content_json.get('projects', []):
    print(f"- {proj.get('name')}: {proj.get('description')}")

print('\nTailored Skills Matrix:')
print(content_json.get('skills_matrix'))

schema_cand = CandidateProfileSchema.model_validate(prof)
verifier = ProvenanceVerifier(schema_cand)
v_res = verifier.verify_resume_content(content_json)
print('\nProvenance Audit Is Valid:', v_res.is_valid)
print('Provenance Score:', v_res.provenance_score)
print('Hallucinated Claims Count:', len(v_res.hallucinations))
