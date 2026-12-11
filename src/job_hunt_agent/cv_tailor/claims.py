"""
claims.py
---------
Which numbers and tools a piece of text claims that its sources don't back.
Code, not an LLM: a number is either in the source or it isn't.

Used by the planner (a change claiming something no confirmed fact says is
"confirm first") and by the evals (the unsupported-claims metric).
"""

from job_hunt_agent.cv_tailor.rules import mentions, numbers

# Tools a rewrite might name without the sources backing them
TOOL_VOCAB = [
    # (R and Go are left out: as words they turn up in ordinary text, e.g. "R&D", "go-to")
    "Python", "SQL", "Java", "C", "C++", "C#", "Rust", "Scala", "JavaScript", "TypeScript",
    "pandas", "NumPy", "scikit-learn", "PyTorch", "TensorFlow", "Keras", "XGBoost", "Hugging Face",
    "LangChain", "LangGraph", "LlamaIndex", "OpenAI", "Gemini", "Claude", "MCP", "RAG",
    "Spark", "PySpark", "Kafka", "Airflow", "dbt", "Flink", "Hadoop", "Hive",
    "Databricks", "Snowflake", "BigQuery", "Redshift", "Delta Lake", "Microsoft Fabric",
    "PostgreSQL", "MySQL", "SQLite", "MongoDB", "Redis", "Elasticsearch", "Oracle", "PL/SQL",
    "SQL Server", "Power BI", "Tableau", "Looker", "Excel", "SAP",
    "AWS", "Azure", "GCP", "Docker", "Kubernetes", "Terraform", "GitHub Actions", "Jenkins",
    "FastAPI", "Flask", "Django", "React", "Angular", "Vue", "Node.js", "NestJS",
]


def unsupported_claims(text: str, source_text: str) -> list[str]:
    """Numbers and tools in the text that the source never mentions."""
    claims = sorted(numbers(text) - numbers(source_text))
    text_lower, source_lower = text.lower(), source_text.lower()
    claims += [t for t in TOOL_VOCAB if mentions(text_lower, t) and not mentions(source_lower, t)]
    return claims
