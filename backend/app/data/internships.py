from datetime import datetime, timedelta
from schemas.internship import Internship

now = datetime.now()

internships = [
    Internship(
        internship_id="INT001",
        company="TechNova AI",
        role="AI/ML Intern",
        stipend="₹15,000/month",
        experience="Fresher",
        location="Remote",
        duration="3 months",
        description="Work on generative AI and machine learning applications.",
        requirements=["Python", "Machine Learning", "Generative AI", "Git"],
        posted_at=(now - timedelta(hours=2)).isoformat(),
        original_listing_url="https://technova.example.com/careers/INT001",
        application_url="https://technova.example.com/apply/INT001",
    ),
    Internship(
        internship_id="INT002",
        company="CloudMind",
        role="GenAI Intern",
        stipend="₹20,000/month",
        experience="Fresher",
        location="Bangalore",
        duration="6 months",
        description="Build LLM-powered applications and RAG pipelines.",
        requirements=["Python", "LLMs", "RAG", "LangChain"],
        posted_at=(now - timedelta(hours=4)).isoformat(),
        original_listing_url="https://cloudmind.example.com/careers/INT002",
        application_url="https://cloudmind.example.com/apply/INT002",
    ),
    Internship(
        internship_id="INT003",
        company="DataWorks",
        role="Data Science Intern",
        stipend="₹12,000/month",
        experience="Fresher",
        location="Mumbai",
        duration="3 months",
        description="Analyze datasets and build machine learning models.",
        requirements=["Python", "SQL", "Pandas", "Machine Learning"],
        posted_at=(now - timedelta(hours=6)).isoformat(),
        original_listing_url="https://dataworks.example.com/careers/INT003",
        application_url="https://dataworks.example.com/apply/INT003",
    ),
]
