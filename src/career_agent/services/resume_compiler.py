import os
import tempfile
from pathlib import Path
from typing import Dict, Any, Tuple, Optional
import typst
from career_agent.schemas.candidate import CandidateProfileSchema


class ResumeCompiler:
    """
    Typst Markup Renderer and ATS-Friendly PDF Compiler.
    Converts structured candidate JSON data into clean Typst markup and compiles to PDF binary.
    """

    def __init__(self, output_dir: Optional[str] = None):
        self.output_dir = Path(output_dir) if output_dir else Path("./storage/resumes")
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _escape(self, text: str) -> str:
        if not text:
            return ""
        return text.replace("@", "\\@").replace("$", "\\$")

    def generate_typst_markup(self, profile: CandidateProfileSchema, resume_content: Optional[Dict[str, Any]] = None) -> str:
        """
        Generates clean, ATS-formatted Typst markup code from profile data or tailored content.
        """
        p = profile.personal
        skills = profile.skills_matrix

        safe_email = self._escape(p.email)
        safe_city = self._escape(p.address.city)
        safe_country = self._escape(p.address.country)

        lines = [
            "#set page(paper: \"a4\", margin: (x: 1.5cm, y: 1.5cm))",
            "#set text(font: \"Liberation Sans\", size: 10pt, fill: rgb(\"#111827\"))",
            "#set par(justify: true, leading: 0.55em)",
            "",
            f"= {p.first_name} {p.last_name}",
            f"#v(-4pt)",
            f"#text(size: 9pt, fill: rgb(\"#4b5563\"))[{safe_email} | {p.phone} | {safe_city}, {safe_country}]",
        ]

        if p.links and (p.links.linkedin or p.links.github or p.links.website):
            link_parts = []
            if p.links.linkedin:
                link_parts.append(f"LinkedIn: {p.links.linkedin}")
            if p.links.github:
                link_parts.append(f"GitHub: {p.links.github}")
            if p.links.website:
                link_parts.append(f"Portfolio: {p.links.website}")
            lines.append(f"#v(-6pt)\n#text(size: 8.5pt, fill: rgb(\"#3b82f6\"))[{' | '.join(link_parts)}]")

        lines.append("\n#v(4pt)\n== Technical Skills\n#line(length: 100%, stroke: 0.5pt + rgb(\"#e5e7eb\"))")
        
        skill_groups = []
        if skills.languages:
            skill_groups.append(f"*Languages:* {', '.join(skills.languages)}")
        if skills.frameworks:
            skill_groups.append(f"*Frameworks:* {', '.join(skills.frameworks)}")
        if skills.databases:
            skill_groups.append(f"*Databases:* {', '.join(skills.databases)}")
        if skills.tools:
            skill_groups.append(f"*Tools & DevOps:* {', '.join(skills.tools)}")
        if skills.cloud:
            skill_groups.append(f"*Cloud:* {', '.join(skills.cloud)}")
        
        for sg in skill_groups:
            lines.append(f"- {sg}")

        lines.append("\n== Professional Experience\n#line(length: 100%, stroke: 0.5pt + rgb(\"#e5e7eb\"))")
        
        # Use tailored resume content if provided, otherwise standard profile
        work_list = resume_content.get("work_experience") if (resume_content and "work_experience" in resume_content) else None
        
        if work_list:
            for exp in work_list:
                company = self._escape(exp.get("company", ""))
                title = self._escape(exp.get("title", ""))
                dates = self._escape(exp.get("dates", ""))
                lines.append(f"=== {title} -- *{company}* #h(1fr) {dates}")
                bullets = exp.get("bullet_points", [])
                for b in bullets:
                    text = b.get("text") if isinstance(b, dict) else str(b)
                    lines.append(f"- {self._escape(text)}")
                lines.append("#v(2pt)")
        else:
            for exp in profile.work_experience:
                end_str = exp.end_date if exp.end_date else ("Present" if exp.is_current else "")
                date_str = f"{exp.start_date} - {end_str}"
                lines.append(f"=== {self._escape(exp.title)} -- *{self._escape(exp.company)}* #h(1fr) {date_str}")
                for bullet in exp.bullets:
                    lines.append(f"- {self._escape(bullet)}")
                lines.append("#v(2pt)")

        if profile.education:
            lines.append("\n== Education\n#line(length: 100%, stroke: 0.5pt + rgb(\"#e5e7eb\"))")
            for edu in profile.education:
                lines.append(f"=== {self._escape(edu.degree)} in {self._escape(edu.field_of_study)} -- *{self._escape(edu.institution)}* #h(1fr) {edu.start_date} - {edu.end_date}")

        if profile.projects:
            lines.append("\n== Projects\n#line(length: 100%, stroke: 0.5pt + rgb(\"#e5e7eb\"))")
            for proj in profile.projects:
                tech_str = f" ({', '.join(proj.technologies)})" if proj.technologies else ""
                lines.append(f"=== {self._escape(proj.name)}{self._escape(tech_str)}")
                for bullet in proj.bullets:
                    lines.append(f"- {self._escape(bullet)}")

        return "\n".join(lines)

    def compile_pdf(self, profile: CandidateProfileSchema, resume_content: Optional[Dict[str, Any]] = None, filename: str = "resume.pdf") -> Tuple[str, str]:
        """
        Compiles Typst markup into a PDF file binary.
        Returns Tuple[typst_source_code, absolute_pdf_filepath].
        """
        typst_source = self.generate_typst_markup(profile, resume_content)

        # Write typst source to temp file for compiler
        with tempfile.NamedTemporaryFile(mode="w", suffix=".typ", delete=False, encoding="utf-8") as tmp:
            tmp.write(typst_source)
            tmp_path = tmp.name

        pdf_path = self.output_dir / filename

        try:
            pdf_bytes = typst.compile(tmp_path)
            with open(pdf_path, "wb") as f:
                f.write(pdf_bytes)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

        return typst_source, str(pdf_path.resolve())
