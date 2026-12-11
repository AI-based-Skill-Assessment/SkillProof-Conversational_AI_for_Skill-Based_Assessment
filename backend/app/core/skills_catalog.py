"""
app/core/skills_catalog.py
The fixed list of skills and target roles a candidate can declare.

The "Declare Skills" form only offers these, and the /ingest endpoint rejects
anything else, so a candidate can no longer type free text such as "asdf" or
"being awesome" and get an interview on it.

Built from the OCR vocabulary in skills_vocab.py (so certificate extraction and
self-declaration agree), with tidy display names and a few common subjects the
OCR list does not cover (SQL, DSA, DBMS, ...).
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from app.core.skills_vocab import SKILL_CANONICAL, SKILLS_VOCABULARY

MAX_DECLARED_SKILLS = 10

# Display names where str.title() would get the casing wrong ("Php", "Graphql").
_DISPLAY: Dict[str, str] = {
    "php": "PHP", "asp.net": "ASP.NET", "grpc": "gRPC", "graphql": "GraphQL",
    "rest api": "REST API", "restapi": "REST API", "websocket": "WebSocket",
    "jquery": "jQuery", "scss": "SCSS", "sass": "Sass", "webgl": "WebGL",
    "three.js": "Three.js", "material ui": "Material UI", "chakra ui": "Chakra UI",
    "sqlite": "SQLite", "dynamodb": "DynamoDB", "neo4j": "Neo4j", "mariadb": "MariaDB",
    "mssql": "Microsoft SQL Server", "github actions": "GitHub Actions",
    "digitalocean": "DigitalOcean", "nginx": "NGINX", "ci/cd": "CI/CD", "cicd": "CI/CD",
    "scikit-learn": "scikit-learn", "numpy": "NumPy", "opencv": "OpenCV",
    "llama-index": "LlamaIndex", "chromadb": "ChromaDB", "spark": "Apache Spark",
    "large language model": "LLM", "natural language processing": "NLP",
    "swiftui": "SwiftUI", "android sdk": "Android SDK", "ios sdk": "iOS SDK",
    "oauth2": "OAuth 2.0", "jwt": "JWT", "ssl/tls": "SSL/TLS", "owasp top 10": "OWASP Top 10",
    "solid principles": "SOLID Principles", "api security": "API Security",
    "tdd": "Test-Driven Development", "test driven development": "Test-Driven Development",
    "etl": "ETL", "rabbitmq": "RabbitMQ", "dbt": "dbt", "bigquery": "BigQuery",
    "power bi": "Power BI", "rails": "Ruby on Rails", "c++": "C++", "c#": "C#", "r": "R",
    "hugging face": "Hugging Face", "pytest": "pytest", "unittest": "unittest",
    "domain driven design": "Domain-Driven Design", "nlp": "NLP",
}

# Common subjects and tools that are not in the OCR vocabulary.
_EXTRA: Dict[str, List[str]] = {
    "Core Computer Science": [
        "C", "SQL", "Data Structures and Algorithms", "Object-Oriented Programming",
        "Database Management Systems", "Operating Systems", "Computer Networks",
        "Software Engineering", "Design Patterns", "Compiler Design",
        "Theory of Computation", "Discrete Mathematics", "Computer Architecture",
        "Distributed Systems", "Cloud Computing", "Internet of Things",
        "Embedded Systems", "Embedded C", "Arduino", "Raspberry Pi", "MATLAB",
        "Blockchain", "Solidity", "Cybersecurity", "Ethical Hacking", "Network Security",
    ],
    "Data & Analytics": [
        "Data Analysis", "Data Visualization", "Statistics", "Probability",
        "Linear Algebra", "Microsoft Excel", "Prompt Engineering", "Reinforcement Learning",
        "Time Series Analysis", "MLOps",
    ],
    "Design & Process": [
        "UI/UX Design", "Figma", "Agile", "Scrum", "Jira", "Product Management",
        "Technical Writing",
    ],
}

# Extra spellings people type for some catalogue entries.
_EXTRA_ALIASES: Dict[str, List[str]] = {
    "Data Structures and Algorithms": ["dsa", "data structures", "algorithms"],
    "Object-Oriented Programming": ["oop", "oops", "object oriented programming"],
    "Database Management Systems": ["dbms", "database management system"],
    "Operating Systems": ["os", "operating system"],
    "Computer Networks": ["cn", "networking", "computer networking"],
    "Internet of Things": ["iot"],
    "UI/UX Design": ["ui design", "ux design", "ui/ux"],
    "Microsoft Excel": ["excel", "ms excel"],
    "AI/ML": ["ai", "artificial intelligence", "ai ml", "ai/ml"],
    "Machine Learning": ["ml"],
    "Google Cloud Platform": ["gcp", "google cloud"],
    "JavaScript": ["js"],
    "TypeScript": ["ts"],
    "Kubernetes": ["k8s"],
    "PostgreSQL": ["postgres", "psql"],
    "Go": ["golang"],
}

TARGET_ROLES: List[str] = sorted([
    "Software Engineer", "Software Developer", "Software Engineering Intern",
    "Frontend Developer", "Backend Developer", "Full Stack Developer", "Web Developer",
    "Mobile App Developer", "Android Developer", "iOS Developer", "Flutter Developer",
    "React Developer", "Node.js Developer", "Python Developer", "Java Developer",
    "JavaScript Developer", ".NET Developer", "PHP Developer", "Go Developer",
    "Data Scientist", "Data Analyst", "Data Engineer", "Business Analyst",
    "Business Intelligence Analyst", "Machine Learning Engineer", "AI Engineer",
    "Deep Learning Engineer", "NLP Engineer", "Computer Vision Engineer",
    "MLOps Engineer", "Generative AI Engineer", "Data Science Intern",
    "DevOps Engineer", "Cloud Engineer", "Site Reliability Engineer",
    "Database Administrator", "Systems Engineer", "Network Engineer",
    "QA Engineer", "Test Automation Engineer", "Cybersecurity Analyst",
    "Security Engineer", "Penetration Tester", "Embedded Systems Engineer",
    "IoT Engineer", "Blockchain Developer", "Game Developer", "UI/UX Designer",
    "Product Manager", "Technical Support Engineer", "Solutions Architect",
])


def _display(alias: str) -> str:
    key = alias.strip().lower()
    return _DISPLAY.get(key) or SKILL_CANONICAL.get(key) or alias.strip().title()


def _build() -> Tuple[List[dict], Dict[str, str]]:
    by_name: Dict[str, dict] = {}
    for category, aliases in SKILLS_VOCABULARY.items():
        for alias in aliases:
            name = _display(alias)
            entry = by_name.setdefault(name, {"name": name, "category": category, "aliases": set()})
            if alias.lower() != name.lower():
                entry["aliases"].add(alias.lower())
    for category, names in _EXTRA.items():
        for name in names:
            by_name.setdefault(name, {"name": name, "category": category, "aliases": set()})
    for name, aliases in _EXTRA_ALIASES.items():
        if name in by_name:
            by_name[name]["aliases"].update(a.lower() for a in aliases)

    skills = sorted(
        ({"name": e["name"], "category": e["category"], "aliases": sorted(e["aliases"])} for e in by_name.values()),
        key=lambda e: e["name"].lower(),
    )
    lookup: Dict[str, str] = {}
    for e in skills:
        lookup[e["name"].lower()] = e["name"]
        for a in e["aliases"]:
            lookup.setdefault(a, e["name"])
    return skills, lookup


SKILLS, _SKILL_LOOKUP = _build()
_ROLE_LOOKUP = {r.lower(): r for r in TARGET_ROLES}


def _key(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def match_skill(text: str) -> Optional[str]:
    """Catalogue name for a typed skill (case-insensitive, aliases allowed), else None."""
    return _SKILL_LOOKUP.get(_key(text))


def match_role(text: str) -> Optional[str]:
    return _ROLE_LOOKUP.get(_key(text))


def validate_declaration(role: str, skill_text: str) -> Tuple[str, List[str]]:
    """
    Check a skill-only declaration. Returns (role, skills) using catalogue names,
    or raises ValueError with a message the candidate can act on.
    """
    canonical_role = match_role(role)
    if not canonical_role:
        raise ValueError(f"'{(role or '').strip()}' is not a recognised role. Please choose one from the list.")

    parts = [p for p in (s.strip() for s in re.split(r"[,;\n]+", skill_text or "")) if p]
    unknown = [p for p in parts if not match_skill(p)]
    if unknown:
        shown = ", ".join(f"'{u}'" for u in unknown[:5])
        raise ValueError(f"Not recognised: {shown}. Please choose skills from the list.")

    skills: List[str] = []
    for p in parts:
        name = match_skill(p)
        if name not in skills:
            skills.append(name)
    if not skills:
        raise ValueError("Please choose at least one skill from the list.")
    if len(skills) > MAX_DECLARED_SKILLS:
        raise ValueError(f"Please choose at most {MAX_DECLARED_SKILLS} skills.")
    return canonical_role, skills


def catalog() -> dict:
    return {
        "roles": TARGET_ROLES,
        "skills": SKILLS,
        "max_skills": MAX_DECLARED_SKILLS,
    }
